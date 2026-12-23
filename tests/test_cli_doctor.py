"""The read-only doctor reports note, INDEX and capacity health as JSON."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_cli_vault_resolution import run_cli

from birkin_mnemosyne import MemoryIndex
from birkin_mnemosyne.memory import VaultMemory


def write_note(vault: Path, title: str, body: str) -> Path:
    memory = VaultMemory({"vault_path": str(vault)})
    path = memory.write_note(title, body, zone="knowledge")
    memory.dex.flush()
    return path


def test_empty_vault_without_index_is_ok(tmp_path: Path):
    vault = tmp_path / "vault"
    vault.mkdir()
    result = run_cli("doctor", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["notes"]["total"] == 0
    assert payload["index"]["enabled"] is False
    assert payload["index"]["ok"] is True
    assert payload["index"]["orphan_documents"] == []
    assert payload["index"]["dangling_entries"] == []


def test_doctor_reports_counts_and_a_clean_index(tmp_path: Path):
    vault = tmp_path / "vault"
    write_note(vault, "Routed note", "Routed body.")
    MemoryIndex(vault).register("route", "knowledge/routed-note.md")

    result = run_cli("doctor", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["notes"]["active"] == 1
    assert payload["notes"]["by_zone"] == {"knowledge": 1}
    assert payload["notes"]["by_type"] == {"topic": 1}
    assert payload["index"]["enabled"] is True
    assert payload["index"]["ok"] is True
    assert payload["index"]["entries"] == 1
    assert payload["index"]["orphan_documents"] == []


def test_doctor_flags_an_unrouted_note_and_does_not_touch_sources(tmp_path: Path):
    vault = tmp_path / "vault"
    write_note(vault, "Orphan note", "Orphan body.")
    MemoryIndex(vault).enable()
    before = {path.relative_to(vault).as_posix(): path.read_bytes()
              for path in vault.rglob("*.md")}
    dynamics = vault / ".mnemosyne-dynamics.json"
    dynamics_before = dynamics.read_bytes()

    result = run_cli("doctor", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["index"]["ok"] is False
    assert "knowledge/orphan-note.md" in payload["index"]["orphan_documents"]
    assert any("orphan" in warning for warning in payload["warnings"])
    assert {path.relative_to(vault).as_posix(): path.read_bytes()
            for path in vault.rglob("*.md")} == before
    assert dynamics.read_bytes() == dynamics_before


def test_doctor_flags_a_capacity_budget(tmp_path: Path):
    vault = tmp_path / "vault"
    write_note(vault, "Large enough", "Body text for the byte budget.")

    result = run_cli("doctor", "--vault", str(vault), cwd=tmp_path,
                     env={"MNEMOSYNE_MAX_VAULT_BYTES": "1"})
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["capacity"]["over_budget"]["bytes"] is True


def test_doctor_invalid_budget_and_missing_vault_exit_two(tmp_path: Path):
    vault = tmp_path / "vault"
    vault.mkdir()
    invalid = run_cli("doctor", "--vault", str(vault), cwd=tmp_path,
                      env={"MNEMOSYNE_MAX_VAULT_BYTES": "many"})
    assert invalid.returncode == 2
    assert b"MNEMOSYNE_MAX_VAULT_BYTES" in invalid.stderr

    absent = tmp_path / "absent"
    missing = run_cli("doctor", "--vault", str(absent), cwd=tmp_path)
    assert missing.returncode == 2
    assert not absent.exists()


@pytest.mark.parametrize("cache", [None, ".mnemosyne-index.json"])
def test_doctor_writes_nothing_into_a_never_indexed_vault(tmp_path: Path, cache):
    vault = tmp_path / "vault"
    (vault / "knowledge").mkdir(parents=True)
    (vault / "knowledge" / "hand-made.md").write_text("Plain note.\n", encoding="utf-8")
    if cache is not None:   # the pre-v4 cache is not doctor's to remove
        (vault / cache).write_text("{}", encoding="utf-8")

    def snapshot():
        return {path.relative_to(vault).as_posix():
                (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
                for path in vault.rglob("*")}

    before = snapshot()
    result = run_cli("doctor", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["notes"]["active"] == 1
    assert snapshot() == before
