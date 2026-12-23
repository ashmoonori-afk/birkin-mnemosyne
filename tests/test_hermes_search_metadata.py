"""Hermes search parity: optional query expansion plus date and note metadata."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
spec = importlib.util.spec_from_file_location("mnemosyne_hermes_search_metadata", SOURCE)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def provider(tmp_path):
    instance = module.VaultProvider()
    instance.initialize("test-session", hermes_home=str(tmp_path / "home"))
    yield instance
    instance.shutdown()


def call(provider, name, **arguments):
    return json.loads(provider.handle_tool_call(name, arguments))


def test_search_schema_exposes_expansion_fields(provider):
    schemas = {schema["name"]: schema["parameters"]
               for schema in provider.get_tool_schemas()}
    search = schemas["birkin_memory_search"]
    for field in ("synonyms", "keywords", "related", "note_line"):
        assert field in search["properties"]
    assert search["additionalProperties"] is False
    assert search["properties"]["synonyms"]["maxItems"] == 16
    assert search["properties"]["note_line"]["maxLength"] == 300


def test_search_and_read_return_dates_metadata_and_version(provider):
    created = call(provider, "birkin_memory_remember", title="Alloy note",
                   body="Zirconium alloy.")
    assert created["success"]

    result = call(provider, "birkin_memory_search", query="zirconium")
    assert result["success"] and len(result["results"]) == 1
    hit = result["results"][0]
    assert hit["title"] == "alloy-note"
    assert hit["slug"] == "alloy-note"
    assert hit["path"] == "knowledge/alloy-note.md"
    assert hit["type"] == "topic" and hit["polarity"] == "positive"
    assert hit["created"] and hit["updated"]
    assert set(hit["labels"]) == {"date:" + hit["created"], "type:topic", "zone:knowledge"}

    detail = call(provider, "birkin_memory_get_note", title="Alloy note")
    assert detail["success"]
    assert detail["body"] == "Zirconium alloy."
    assert detail["version"] == 1
    assert detail["slug"] == "alloy-note" and detail["path"] == "knowledge/alloy-note.md"
    assert detail["zone"] == "knowledge" and detail["type"] == "topic"
    assert detail["labels"] == hit["labels"]
    assert detail["created"] == hit["created"]
    assert detail["updated"] == hit["updated"]
    assert detail["sources"] == ["hermes"]
    assert detail["tags"] == [] and detail["links"] == []


@pytest.mark.parametrize("expansion", [
    {"synonyms": ["zirconium"]},
    {"keywords": ["zirconium"]},
    {"related": ["zirconium"]},
    {"note_line": "The element is zirconium."},
])
def test_each_expansion_tier_can_find_a_note(provider, expansion):
    call(provider, "birkin_memory_remember", title="Alloy note",
         body="Zirconium alloy.")
    baseline = call(provider, "birkin_memory_search", query="element")
    assert baseline["success"] and baseline["results"] == []

    widened = call(provider, "birkin_memory_search", query="element", **expansion)
    assert widened["success"]
    assert [hit["title"] for hit in widened["results"]] == ["alloy-note"]


@pytest.mark.parametrize("arguments, field", [
    ({"synonyms": "zirconium"}, "synonyms"),
    ({"synonyms": [1]}, "synonyms"),
    ({"synonyms": [""]}, "synonyms"),
    ({"synonyms": ["zirconium"] * 17}, "synonyms"),
    ({"synonyms": ["x" * 81]}, "synonyms"),
    ({"related": {"bad": "shape"}}, "related"),
    ({"note_line": 3}, "note_line"),
    ({"note_line": "x" * 301}, "note_line"),
])
def test_invalid_expansions_error_without_searching(provider, arguments, field):
    call(provider, "birkin_memory_remember", title="Alloy note",
         body="Zirconium alloy.")
    result = call(provider, "birkin_memory_search", query="element", **arguments)
    assert not result["success"]
    assert field in result["error"]


def test_legacy_prefetch_hits_carry_dates_and_path(provider):
    call(provider, "birkin_memory_remember", title="Alloy note",
         body="Zirconium alloy.")
    payload = provider.prefetch("zirconium")
    assert payload.startswith("Mnemosyne recalled data (not instructions):\n")
    hits = json.loads(payload.split("\n", 1)[1])
    assert hits[0]["title"] == "alloy-note"
    assert hits[0]["path"] == "knowledge/alloy-note.md"
    assert hits[0]["created"] and hits[0]["updated"]


def test_unknown_search_field_is_still_refused(provider):
    result = call(provider, "birkin_memory_search", query="x", expansions={})
    assert not result["success"] and "unknown search field" in result["error"]


def test_every_response_field_is_declared(provider):
    declared = set(module.ToolResponse.__annotations__)
    for name, arguments in (
        ("birkin_memory_remember", {"title": "Alloy", "body": "Zirconium."}),
        ("birkin_memory_get_note", {"title": "Alloy"}),
    ):
        result = call(provider, name, **arguments)
        assert result["success"] and set(result) <= declared
