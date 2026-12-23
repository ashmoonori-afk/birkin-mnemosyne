"""Hermes prefetch reuses one StartupReader without serving stale source bytes."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from birkin_mnemosyne import MemoryIndex

SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
spec = importlib.util.spec_from_file_location("mnemosyne_hermes_prefetch", SOURCE)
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


def test_readme_states_the_host_ceiling_on_unspilled_recall():
    readme = SOURCE.with_name("README.md").read_text(encoding="utf-8")
    assert "at least 100,000 characters" in readme
