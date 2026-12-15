"""Hermes writes: create stays create-only; append/replace use the core version lock."""

from __future__ import annotations

import importlib.util
import json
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
