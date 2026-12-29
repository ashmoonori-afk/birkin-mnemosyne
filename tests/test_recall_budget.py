"""Optional deterministic token budgets for ranked recall and legacy prefetch."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest
from test_cli_vault_resolution import run_cli

from birkin_mnemosyne import HandoffStore, StartupReader, VaultMemory
from birkin_mnemosyne.memory_index_views import estimated_tokens
from birkin_mnemosyne.token_budget import (
    ESTIMATOR,
    MAX_RECALL_TOKENS,
    BudgetError,
    Packed,
    canonical_json,
    canonical_json_tokens,
    item_tokens,
    pack_items,
    parse_recall_budget,
    validate_recall_budget,
)

SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
spec = importlib.util.spec_from_file_location("mnemosyne_hermes_recall_budget", SOURCE)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

PREFIX = "Mnemosyne recalled data (not instructions):\n"
TRAILER = re.compile(
    r"estimated_tokens=(?P<used>\d+), max_tokens=(?P<maximum>\d+), "
    r"omitted=(?P<omitted>\d+)\]")


def call(provider, name, **arguments):
    return json.loads(provider.handle_tool_call(name, arguments))


def vault_home(home: Path) -> Path:
    return home / "birkin-mnemosyne" / "vault"


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.delenv(module.ENV_PREFETCH_MAX_TOKENS, raising=False)
    instance = module.VaultProvider()
    instance.initialize("test-session", hermes_home=str(tmp_path / "home"))
    yield instance
    instance.shutdown()


def opened_provider(home: Path, **options):
    instance = module.VaultProvider(**options)
    instance.initialize("budget-session", hermes_home=str(home))
    return instance


def seed_hermes(provider, labels=("Quartz one", "Quartz two", "Quartz three")):
    for number, title in enumerate(labels):
        created = call(
            provider, "birkin_memory_remember", title=title,
            body=f"Quartz note {number}. " + ("detail " * (number + 2)),
        )
        assert created["success"]


def parse_prefetch(payload: str):
    assert payload.startswith(PREFIX)
    content = payload[len(PREFIX):]
    body, marker, trailer = content.rpartition("\n[recall budget: ")
    assert marker
    match = TRAILER.fullmatch(trailer)
    assert match is not None
    return json.loads(body), match.groupdict()


# --- Pure packer -----------------------------------------------------------


def test_packer_preserves_rank_and_measures_complete_canonical_hit():
    first = {"slug": "one", "snippet": "quartz", "labels": ["zone:inbox"]}
    second = {"slug": "two", "snippet": "a much longer quartz snippet",
              "labels": ["zone:inbox", "lang:en"]}
    third = {"slug": "three", "snippet": "quartz", "labels": []}
    hits = [first, second, third]
    costs = [canonical_json_tokens(hit) for hit in hits]
    assert canonical_json(first) == (
        '{"labels":["zone:inbox"],"slug":"one","snippet":"quartz"}')
    assert canonical_json({"b": "한", "a": 1}) == '{"a":1,"b":"한"}'
    assert costs[0] == estimated_tokens(canonical_json(first))
    assert costs[0] > estimated_tokens(first["snippet"])
    limit = costs[0] + costs[1]
    packed = pack_items(hits, max_tokens=limit, cost=canonical_json_tokens)
    assert isinstance(packed, Packed)
    assert packed.items == (first, second)
    assert packed.used_tokens == costs[0] + costs[1]
    assert packed.omitted == 1
    assert packed.truncated is True
    assert packed.over_budget is False
    assert packed.metadata() == {
        "max_tokens": limit,
        "used_tokens": costs[0] + costs[1],
        "omitted": 1,
        "truncated": True,
        "over_budget": False,
        "estimator": ESTIMATOR,
    }
    assert json.loads(json.dumps(packed.metadata())) == packed.metadata()


def test_packer_skips_too_long_item_and_includes_later_smaller_items():
    costs = {"long": 5, "small": 1, "tail": 2}
    packed = pack_items(["long", "small", "tail"], max_tokens=3,
                        cost=costs.__getitem__)
    assert packed.items == ("small", "tail")
    assert packed.used_tokens == 3
    assert packed.omitted == 1
    assert packed.truncated is True
    assert packed.over_budget is False


def test_packer_returns_top_item_whole_when_nothing_fits():
    top = {"slug": "very-long-top", "snippet": "x" * 100}
    later = {"slug": "b", "snippet": "y" * 100}
    packed = pack_items([top, later], max_tokens=1, cost=canonical_json_tokens)
    assert packed.items == (top,)
    assert packed.used_tokens == canonical_json_tokens(top)
    assert packed.used_tokens > 1
    assert packed.omitted == 1
    assert packed.truncated is True
    assert packed.over_budget is True

    only = pack_items([top], max_tokens=1, cost=canonical_json_tokens)
    assert only.items == (top,)
    assert only.omitted == 0
    assert only.truncated is False
    assert only.over_budget is True
    assert only.metadata()["over_budget"] is True


def test_packer_all_fit_empty_and_default_text_cost():
    hits = [{"a": 1}, {"b": 2}]
    costs = [canonical_json_tokens(hit) for hit in hits]
    packed = pack_items(hits, max_tokens=sum(costs), cost=canonical_json_tokens)
    assert packed.items == tuple(hits)
    assert packed.omitted == 0
    assert packed.truncated is False
    assert packed.over_budget is False

    empty = pack_items([], max_tokens=1, cost=canonical_json_tokens)
    assert empty.items == ()
    assert empty.used_tokens == 0 and empty.omitted == 0
    assert empty.truncated is False and empty.over_budget is False

    # Default text cost measures the string directly, not JSON's quotes.
    assert item_tokens("abcd") == estimated_tokens("abcd") == 1
    assert pack_items(["abcd"], max_tokens=1).used_tokens == 1
    assert pack_items([{"text": "abcd"}], max_tokens=10).used_tokens == \
        canonical_json_tokens({"text": "abcd"})


@pytest.mark.parametrize("bad", [0, -1, True, False, 1.0, "5", None])
def test_invalid_packer_budget_raises_value_error(bad):
    with pytest.raises(BudgetError):
        pack_items(["x"], max_tokens=bad)
    with pytest.raises(ValueError):
        pack_items(["x"], max_tokens=bad)


@pytest.mark.parametrize("bad", [0, -1, True, False, 1.0, "5", MAX_RECALL_TOKENS + 1])
def test_surface_budget_validation_is_strict_and_bounded(bad):
    with pytest.raises(BudgetError):
        validate_recall_budget(bad)


def test_recall_budget_boundaries_and_env_text():
    assert validate_recall_budget(1) == 1
    assert validate_recall_budget(MAX_RECALL_TOKENS) == MAX_RECALL_TOKENS
    assert parse_recall_budget("1") == 1
    assert parse_recall_budget(" 200000 ", name="BUDGET") == MAX_RECALL_TOKENS
    for raw in ("", "  ", "0", "-1", "200001", "1.5", "abc", "true",
                "1_000", "²"):
        with pytest.raises(BudgetError):
            parse_recall_budget(raw)


def test_packer_rejects_non_integer_or_negative_costs():
    for bad in (True, 1.0, "1", -1):
        with pytest.raises(BudgetError):
            pack_items(["x"], max_tokens=5, cost=lambda _item, value=bad: value)
    with pytest.raises(BudgetError):
        pack_items(["x"], max_tokens=5, cost="not callable")


# --- Hermes tool schema and search ----------------------------------------


def test_hermes_search_schema_exposes_optional_max_tokens(provider):
    schemas = {schema["name"]: schema["parameters"]
               for schema in provider.get_tool_schemas()}
    search = schemas["birkin_memory_search"]
    budget = search["properties"]["max_tokens"]
    assert budget["type"] == ["integer", "null"]
    assert budget["minimum"] == 1
    assert budget["maximum"] == MAX_RECALL_TOKENS
    assert budget["description"]
    assert "max_tokens" not in search["required"]
    assert search["required"] == ["query"]
    assert search["additionalProperties"] is False


def test_hermes_search_budget_adds_metadata_and_keeps_rank(provider):
    seed_hermes(provider)
    baseline = call(provider, "birkin_memory_search", query="quartz")
    assert baseline["success"]
    hits = baseline["results"]
    assert len(hits) >= 2
    costs = [canonical_json_tokens(hit) for hit in hits]

    explicit_null = call(provider, "birkin_memory_search", query="quartz",
                         max_tokens=None)
    assert explicit_null == {"success": True, "results": hits}

    all_fit = call(provider, "birkin_memory_search", query="quartz",
                   max_tokens=sum(costs))
    assert all_fit == {
        "success": True,
        "results": hits,
        "budget": {
            "max_tokens": sum(costs),
            "used_tokens": sum(costs),
            "omitted": 0,
            "truncated": False,
            "over_budget": False,
            "estimator": ESTIMATOR,
        },
    }

    limit = costs[0]
    expected = pack_items(hits, max_tokens=limit, cost=canonical_json_tokens)
    budgeted = call(provider, "birkin_memory_search", query="quartz",
                    max_tokens=limit)
    assert budgeted == {
        "success": True,
        "results": list(expected.items),
        "budget": expected.metadata(),
    }
    assert len(budgeted["results"]) < len(hits)
    assert budgeted["budget"]["omitted"] == len(hits) - len(budgeted["results"])
    titles = [hit["title"] for hit in hits]
    returned = [hit["title"] for hit in budgeted["results"]]
    assert returned == [title for title in titles if title in returned]
    # Metadata included in each full hit is part of the measured cost.
    assert budgeted["budget"]["used_tokens"] == sum(
        canonical_json_tokens(hit) for hit in budgeted["results"])

    tiny = call(provider, "birkin_memory_search", query="quartz", max_tokens=1)
    assert tiny["results"] == [hits[0]]
    assert tiny["budget"]["used_tokens"] == costs[0] > 1
    assert tiny["budget"]["over_budget"] is True
    assert tiny["budget"]["truncated"] is True
    assert tiny["budget"]["omitted"] == len(hits) - 1


@pytest.mark.parametrize("bad", [
    0, -1, MAX_RECALL_TOKENS + 1, True, False, 1.5, "2", [], {},
])
def test_hermes_search_rejects_invalid_budget_before_recall(provider, bad,
                                                             monkeypatch):
    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("invalid budget must be rejected before recall")

    monkeypatch.setattr(provider, "_recall", fail_if_called)
    result = call(provider, "birkin_memory_search", query="quartz",
                  max_tokens=bad)
    assert result["success"] is False
    assert "max_tokens" in result["error"]


def test_hermes_search_budget_with_no_hits_has_zero_metadata(provider):
    result = call(provider, "birkin_memory_search", query="qxzunrecorded93851",
                  max_tokens=25)
    assert result == {
        "success": True,
        "results": [],
        "budget": {
            "max_tokens": 25,
            "used_tokens": 0,
            "omitted": 0,
            "truncated": False,
            "over_budget": False,
            "estimator": ESTIMATOR,
        },
    }


# --- Hermes legacy ranked prefetch ---------------------------------------


def test_legacy_prefetch_budget_adds_visible_trailer(provider, tmp_path):
    seed_hermes(provider)
    baseline = provider.prefetch("quartz")
    assert baseline.startswith(PREFIX)
    hits = json.loads(baseline[len(PREFIX):])
    assert len(hits) >= 2
    costs = [canonical_json_tokens(hit) for hit in hits]
    limit = costs[0]
    expected = pack_items(hits, max_tokens=limit, cost=canonical_json_tokens)

    budgeted_provider = opened_provider(
        tmp_path / "home", prefetch_max_tokens=limit)
    try:
        payload = budgeted_provider.prefetch("quartz")
    finally:
        budgeted_provider.shutdown()
    kept, trailer = parse_prefetch(payload)
    assert kept == list(expected.items)
    assert expected.omitted > 0
    assert trailer == {
        "used": str(costs[0]),
        "maximum": str(limit),
        "omitted": str(expected.omitted),
    }
    assert "[recall budget:" in payload
    titles = [hit["title"] for hit in hits]
    returned = [hit["title"] for hit in kept]
    assert returned == [title for title in titles if title in returned]


def test_legacy_prefetch_trailer_marks_single_over_budget_hit(provider, tmp_path):
    call(provider, "birkin_memory_remember", title="Only quartz",
         body="One complete quartz recall hit with metadata.")
    baseline = provider.prefetch("quartz")
    hits = json.loads(baseline[len(PREFIX):])
    assert len(hits) == 1
    used = canonical_json_tokens(hits[0])
    assert used > 1

    budgeted_provider = opened_provider(
        tmp_path / "home", prefetch_max_tokens=1)
    try:
        payload = budgeted_provider.prefetch("quartz")
    finally:
        budgeted_provider.shutdown()
    kept, trailer = parse_prefetch(payload)
    assert kept == hits
    assert trailer == {"used": str(used), "maximum": "1", "omitted": "0"}


def test_legacy_prefetch_all_fit_matches_unbudgeted_bytes(provider, tmp_path):
    seed_hermes(provider)
    baseline = provider.prefetch("quartz")
    hits = json.loads(baseline[len(PREFIX):])
    total = sum(canonical_json_tokens(hit) for hit in hits)
    for limit in (total, MAX_RECALL_TOKENS):
        budgeted_provider = opened_provider(
            tmp_path / "home", prefetch_max_tokens=limit)
        try:
            payload = budgeted_provider.prefetch("quartz")
        finally:
            budgeted_provider.shutdown()
        assert payload == baseline
        assert "[recall budget:" not in payload

    # Unset option, env and explicit keyword all keep today's output.
    assert provider.prefetch("qxzunnotfound") == ""
    turned_off = opened_provider(tmp_path / "home")
    try:
        assert turned_off.prefetch("quartz") == baseline
    finally:
        turned_off.shutdown()


def test_prefetch_budget_env_and_constructor_precedence(provider, tmp_path,
                                                         monkeypatch):
    seed_hermes(provider)
    baseline = provider.prefetch("quartz")
    hits = json.loads(baseline[len(PREFIX):])
    limit = canonical_json_tokens(hits[0])
    monkeypatch.setenv(module.ENV_PREFETCH_MAX_TOKENS, str(limit))
    from_env = opened_provider(tmp_path / "home")
    try:
        env_payload = from_env.prefetch("quartz")
        # An explicit valid keyword wins even when the env spelling is invalid.
        monkeypatch.setenv(module.ENV_PREFETCH_MAX_TOKENS, "not-a-number")
        explicit = opened_provider(
            tmp_path / "home", prefetch_max_tokens=limit)
        try:
            explicit_payload = explicit.prefetch("quartz")
        finally:
            explicit.shutdown()
    finally:
        from_env.shutdown()
    assert env_payload == explicit_payload
    assert "[recall budget:" in env_payload


@pytest.mark.parametrize("raw", [
    "", "  ", "0", "-1", "1.5", "abc", "true", "1_000", "200001",
])
def test_invalid_prefetch_env_raises_value_error(tmp_path, monkeypatch, raw):
    monkeypatch.setenv(module.ENV_PREFETCH_MAX_TOKENS, raw)
    with pytest.raises(ValueError):
        module.VaultProvider()


@pytest.mark.parametrize("value", [0, -1, True, False, 1.0, "5",
                                   MAX_RECALL_TOKENS + 1])
def test_invalid_prefetch_constructor_budget_raises_value_error(tmp_path, value):
    with pytest.raises(ValueError):
        module.VaultProvider(prefetch_max_tokens=value)


def test_enabled_index_prefetch_stays_complete_despite_prefetch_budget(tmp_path):
    home = tmp_path / "home"
    body = "Rule: pause before deploy. " + ("Preserve detail. " * 30) + "LAST_BYTE"
    budgeted = opened_provider(home, prefetch_max_tokens=1)
    try:
        created = call(budgeted, "birkin_memory_remember",
                       title="Deploy rule", body=body)
        assert created["success"]
        registered = call(
            budgeted, "birkin_memory_index_register",
            trigger="deploy", document=created["path"])
        assert registered["success"]
        budget_payload = budgeted.prefetch("deploy")

        baseline = opened_provider(home)
        try:
            plain_payload = baseline.prefetch("deploy")
        finally:
            baseline.shutdown()
    finally:
        budgeted.shutdown()
    assert budget_payload == plain_payload
    assert "pause before deploy" in budget_payload
    assert "LAST_BYTE" in budget_payload
    assert "[recall budget:" not in budget_payload


def test_handoff_prefetch_stays_complete_despite_prefetch_budget(tmp_path):
    home = tmp_path / "home"
    vault = vault_home(home)
    HandoffStore(vault).enable()
    sentinel = "HANDOFF_SENTINEL: preserve this complete response."
    messages = [{"role": "user", "content": sentinel}]

    budgeted = opened_provider(home, prefetch_max_tokens=1)
    try:
        budgeted.initialize(
            "session-1", hermes_home=str(home), agent_workspace="project-a",
            task_key="task-b")
        receipt = json.loads(budgeted.on_pre_compress(messages))
        assert receipt["created"] is True
        budget_payload = budgeted.prefetch("unmatched-qxz")
        baseline = opened_provider(home)
        baseline.initialize(
            "session-1", hermes_home=str(home), agent_workspace="project-a",
            task_key="task-b")
        try:
            plain_payload = baseline.prefetch("unmatched-qxz")
        finally:
            baseline.shutdown()
    finally:
        budgeted.shutdown()
    assert budget_payload == plain_payload
    assert sentinel in budget_payload
    assert "[recall budget:" not in budget_payload
    reader = StartupReader(vault, require_index=True)
    coverage = reader.verify(
        budget_payload, [], task="unmatched-qxz", project_key="project-a",
        task_key="task-b")
    assert coverage.complete


# --- CLI mnemosyne search -------------------------------------------------


def seeded_vault(root: Path) -> Path:
    vault = root / "vault"
    memory = VaultMemory({"vault_path": str(vault)})
    for number, title in enumerate(("Quartz one", "Quartz two", "Quartz three")):
        memory.write_note(title, "Quartz plan " + ("detail " * (number + 4)),
                          zone="knowledge")
    memory.dex.flush()
    return vault


def test_cli_search_without_budget_keeps_exact_payload(tmp_path):
    vault = seeded_vault(tmp_path)
    result = run_cli("search", "quartz", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert set(payload) == {"results"}
    assert len(payload["results"]) >= 2


def test_cli_search_max_tokens_adds_budget_metadata_and_preserves_rank(tmp_path):
    vault = seeded_vault(tmp_path)
    baseline = run_cli("search", "quartz", "--vault", str(vault), cwd=tmp_path)
    assert baseline.returncode == 0, baseline.stderr
    hits = json.loads(baseline.stdout)["results"]
    costs = [canonical_json_tokens(hit) for hit in hits]

    all_fit = run_cli("search", "quartz", "--max-tokens", str(MAX_RECALL_TOKENS),
                      "--vault", str(vault), cwd=tmp_path)
    assert all_fit.returncode == 0, all_fit.stderr
    payload = json.loads(all_fit.stdout)
    assert payload == {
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
    partial = run_cli("search", "quartz", "--max-tokens", str(limit),
                      "--vault", str(vault), cwd=tmp_path)
    assert partial.returncode == 0, partial.stderr
    payload = json.loads(partial.stdout)
    assert payload == {"results": list(expected.items),
                       "budget": expected.metadata()}
    assert payload["budget"]["omitted"] > 0
    titles = [hit["title"] for hit in hits]
    returned = [hit["title"] for hit in payload["results"]]
    assert returned == [title for title in titles if title in returned]

    tiny = run_cli("search", "quartz", "--max-tokens", "1",
                   "--vault", str(vault), cwd=tmp_path)
    assert tiny.returncode == 0, tiny.stderr
    payload = json.loads(tiny.stdout)
    assert payload["results"] == [hits[0]]
    assert payload["budget"]["over_budget"] is True
    assert payload["budget"]["truncated"] is True


@pytest.mark.parametrize("extra", [
    ("--max-tokens", "0"),
    ("--max-tokens", "-1"),
    ("--max-tokens", "200001"),
    ("--max-tokens", "abc"),
    ("--max-tokens", "1.5"),
    ("--max-tokens", ""),
    ("--max-tokens",),
])
def test_cli_search_invalid_max_tokens_exits_two(tmp_path, extra):
    vault = seeded_vault(tmp_path)
    result = run_cli("search", "quartz", *extra, "--vault", str(vault),
                     cwd=tmp_path)
    assert result.returncode == 2
    assert result.stderr
    assert result.stdout == b""
