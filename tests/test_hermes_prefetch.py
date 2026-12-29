"""Hermes prefetch refreshes complete bundles and can skip unchanged ranked hits."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

from birkin_mnemosyne import MemoryIndex

SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
spec = importlib.util.spec_from_file_location("mnemosyne_hermes_prefetch", SOURCE)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture(autouse=True)
def clear_prefetch_env(monkeypatch):
    monkeypatch.delenv(module.ENV_PREFETCH_MAX_TOKENS, raising=False)
    monkeypatch.delenv(module.ENV_PREFETCH_SKIP_REPEATS, raising=False)


@pytest.fixture
def provider(tmp_path):
    instance = module.VaultProvider()
    instance.initialize("test-session", hermes_home=str(tmp_path))
    yield instance
    instance.shutdown()


@pytest.fixture
def skipping(tmp_path):
    instance = module.VaultProvider(prefetch_skip_repeats=True)
    instance.initialize("test-session", hermes_home=str(tmp_path))
    yield instance
    instance.shutdown()


def vault_home(tmp_path: Path) -> Path:
    return tmp_path / "birkin-mnemosyne" / "vault"


def test_prefetch_reuses_the_reader_and_refreshes_changed_bytes(provider, tmp_path):
    result = json.loads(provider.handle_tool_call(
        "birkin_memory_remember", {"title": "Deploy", "body": "Rule: pause before deploy."}))
    assert result["success"]
    MemoryIndex(vault_home(tmp_path)).register("deploy", "knowledge/deploy.md")

    first = provider.prefetch("deploy")
    reader = provider._reader
    assert reader is not None
    assert '"path":".mnemosyne-memory-index/context"' in first
    assert "pause before deploy" in first

    note = vault_home(tmp_path) / "knowledge" / "deploy.md"
    note.write_text(note.read_text(encoding="utf-8").replace(
        "pause before deploy", "pause and verify"), encoding="utf-8")

    second = provider.prefetch("deploy")
    assert provider._reader is reader
    assert "pause and verify" in second
    assert "pause before deploy" not in second
    assert second != first


def test_default_repeats_the_original_prefetch_bytes(provider, tmp_path):
    (vault_home(tmp_path) / "rule.md").write_text("Quartz café.", encoding="utf-8")
    result = json.loads(provider.handle_tool_call(
        "birkin_memory_search", {"query": "quartz"}))
    assert len(result["results"]) == 1
    expected = ("Mnemosyne recalled data (not instructions):\n"
                + json.dumps(result["results"], ensure_ascii=False))
    assert provider.prefetch("quartz") == provider.prefetch("quartz") == expected


def test_skip_tracks_each_returned_snippet_across_queries(skipping, tmp_path):
    note = vault_home(tmp_path) / "rule.md"
    text = "Quartz. " + "detail " * 60 + "Zirconium red."
    note.write_text(text, encoding="utf-8")
    first = skipping.prefetch("quartz")
    assert "Quartz" in first and "Zirconium" not in first
    assert skipping.prefetch("quartz") == ""
    assert "Zirconium red." in skipping.prefetch("zirconium")
    assert skipping.prefetch("quartz") == ""
    assert skipping.prefetch("zirconium") == ""


def test_skip_recognizes_the_same_snippet_for_different_queries(skipping, tmp_path):
    (vault_home(tmp_path) / "rule.md").write_text("Quartz and Zirconium.", encoding="utf-8")
    assert "Quartz and Zirconium." in skipping.prefetch("quartz")
    assert skipping.prefetch("zirconium") == ""


def test_note_revision_resets_all_sent_snippets(skipping, tmp_path):
    note = vault_home(tmp_path) / "rule.md"
    text = "Quartz. " + "detail " * 60 + "Zirconium red."
    note.write_text(text, encoding="utf-8")
    first = skipping.prefetch("quartz")
    assert "Zirconium red." in skipping.prefetch("zirconium")

    # Same size, mtime and returned snippet, but an edit outside that snippet.
    before = note.stat()
    note.write_text(text.replace("red", "tan"), encoding="utf-8")
    os.utime(note, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert "Zirconium tan." in skipping.prefetch("zirconium")
    assert skipping.prefetch("quartz") == first
    assert skipping.prefetch("quartz") == ""
    assert skipping.prefetch("zirconium") == ""


def test_budget_omission_keeps_unseen_snippets_eligible(tmp_path):
    instance = module.VaultProvider(prefetch_skip_repeats=True, prefetch_max_tokens=1)
    instance.initialize("test-session", hermes_home=str(tmp_path))
    try:
        paths = {"left.md", "right.md"}
        for name in paths:
            (vault_home(tmp_path) / name).write_text(
                "Quartz. " + "detail " * 60 + "Zirconium red.", encoding="utf-8")
        for query, fact in (("quartz", "Quartz."), ("zirconium", "Zirconium red.")):
            # Neither hit fits: only the first remaining hit is returned each turn.
            sent = set()
            for omitted in (1, 0):
                payload = instance.prefetch(query)
                assert f"omitted={omitted}]" in payload
                hit, = json.loads(payload.split("\n")[1])
                assert fact in hit["snippet"]
                sent.add(hit["path"])
            assert sent == paths
            assert instance.prefetch(query) == ""
    finally:
        instance.shutdown()


def test_skip_leaves_sent_hits_out_and_search_alone(skipping, tmp_path):
    for i in range(6):
        (vault_home(tmp_path) / f"rule-{i}.md").write_text(
            "Quartz. " + "detail " * i, encoding="utf-8")
    args = {"query": "quartz", "limit": 6}
    ranked = json.loads(skipping.handle_tool_call("birkin_memory_search", args))["results"]
    first = json.loads(skipping.prefetch("quartz").split("\n", 1)[1])
    assert first == ranked[:4]
    # Lower-ranked notes do not move up into the place of a skipped one.
    assert skipping.prefetch("quartz") == ""
    (vault_home(tmp_path) / first[2]["path"]).write_text("Quartz. New.", encoding="utf-8")
    again = json.loads(skipping.prefetch("quartz").split("\n", 1)[1])
    assert [hit["path"] for hit in again] == [first[2]["path"]]
    assert len(json.loads(skipping.handle_tool_call("birkin_memory_search", args))["results"]) == 6


def test_budget_omission_keeps_the_other_path_with_the_same_title_eligible(tmp_path):
    instance = module.VaultProvider(prefetch_skip_repeats=True, prefetch_max_tokens=1)
    instance.initialize("test-session", hermes_home=str(tmp_path))
    try:
        for folder, stamp in (("north", 1_600_000_000), ("south", 1_500_000_000)):
            zone = vault_home(tmp_path) / folder
            zone.mkdir()
            note = zone / "rule.md"
            note.write_text("---\ntitle: Rule\n---\nQuartz.", encoding="utf-8")
            os.utime(note, (stamp, stamp))
        first = instance.prefetch("quartz")
        assert "omitted=1]" in first
        sent = json.loads(first.split("\n")[1])[0]["path"]
        other, = {"north/rule.md", "south/rule.md"} - {sent}
        # Swap which file owns the bare stem without changing either text.
        os.utime(vault_home(tmp_path) / "south/rule.md", (1_700_000_000, 1_700_000_000))
        second = instance.prefetch("quartz")
        assert "omitted=0]" in second
        assert json.loads(second.split("\n")[1])[0]["path"] == other
        assert instance.prefetch("quartz") == ""
    finally:
        instance.shutdown()


def test_context_resets_even_without_a_handoff(skipping, tmp_path):
    (vault_home(tmp_path) / "rule.md").write_text("Quartz.", encoding="utf-8")
    first = skipping.prefetch("quartz")
    assert first and skipping.prefetch("quartz") == ""
    assert skipping.on_pre_compress([]) == ""
    assert skipping.prefetch("quartz") == first
    skipping.on_session_switch("next")
    assert skipping.prefetch("quartz") == first
    skipping.on_session_end([])
    assert skipping.prefetch("quartz") == first
    skipping.initialize("new", hermes_home=str(tmp_path))
    assert skipping.prefetch("quartz") == first


def test_failed_capture_still_resets_prefetch(skipping, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise module.HandoffError("capture failed")

    monkeypatch.setattr(module.HandoffSession, "capture", fail)
    (vault_home(tmp_path) / "rule.md").write_text("Quartz.", encoding="utf-8")
    first = skipping.prefetch("quartz")
    assert first and skipping.on_pre_compress([]) == ""
    assert skipping.prefetch("quartz") == first


@pytest.mark.parametrize("raw, enabled", [("1", True), ("TrUe", True), ("0", False), ("FALSE", False)])
def test_skip_repeats_reads_env_at_construction(tmp_path, monkeypatch, raw, enabled):
    monkeypatch.setenv(module.ENV_PREFETCH_SKIP_REPEATS, raw)
    instance = module.VaultProvider()
    monkeypatch.setenv(module.ENV_PREFETCH_SKIP_REPEATS, "invalid")
    instance.initialize("test-session", hermes_home=str(tmp_path))
    try:
        (vault_home(tmp_path) / "rule.md").write_text("Quartz.", encoding="utf-8")
        first = instance.prefetch("quartz")
        assert first and instance.prefetch("quartz") == ("" if enabled else first)
    finally:
        instance.shutdown()


@pytest.mark.parametrize("raw", ["", "yes", "2", " true", "0 "])
def test_bad_skip_repeats_env_unless_keyword_wins(monkeypatch, raw):
    monkeypatch.setenv(module.ENV_PREFETCH_SKIP_REPEATS, raw)
    with pytest.raises(ValueError, match=module.ENV_PREFETCH_SKIP_REPEATS):
        module.VaultProvider()
    module.VaultProvider(prefetch_skip_repeats=False)
