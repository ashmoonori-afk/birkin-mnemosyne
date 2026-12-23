"""Hermes INDEX registration: explicit, additive, and visible to later prefetch."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from birkin_mnemosyne import MemoryIndex

SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
spec = importlib.util.spec_from_file_location("mnemosyne_hermes_index_register", SOURCE)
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


def test_index_register_schema_is_additive(provider):
    schemas = {schema["name"]: schema["parameters"]
               for schema in provider.get_tool_schemas()}
    register = schemas["birkin_memory_index_register"]
    assert set(register["required"]) == {"trigger", "document"}
    assert register["additionalProperties"] is False


def test_register_makes_a_new_note_reachable_from_prefetch(provider, tmp_path):
    MemoryIndex(vault_home(tmp_path)).enable()
    created = call(provider, "birkin_memory_remember", title="Deploy rule",
                   body="Rule: pause before deploy.")
    assert created["success"] and created["path"] == "knowledge/deploy-rule.md"
    assert provider.prefetch("deploy") == ""

    registered = call(provider, "birkin_memory_index_register",
                      trigger="deploy", document=created["path"])
    assert registered["success"] and registered["entries"] == 1
    assert "deploy" in registered["body"]

    context = provider.prefetch("deploy")
    assert "pause before deploy" in context
    assert "deploy" in provider.system_prompt_block()


def test_registration_is_idempotent(provider, tmp_path):
    MemoryIndex(vault_home(tmp_path)).enable()
    created = call(provider, "birkin_memory_remember", title="Route me",
                   body="A routable note.")
    first = call(provider, "birkin_memory_index_register",
                 trigger="route", document=created["path"])
    second = call(provider, "birkin_memory_index_register",
                  trigger="route", document=created["path"])
    assert first["success"] and second["success"]
    assert first["entries"] == second["entries"] == 1


def test_register_rejects_paths_outside_the_vault(provider, tmp_path):
    MemoryIndex(vault_home(tmp_path)).enable()
    call(provider, "birkin_memory_remember", title="Safe", body="Safe note.")
    result = call(provider, "birkin_memory_index_register",
                  trigger="escape", document="../outside.md")
    assert not result["success"]


def test_register_requires_a_primary_context(provider, tmp_path):
    MemoryIndex(vault_home(tmp_path)).enable()
    created = call(provider, "birkin_memory_remember", title="Scoped", body="Body.")
    result = json.loads(provider.handle_tool_call(
        "birkin_memory_index_register",
        {"trigger": "scope", "document": created["path"]},
        agent_context="subagent",
    ))
    assert not result["success"] and "primary" in result["error"]
    assert index_entries(vault_home(tmp_path)) == 0


def test_max_tokens_must_be_positive(provider, tmp_path):
    MemoryIndex(vault_home(tmp_path)).enable()
    created = call(provider, "birkin_memory_remember", title="Budgeted", body="Body.")
    result = call(provider, "birkin_memory_index_register",
                  trigger="budget", document=created["path"], max_tokens=0)
    assert not result["success"]


def index_entries(vault: Path) -> int:
    return len(MemoryIndex(vault).read().entries)


def test_first_registration_enables_the_index_and_says_so(provider, tmp_path):
    created = call(provider, "birkin_memory_remember", title="Deploy", body="Pause.")
    call(provider, "birkin_memory_remember", title="Coffee", body="Zirconium espresso.")
    assert "coffee" in provider.prefetch("zirconium")
    assert not MemoryIndex(vault_home(tmp_path)).read().enabled
    result = call(provider, "birkin_memory_index_register",
                  trigger="deploy", document=created["path"])
    assert result["success"]
    assert MemoryIndex(vault_home(tmp_path)).read().enabled
    assert provider.prefetch("zirconium") == ""   # unrouted: search only from now on
    tool = next(schema for schema in provider.get_tool_schemas()
                if schema["name"] == "birkin_memory_index_register")
    assert "enables the INDEX" in tool["description"]
    assert set(result) <= set(module.ToolResponse.__annotations__)
