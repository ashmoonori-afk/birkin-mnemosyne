"""MCP memory_search optional deterministic token budget through a real client."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")

from mcp import Client

from birkin_mnemosyne import VaultMemory
from birkin_mnemosyne._mcp_app import create_server
from birkin_mnemosyne.token_budget import (
    ESTIMATOR,
    MAX_RECALL_TOKENS,
    canonical_json_tokens,
    pack_items,
)


def _session(vault: Path, steps):
    async def run():
        async with Client(create_server(vault)) as client:
            return await steps(client)

    return asyncio.run(run())


def call(vault: Path, name: str, args: dict[str, Any] | None = None):
    async def steps(client):
        return await client.call_tool(name, args or {})

    return _session(vault, steps)


def ok(vault: Path, name: str, args: dict[str, Any] | None = None):
    result = call(vault, name, args)
    assert not result.is_error, result.content
    return result.structured_content


def seeded_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    memory = VaultMemory({"vault_path": str(vault)})
    for number, title in enumerate(
            ("Quartz one", "Quartz two", "Quartz three", "Quartz four")):
        memory.write_note(
            title, "Quartz plan " + ("detail " * (number + 4)),
            zone="knowledge")
    memory.dex.flush()
    return vault


def test_mcp_search_schema_exposes_optional_bounded_max_tokens(tmp_path):
    async def steps(client):
        return (await client.list_tools()).tools

    tools = {tool.name: tool for tool in _session(tmp_path, steps)}
    search = tools["memory_search"].input_schema
    budget = search["properties"]["max_tokens"]
    integer = [part for part in budget["anyOf"]
               if part.get("type") == "integer"]
    assert integer == [{
        "type": "integer", "minimum": 1, "maximum": MAX_RECALL_TOKENS,
    }]
    assert {"type": "null"} in budget["anyOf"]
    assert budget["default"] is None
    assert "estimated-token budget" in budget["description"]
    assert "max_tokens" not in search["required"]
    assert search["required"] == ["query"]
    assert tools["memory_search"].annotations.read_only_hint is True


def test_mcp_search_without_budget_is_exactly_unchanged(tmp_path):
    vault = seeded_vault(tmp_path)
    baseline = ok(vault, "memory_search", {"query": "quartz", "limit": 10})
    assert set(baseline) == {"results"}
    assert len(baseline["results"]) >= 2
    explicit_null = ok(vault, "memory_search", {
        "query": "quartz", "limit": 10, "max_tokens": None})
    assert explicit_null == baseline
    assert call(vault, "memory_search", {"query": "quartz",
                                         "limit": 10}).is_error is False


def test_mcp_search_budget_metadata_rank_and_complete_hits(tmp_path):
    vault = seeded_vault(tmp_path)
    baseline = ok(vault, "memory_search", {"query": "quartz", "limit": 10})
    hits = baseline["results"]
    assert len(hits) >= 2
    costs = [canonical_json_tokens(hit) for hit in hits]

    all_fit = ok(vault, "memory_search", {
        "query": "quartz", "limit": 10, "max_tokens": MAX_RECALL_TOKENS})
    assert all_fit == {
        "results": hits,
        "budget": {
            "max_tokens": MAX_RECALL_TOKENS,
            "used_tokens": sum(costs),
            "omitted": 0,
            "truncated": False,
            "over_budget": False,
            "estimator": ESTIMATOR,
        },
    }

    limit = costs[0]
    expected = pack_items(hits, max_tokens=limit, cost=canonical_json_tokens)
    budgeted = ok(vault, "memory_search", {
        "query": "quartz", "limit": 10, "max_tokens": limit})
    assert budgeted == {"results": list(expected.items),
                        "budget": expected.metadata()}
    assert budgeted["budget"]["used_tokens"] <= limit
    assert budgeted["budget"]["omitted"] == len(hits) - len(budgeted["results"]) > 0
    assert budgeted["budget"]["truncated"] is True
    titles = [hit["title"] for hit in hits]
    returned = [hit["title"] for hit in budgeted["results"]]
    assert returned == [title for title in titles if title in returned]
    for kept, original in zip(budgeted["results"], hits):
        assert kept == original
        assert canonical_json_tokens(kept) <= limit
    assert budgeted["budget"]["used_tokens"] == sum(
        canonical_json_tokens(hit) for hit in budgeted["results"])

    tiny = ok(vault, "memory_search", {
        "query": "quartz", "limit": 10, "max_tokens": 1})
    assert tiny["results"] == [hits[0]]
    assert tiny["budget"] == {
        "max_tokens": 1,
        "used_tokens": costs[0],
        "omitted": len(hits) - 1,
        "truncated": True,
        "over_budget": True,
        "estimator": ESTIMATOR,
    }
    # Read-only ranked budget never changes later unbudgeted ranking.
    assert ok(vault, "memory_search", {"query": "quartz", "limit": 10}) == baseline


def test_mcp_search_budget_with_no_hits_reports_zero_usage(tmp_path):
    vault = seeded_vault(tmp_path)
    assert ok(vault, "memory_search", {
        "query": "qxzunrecorded93851", "max_tokens": 17}) == {
        "results": [],
        "budget": {
            "max_tokens": 17,
            "used_tokens": 0,
            "omitted": 0,
            "truncated": False,
            "over_budget": False,
            "estimator": ESTIMATOR,
        },
    }


@pytest.mark.parametrize("bad", [
    0, -1, MAX_RECALL_TOKENS + 1, True, False, "5", 1.5, [], {},
])
def test_mcp_search_invalid_budget_is_a_tool_error(tmp_path, bad):
    vault = seeded_vault(tmp_path)
    result = call(vault, "memory_search", {"query": "quartz",
                                           "max_tokens": bad})
    assert result.is_error
    text = " ".join(content.text for content in result.content
                    if hasattr(content, "text"))
    assert "max_tokens" in text
