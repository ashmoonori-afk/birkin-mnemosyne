"""Terminal search exposes the same optional query widening as MCP."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_cli_vault_resolution import run_cli

from birkin_mnemosyne.memory import VaultMemory


def seeded_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    memory = VaultMemory({"vault_path": str(vault)})
    _ = memory.write_note("Alloy note", "Zirconium alloy.", zone="knowledge")
    memory.dex.flush()
    return vault


@pytest.mark.parametrize("arguments", [
    ("--synonym", "zirconium"),
    ("--keyword", "zirconium"),
    ("--related", "zirconium"),
    ("--note-line", "The element is zirconium."),
])
def test_search_expansion_flags_find_a_wordless_note(tmp_path: Path, arguments):
    vault = seeded_vault(tmp_path)
    baseline = run_cli("search", "element", "--vault", str(vault), cwd=tmp_path)
    assert baseline.returncode == 0, baseline.stderr
    assert json.loads(baseline.stdout)["results"] == []

    widened = run_cli("search", "element", *arguments, "--vault", str(vault),
                      cwd=tmp_path)
    assert widened.returncode == 0, widened.stderr
    hits = json.loads(widened.stdout)["results"]
    assert [hit["title"] for hit in hits] == ["Alloy note"]
    assert "Zirconium" in hits[0]["snippet"]


def test_expansion_reads_do_not_change_usage_state(tmp_path: Path):
    vault = seeded_vault(tmp_path)
    dynamics = vault / ".mnemosyne-dynamics.json"
    before = dynamics.read_bytes()
    result = run_cli("search", "element", "--synonym", "zirconium",
                     "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert dynamics.read_bytes() == before


@pytest.mark.parametrize("extra", [
    ("--synonym", ""),
    ("--synonym", "x" * 81),
    ("--note-line", "x" * 301),
])
def test_invalid_expansion_flags_exit_two(tmp_path: Path, extra):
    vault = seeded_vault(tmp_path)
    result = run_cli("search", "element", *extra, "--vault", str(vault),
                     cwd=tmp_path)
    assert result.returncode == 2
    assert result.stderr


def test_too_many_expansion_terms_exit_two(tmp_path: Path):
    vault = seeded_vault(tmp_path)
    arguments = ["search", "element"]
    for _ in range(17):
        arguments += ["--keyword", "term"]
    result = run_cli(*arguments, "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 2
    assert result.stderr
