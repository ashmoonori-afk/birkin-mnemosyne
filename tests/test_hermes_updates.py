"""Hermes writes: create stays create-only; append/replace use the core version lock."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
spec = importlib.util.spec_from_file_location("mnemosyne_hermes_updates", SOURCE)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def provider(tmp_path):
    instance = module.VaultProvider()
    instance.initialize("test-session", hermes_home=str(tmp_path))
    yield instance
    instance.shutdown()


def vault_home(tmp_path: Path) -> Path:
    return tmp_path / "birkin-mnemosyne" / "vault"


def call(provider, name, **arguments):
    return json.loads(provider.handle_tool_call(name, arguments))


def test_remember_schema_exposes_update_controls(provider):
    schemas = {schema["name"]: schema["parameters"]
               for schema in provider.get_tool_schemas()}
    remember = schemas["birkin_memory_remember"]
    assert remember["properties"]["mode"]["enum"] == ["create", "append", "replace"]
    assert remember["properties"]["mode"]["default"] == "create"
    assert remember["properties"]["expected_version"]["type"] == ["integer", "null"]
    assert "labels" in remember["properties"] and "zone" in remember["properties"]
    assert set(remember["required"]) == {"title", "body"}
    assert remember["additionalProperties"] is False


def test_create_refuses_a_versionless_file_on_disk(provider, tmp_path):
    vault = vault_home(tmp_path)
    note = vault / "knowledge" / "legacy.md"
    note.parent.mkdir(parents=True)
    original = b"---\ntitle: Legacy\n---\nOriginal body.\n"
    note.write_bytes(original)

    result = call(provider, "birkin_memory_remember", title="Legacy",
                  body="Replacement body.")
    assert not result["success"]
    assert result["error"] == "A note with this title already exists"
    assert note.read_bytes() == original


def test_create_refuses_a_versioned_note_and_keeps_the_original(provider):
    first = call(provider, "birkin_memory_remember", title="Known",
                 body="Keep this.")
    assert first["success"] and first["version"] == 1
    reused = call(provider, "birkin_memory_remember", title="Known",
                  body="Replace it.")
    assert not reused["success"]
    assert reused["error"] == "A note with this title already exists"
    detail = call(provider, "birkin_memory_get_note", title="Known")
    assert detail["version"] == 1 and detail["body"] == "Keep this."


def test_append_adds_body_and_bumps_version(provider):
    created = call(provider, "birkin_memory_remember", title="Log", body="First.")
    assert created["created"] is True and created["version"] == 1
    appended = call(provider, "birkin_memory_remember", title="Log",
                    mode="append", body="Second.")
    assert appended["success"] and appended["created"] is False
    assert appended["version"] == 2
    assert call(provider, "birkin_memory_get_note", title="Log")["body"] == (
        "First.\n\nSecond.")


def test_replace_requires_the_current_version_and_rejects_stale_writes(provider):
    created = call(provider, "birkin_memory_remember", title="Fact",
                   body="Version one.")
    missing = call(provider, "birkin_memory_remember", title="Fact",
                   mode="replace", body="Version two.")
    assert not missing["success"] and "expected_version" in missing["error"]

    replaced = call(provider, "birkin_memory_remember", title="Fact",
                    mode="replace", expected_version=1, body="Version two.")
    assert replaced["success"] and replaced["version"] == 2
    assert call(provider, "birkin_memory_get_note", title="Fact")["body"] == "Version two."

    stale = call(provider, "birkin_memory_remember", title="Fact",
                 mode="replace", expected_version=1, body="Stale overwrite.")
    assert not stale["success"] and "re-read" in stale["error"]
    detail = call(provider, "birkin_memory_get_note", title="Fact")
    assert detail["version"] == 2 and detail["body"] == "Version two."
    assert created["version"] == 1


def test_update_missing_note_keeps_using_create(provider):
    for mode in ("append", "replace"):
        result = call(provider, "birkin_memory_remember", title="Absent",
                      mode=mode, body="body", expected_version=0)
        assert not result["success"] and "use mode='create'" in result["error"]


def test_labels_are_written_kept_and_cleared(provider):
    created = call(provider, "birkin_memory_remember", title="Tagged",
                   body="Tagged body.", labels=["project:alpha", "lang:en"])
    assert created["success"]
    assert set(created["labels"]) == {"project:alpha", "lang:en"}
    assert call(provider, "birkin_memory_search", query="tagged",
                labels=["project:alpha"])["results"]

    appended = call(provider, "birkin_memory_remember", title="Tagged",
                    mode="append", body="More.")
    assert appended["success"]
    assert set(call(provider, "birkin_memory_get_note",
                    title="Tagged")["labels"]) == {"project:alpha", "lang:en"}

    cleared = call(provider, "birkin_memory_remember", title="Tagged",
                   mode="replace", expected_version=2, body="Fresh.", labels=[])
    assert cleared["success"]
    assert call(provider, "birkin_memory_get_note", title="Tagged")["labels"] == []


def test_zone_places_only_a_new_note(provider):
    created = call(provider, "birkin_memory_remember", title="Zoned",
                   body="Zoned body.", zone="devops")
    assert created["success"] and created["path"] == "devops/zoned.md"
    assert call(provider, "birkin_memory_get_note", title="Zoned")["zone"] == "devops"

    replaced = call(provider, "birkin_memory_remember", title="Zoned",
                    mode="replace", expected_version=1, body="Updated.", zone="other")
    assert replaced["success"] and replaced["path"] == "devops/zoned.md"
    assert call(provider, "birkin_memory_get_note", title="Zoned")["zone"] == "devops"


def test_archived_note_must_be_restored_before_update(provider):
    call(provider, "birkin_memory_remember", title="Forgotten", body="One.")
    call(provider, "birkin_memory_remember", title="Retained", body="Two.")
    archived = call(provider, "birkin_memory_forget", note="Forgotten", confirm=True)
    assert archived["success"] and archived["archived"]
    for mode in ("append", "replace"):
        result = call(provider, "birkin_memory_remember", title="Forgotten",
                      mode=mode, body="Three.", expected_version=1)
        assert not result["success"] and "restore it before updating" in result["error"]


def test_invalid_mode_and_version_do_not_write(provider, tmp_path):
    for arguments in (
        {"title": "Bad", "body": "x", "mode": "upsert"},
        {"title": "Bad", "body": "x", "mode": ["create"]},
        {"title": "Bad", "body": "x", "expected_version": 0},
        {"title": "Bad", "body": "x", "mode": "append", "expected_version": -1},
        {"title": "Bad", "body": "x", "mode": "append", "expected_version": True},
    ):
        result = call(provider, "birkin_memory_remember", **arguments)
        assert not result["success"]
    assert not (vault_home(tmp_path) / "knowledge" / "bad.md").exists()


def test_update_is_also_refused_outside_a_primary_context(provider):
    call(provider, "birkin_memory_remember", title="Context", body="One.")
    result = json.loads(provider.handle_tool_call(
        "birkin_memory_remember",
        {"title": "Context", "mode": "append", "body": "Two."},
        agent_context="subagent",
    ))
    assert not result["success"] and "primary" in result["error"]
    assert call(provider, "birkin_memory_get_note", title="Context")["body"] == "One."


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_update_keeps_the_type_confidence_and_title(provider, tmp_path, mode):
    note = vault_home(tmp_path) / "people" / "ana-lee.md"
    note.parent.mkdir(parents=True)
    note.write_text('---\ntitle: "Ana Lee"\ntype: person\nconfidence: 0.95\n'
                    'version: 3\n---\n\nBody.\n', encoding="utf-8")
    result = call(provider, "birkin_memory_remember", title="ana-lee",
                  mode=mode, expected_version=3, body="More.")
    assert result["success"] and result["version"] == 4
    fields, _ = module.parse(note.read_text(encoding="utf-8"))
    assert fields["title"] == "Ana Lee"
    assert fields["type"] == "person"
    assert float(fields["confidence"]) == 0.95


def test_returned_version_is_this_write_not_a_later_one(provider, tmp_path, monkeypatch):
    call(provider, "birkin_memory_remember", title="Log", body="One.")
    other = module.VaultMemory({"vault_path": str(vault_home(tmp_path))})
    pending = [True]

    class Lock(module.VaultLock):
        """Another writer takes the vault as soon as this one releases it."""

        @contextlib.contextmanager
        def hold(self):
            with super().hold():
                yield
            if pending and pending.pop():
                other.write_note("Log", "Theirs.", append=True)

    monkeypatch.setattr(module, "VaultLock", Lock)
    mine = call(provider, "birkin_memory_remember", title="Log",
                mode="append", body="Two.")
    assert mine["version"] == 2
    now = call(provider, "birkin_memory_get_note", title="Log")
    assert now["version"] == 3 and "Theirs." in now["body"]


def test_get_note_version_of_a_bom_file_allows_replace(provider, tmp_path):
    note = vault_home(tmp_path) / "knowledge" / "bom.md"
    note.parent.mkdir(parents=True)
    note.write_bytes(b"\xef\xbb\xbf---\ntitle: Bom\nversion: 4\n---\n\nBody.\n")
    detail = call(provider, "birkin_memory_get_note", title="Bom")
    assert detail["version"] == 4 and detail["body"] == "Body."
    result = call(provider, "birkin_memory_remember", title="Bom", mode="replace",
                  expected_version=detail["version"], body="New.")
    assert result["success"] and result["version"] == 5


def _stored_title(path):
    return module.parse(path.read_text(encoding="utf-8"))[0]["title"]


@pytest.mark.parametrize("mode", ["append", "replace"])
@pytest.mark.parametrize("stored, given, after", [
    ("Ana Lee", "ana-lee", "Ana Lee"),   # the slug names the note
    ("ana-lee", "Ana Lee", "Ana Lee"),   # a full title heals a damaged note
])
def test_update_title_rule(provider, tmp_path, mode, stored, given, after):
    note = vault_home(tmp_path) / "people" / "ana-lee.md"
    note.parent.mkdir(parents=True)
    note.write_text(f"---\ntitle: {stored}\nversion: 1\n---\n\nOne.\n", encoding="utf-8")
    assert call(provider, "birkin_memory_remember", title=given, body="Two.",
                mode=mode, expected_version=1)["success"]
    assert _stored_title(note) == after
    assert "Two." in note.read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_update_by_path_key_keeps_the_title_and_the_other_note(provider, tmp_path, mode):
    paths = [vault_home(tmp_path) / zone / "plan.md" for zone in ("alpha", "beta")]
    for path in paths:
        path.parent.mkdir(parents=True)
        path.write_text("---\ntitle: The plan\nversion: 1\n---\n\nOne.\n", encoding="utf-8")
    os.utime(paths[0], (1, 1))   # beta is newer, so alpha has the path key
    other, given = paths[1].read_bytes(), "alpha/plan"
    assert call(provider, "birkin_memory_remember", title=given, body="Two.",
                mode=mode, expected_version=1)["success"]
    assert _stored_title(paths[0]) == "The plan"
    assert "Two." in paths[0].read_text(encoding="utf-8")
    assert paths[1].read_bytes() == other


AMBIGUOUS = [
    # (named file, its title, its key), (other file, title, key), reason
    (("alpha/plan.md", "Plan", "alpha/plan"), ("beta/plan.md", "Plan", "plan"),
     "more than one note has the title 'Plan'"),
    (("old-name.md", "Deploy", "old-name"), ("ops/deploy.md", "Deploy steps", "deploy"),
     "the name 'Deploy' also fits another note"),
]


def _two_notes(vault, *notes):
    paths = []
    for age, (rel, title, _) in enumerate(notes, 1):   # the last one is the newest
        path = vault / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\ntitle: {title}\nversion: 1\n---\n\nText of {rel}\n",
                        encoding="utf-8")
        os.utime(path, (age, age))
        paths.append(path)
    return paths


@pytest.mark.parametrize("named, other, reason", AMBIGUOUS)
def test_replace_refuses_a_name_that_fits_two_notes(provider, tmp_path, named, other, reason):
    paths = _two_notes(vault_home(tmp_path), named, other)
    before = [path.read_bytes() for path in paths]
    message = call(provider, "birkin_memory_remember", title=named[1], body="New.",
                   mode="replace", expected_version=1)["error"]
    assert reason in message
    for rel, _, key in (named, other):
        assert f"{key!r} ({rel})" in message
    assert [path.read_bytes() for path in paths] == before
    # A key still works. The newest note first: it stays the owner of its short key.
    for path, (_, _, key) in zip(paths[::-1], (other, named)):
        assert call(provider, "birkin_memory_remember", title=key, body="New.",
                    mode="replace", expected_version=1)["success"]
        assert "New." in path.read_text(encoding="utf-8")


def test_replace_by_the_only_exact_title_ignores_a_file_name(provider, tmp_path):
    other, named = _two_notes(vault_home(tmp_path), ("alpha/plan.md", "Alpha", ""), ("beta/plan.md", "Plan", ""))
    before, key = other.read_bytes(), "Plan"
    assert call(provider, "birkin_memory_remember", title=key, body="New.",
                mode="replace", expected_version=1)["success"]
    assert "New." in named.read_text(encoding="utf-8") and other.read_bytes() == before
