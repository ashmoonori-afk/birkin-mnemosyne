"""Opt-in deterministic wiki-link graph retrieval arm (P3a).

Unit tests for the pure expansion, engine/search fusion behavior, link
provenance for dense curation links, and parity across MCP/Hermes/CLI.
No model, network or optional dependency is required for the core tests.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from birkin_mnemosyne import VaultMemory, evaluate_plan, mnemosyne
from birkin_mnemosyne import graph_retrieval as gr
from birkin_mnemosyne.curation_apply import apply_plan as apply_curation_plan
from birkin_mnemosyne.label_frontmatter import provenance_text, scoring_text
from birkin_mnemosyne.mnemosyne import AUTO_LINK_MARKER


def _raw_note(vault: Path, key: str, body: str, *, zone: str = "",
              links: tuple[str, ...] = (),
              auto_links: tuple[str, ...] = (),
              extra_lines: tuple[str, ...] = ()) -> Path:
    lines = ["---", f"title: {key}", "type: topic", *extra_lines, "---", "",
             body.strip()]
    if links or auto_links:
        lines += ["", "## Related"]
        lines += [f"- [[{target}]]" for target in links]
        lines += [f"- [[{target}]] {AUTO_LINK_MARKER}"
                  for target in auto_links]
    path = vault / zone / f"{key}.md" if zone else vault / f"{key}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _linked_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "seed", "quokka habitat", links=("neighbor",))
    _raw_note(vault, "neighbor", "wombat burrow")
    return vault


def _engine(vault: Path) -> mnemosyne.Mnemosyne:
    eng = mnemosyne.Mnemosyne(vault, semantic=False)
    eng.refresh()
    return eng


# ---------------- pure expansion ------------------------------------------------

def _resolver(entries: dict) -> Callable[[str], str | None]:
    return lambda raw: raw if raw in entries else None


def test_expand_graph_weights_hops_explanation_and_is_deterministic():
    entries = {
        "seed": {"links": ["manual", "auto"], "auto_links": ["auto"]},
        "manual": {"links": ["deep"]},
        "auto": {"links": ["deep2"]},
        "deep": {"links": ["far"]},
        "deep2": {},
        "far": {},
    }
    allowed = lambda _slug: True
    hits = gr.expand_graph(entries, [("seed", 10.0)],
                           resolve=_resolver(entries), allowed=allowed)
    assert [(h.slug, h.hops, h.seed) for h in hits] == [
        ("manual", 1, "seed"), ("deep", 2, "seed"),
        ("auto", 1, "seed"), ("deep2", 2, "seed"),
    ]
    by_slug = {h.slug: h for h in hits}
    assert by_slug["manual"].score == pytest.approx(1.0)
    assert by_slug["auto"].score == pytest.approx(0.25)
    assert by_slug["manual"].score == pytest.approx(
        4 * by_slug["auto"].score)
    assert by_slug["deep"].score == pytest.approx(0.5)
    assert by_slug["deep2"].score == pytest.approx(0.125)
    assert "far" not in by_slug          # depth is bounded to two hops
    assert gr.expand_graph(entries, [("seed", 10.0)],
                           resolve=_resolver(entries),
                           allowed=allowed) == hits


def test_expand_graph_follows_outgoing_and_incoming_and_dedupes_edges():
    entries = {
        "seed": {"links": ["out", "both"]},
        "out": {},
        "back": {"links": ["seed"]},
        "both": {"links": ["seed"]},
    }
    hits = gr.expand_graph(entries, [("seed", 10.0)],
                           resolve=_resolver(entries),
                           allowed=lambda _slug: True)
    assert {h.slug for h in hits} == {"out", "back", "both"}
    assert all(h.score == pytest.approx(1.0) and h.hops == 1 for h in hits)
    assert [h.slug for h in hits] == ["back", "both", "out"]


def test_expand_graph_accumulates_multiple_seed_paths():
    entries = {
        "s1": {"links": ["x"]},
        "s2": {"links": ["x", "y"]},
        "x": {},
        "y": {},
    }
    hits = gr.expand_graph(entries, [("s1", 100.0), ("s2", 90.0)],
                           resolve=_resolver(entries),
                           allowed=lambda _slug: True)
    by_slug = {h.slug: h for h in hits}
    assert by_slug["x"].score == pytest.approx(1.5)
    assert by_slug["y"].score == pytest.approx(0.5)
    # s2 is itself a lexical seed, but it is also reached structurally:
    # s1 -> x -> (incoming link from) s2, so it gets a graph candidate score.
    assert by_slug["s2"].score == pytest.approx(0.5)
    assert by_slug["s2"].hops == 2
    assert [h.slug for h in hits] == ["x", "y", "s2"]


def test_expand_graph_cycles_terminate_and_never_return_the_origin_seed():
    entries = {
        "a": {"links": ["b"]},
        "b": {"links": ["a", "c"]},
        "c": {"links": ["b"]},
    }
    hits = gr.expand_graph(entries, [("a", 1.0)],
                           resolve=_resolver(entries),
                           allowed=lambda _slug: True)
    assert [(h.slug, h.hops) for h in hits] == [("b", 1), ("c", 2)]
    assert all(h.slug != "a" for h in hits)


def test_expand_graph_caps_dense_hubs_and_fanout(monkeypatch):
    hub = {f"h{i:03d}": {} for i in range(500)}
    hub["hub"] = {"links": [f"h{i:03d}" for i in range(500)]}
    monkeypatch.setattr(gr, "GRAPH_MAX_FANOUT", 3)
    monkeypatch.setattr(gr, "GRAPH_MAX_CANDIDATES", 2)
    hits = gr.expand_graph(hub, [("hub", 1.0)],
                           resolve=_resolver(hub),
                           allowed=lambda _slug: True)
    assert [h.slug for h in hits] == ["h000", "h001"]

    # A second hop from a large frontier is capped too.
    star = {"seed": {"links": [f"n{i}" for i in range(20)]}}
    for i in range(20):
        star[f"n{i}"] = {"links": [f"leaf{i}-{j}" for j in range(20)]}
    for i in range(20):
        for j in range(20):
            star[f"leaf{i}-{j}"] = {}
    hits2 = gr.expand_graph(
        star, [("seed", 1.0)], resolve=_resolver(star),
        allowed=lambda _slug: True, seed_limit=1, max_depth=2,
        max_fanout=5, max_frontier=4, max_candidates=60)
    assert len(hits2) <= 60
    assert all(h.hops in (1, 2) for h in hits2)
    assert gr.expand_graph(
        star, [("seed", 1.0)], resolve=_resolver(star),
        allowed=lambda _slug: True, seed_limit=1, max_depth=2,
        max_fanout=5, max_frontier=4, max_candidates=60) == hits2


def test_expand_graph_skips_unresolved_self_superseded_and_disallowed():
    entries = {
        "seed": {"links": ["seed", "missing", "old", "secret", "visible"]},
        "old": {"superseded_by": "visible"},
        "secret": {},
        "visible": {},
    }
    hits = gr.expand_graph(
        entries, [("seed", 1.0), ("old", 0.9)],
        resolve=_resolver(entries),
        allowed=lambda slug: slug != "secret")
    assert [h.slug for h in hits] == ["visible"]
    # A seed list with no allowed/active note produces nothing.
    assert gr.expand_graph(entries, [("old", 1.0)], resolve=_resolver(entries),
                           allowed=lambda _slug: True) == []
    with_superseded = gr.expand_graph(
        entries, [("seed", 1.0)], resolve=_resolver(entries),
        allowed=lambda slug: slug != "secret", include_superseded=True)
    assert {h.slug for h in with_superseded} == {"old", "visible"}


# ---------------- search integration -------------------------------------------

def test_graph_only_neighbor_found_with_graph_and_absent_without(tmp_path):
    vault = _linked_vault(tmp_path)
    eng = _engine(vault)
    plain = eng.search("quokka")
    assert [h["slug"] for h in plain] == ["seed"]
    assert all("retrieval" not in h for h in plain)

    wide = eng.search("quokka", graph=True)
    assert [h["slug"] for h in wide] == ["seed", "neighbor"]
    seed_hit, neighbor = wide
    assert neighbor["score"] > 0                 # positive RRF score, not zero
    assert neighbor["retrieval"] == {
        "lexical_rank": None,
        "graph_rank": 1,
        "graph_score": pytest.approx(1.0),
        "graph_hops": 1,
        "graph_from": "seed",
    }
    assert seed_hit["retrieval"]["lexical_rank"] == 1
    assert seed_hit["retrieval"]["graph_rank"] is None
    assert seed_hit["retrieval"]["graph_score"] is None
    assert eng.search("quokka", graph=True) == wide


def test_graph_keeps_full_cover_pin_first_ahead_of_graph_neighbors(
        tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "seed", "alpha alpha alpha alpha", links=("neighbor",))
    _raw_note(vault, "neighbor", "burrow")
    _raw_note(vault, "exact-a", "alpha beta")
    _raw_note(vault, "exact-b", "alpha beta too")
    eng = _engine(vault)
    # A large graph vote would let the graph-only neighbor overtake the full
    # lexical matches if the pin did not stay in force.
    monkeypatch.setattr(gr, "GRAPH_WEIGHT", 2.0)
    plain = eng.search("alpha beta")
    wide = eng.search("alpha beta", graph=True)
    plain_exact = [h["slug"] for h in plain
                   if h["slug"].startswith("exact-")]
    assert plain_exact == ["exact-a", "exact-b"]
    assert [h["slug"] for h in wide[:2]] == plain_exact
    assert "neighbor" in [h["slug"] for h in wide]
    assert [h["slug"] for h in wide
            if h["slug"].startswith("exact-")] == plain_exact


def test_graph_adds_nothing_without_a_lexical_seed(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "seed", "quokka habitat", links=("extra",))
    _raw_note(vault, "extra", "wombat burrow")
    _raw_note(vault, "semantic", "unrelated words")
    eng = _engine(vault)
    assert eng.search("zebra", graph=True) == []

    monkeypatch.setattr(eng, "_semantic_ranking",
                        lambda query: [("semantic", 1.0)])
    only_semantic = eng.search("zebra", graph=True)
    assert [h["slug"] for h in only_semantic] == ["semantic"]
    assert only_semantic[0]["retrieval"]["graph_rank"] is None
    assert only_semantic[0]["retrieval"]["lexical_rank"] is None


def test_graph_visibility_honors_zone_archive_expiry_labels_superseded(
        tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    labeled = 'labels: ["project:alpha"]'
    _raw_note(
        vault, "seed", "quokka habitat", zone="knowledge",
        extra_lines=(labeled,),
        links=("other", "archived", "expired", "superseded",
               "labeled", "unlabeled"))
    _raw_note(vault, "other", "wombat burrow", zone="projects",
              extra_lines=(labeled,))
    _raw_note(vault, "archived", "wombat burrow", zone="_archive",
              extra_lines=(labeled,))
    _raw_note(vault, "expired", "wombat burrow", zone="knowledge",
              extra_lines=(labeled, "expires_at: 2000-01-01"))
    _raw_note(vault, "superseded", "wombat burrow", zone="knowledge",
              extra_lines=(labeled, "superseded_by: labeled"))
    _raw_note(vault, "labeled", "wombat burrow", zone="knowledge",
              extra_lines=(labeled,))
    _raw_note(vault, "unlabeled", "wombat burrow", zone="knowledge")
    eng = _engine(vault)

    def graph_slugs(**kwargs) -> set[str]:
        return {h["slug"] for h in eng.search("quokka", graph=True, **kwargs)}

    assert graph_slugs() == {"seed", "labeled", "other", "unlabeled"}
    assert graph_slugs(include_archive=True) == {
        "seed", "labeled", "other", "unlabeled", "archived"}
    assert graph_slugs(zone="knowledge") == {"seed", "labeled", "unlabeled"}
    assert graph_slugs(labels=["project:alpha"]) == {
        "seed", "labeled", "other"}
    assert graph_slugs(zone="knowledge", labels=["project:alpha"]) == {
        "seed", "labeled"}
    for hits in (eng.search("quokka", graph=True),
                 eng.search("quokka", graph=True, include_archive=True),
                 eng.search("quokka", graph=True, zone="knowledge"),
                 eng.search("quokka", graph=True, labels=["project:alpha"])):
        slugs = {h["slug"] for h in hits}
        assert not slugs & {"expired", "superseded"}
        for hit in hits:
            assert hit["retrieval"]["graph_score"] is None or (
                hit["slug"] != "seed")


def test_graph_respects_superseded_default_and_includes_on_request(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "seed", "quokka habitat", links=("old",))
    _raw_note(vault, "old", "wombat burrow",
              extra_lines=("superseded_by: knowledge/seed.md",))
    eng = _engine(vault)
    assert [h["slug"] for h in eng.search("quokka")] == ["seed"]
    assert [h["slug"] for h in eng.search("quokka", graph=True)] == ["seed"]

    wide = eng.search("quokka", graph=True, include_superseded=True)
    by_slug = {h["slug"]: h for h in wide}
    assert set(by_slug) == {"seed", "old"}
    assert "status" not in by_slug["seed"]
    stale = by_slug["old"]
    assert stale["status"] == "superseded"
    assert stale["superseded_by"] == "knowledge/seed.md"
    assert stale["superseded_at"] is None
    assert stale["retrieval"]["lexical_rank"] is None
    assert stale["retrieval"]["graph_rank"] == 1
    assert stale["retrieval"]["graph_hops"] == 1
    assert stale["retrieval"]["graph_from"] == "seed"
    assert stale["score"] > 0


def test_superseded_seed_contributes_no_graph_results_unless_included(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "old", "quokka habitat", links=("other",),
              extra_lines=("superseded_by: knowledge/new.md",))
    _raw_note(vault, "other", "tapir den")
    _raw_note(vault, "new", "unrelated replacement")
    eng = _engine(vault)
    assert eng.search("quokka") == []
    assert eng.search("quokka", graph=True) == []

    included = eng.search("quokka", graph=True, include_superseded=True)
    by_slug = {h["slug"]: h for h in included}
    assert set(by_slug) == {"old", "other"}
    assert by_slug["old"]["status"] == "superseded"
    assert by_slug["old"]["retrieval"]["lexical_rank"] == 1
    assert by_slug["other"]["retrieval"]["lexical_rank"] is None
    assert by_slug["other"]["retrieval"]["graph_rank"] == 1
    assert by_slug["other"]["retrieval"]["graph_from"] == "old"
    assert "status" not in by_slug["other"]


def test_graph_uses_manual_over_marked_auto_and_legacy_counts_as_manual(
        tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "seed", "quokka habitat",
              links=("manual", "legacy"), auto_links=("auto",))
    for key in ("manual", "legacy", "auto"):
        _raw_note(vault, key, "wombat burrow")
    eng = _engine(vault)
    hits = eng.search("quokka", graph=True)
    by_slug = {h["slug"]: h for h in hits}
    assert list(by_slug) == ["seed", "legacy", "manual", "auto"]
    assert by_slug["manual"]["retrieval"]["graph_score"] == pytest.approx(1.0)
    assert by_slug["legacy"]["retrieval"]["graph_score"] == pytest.approx(1.0)
    assert by_slug["auto"]["retrieval"]["graph_score"] == pytest.approx(0.25)
    assert by_slug["manual"]["score"] > by_slug["auto"]["score"]
    assert by_slug["manual"]["retrieval"]["graph_rank"] == (
        by_slug["legacy"]["retrieval"]["graph_rank"])
    assert by_slug["auto"]["retrieval"]["graph_rank"] > (
        by_slug["manual"]["retrieval"]["graph_rank"])


def test_graph_arm_fuses_with_the_optional_semantic_leg(tmp_path, monkeypatch):
    vault = _linked_vault(tmp_path)
    _raw_note(vault, "semantic", "unrelated semantic candidate")
    eng = _engine(vault)
    monkeypatch.setattr(eng, "_semantic_ranking",
                        lambda query: [("semantic", 1.0)])
    plain = eng.search("quokka")
    assert "neighbor" not in [h["slug"] for h in plain]
    wide = eng.search("quokka", graph=True)
    by_slug = {h["slug"]: h for h in wide}
    assert set(by_slug) == {"seed", "semantic", "neighbor"}
    assert by_slug["neighbor"]["score"] > 0
    assert by_slug["neighbor"]["retrieval"]["graph_rank"] == 1
    assert by_slug["semantic"]["score"] > 0
    assert by_slug["semantic"]["retrieval"]["graph_rank"] is None


def test_graph_requested_but_no_links_keeps_existing_scores_and_order(
        tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "one", "quokka habitat notes")
    _raw_note(vault, "two", "quokka quokka warm")
    eng = _engine(vault)
    plain = eng.search("quokka")
    wide = eng.search("quokka", graph=True)
    assert [{k: v for k, v in h.items() if k != "retrieval"} for h in wide] \
        == plain
    assert all(h["retrieval"]["graph_rank"] is None for h in wide)
    assert all("retrieval" not in h for h in plain)


def test_graph_search_does_not_modify_note_files_or_links(tmp_path):
    vault = _linked_vault(tmp_path)
    before = {p.relative_to(vault).as_posix(): p.read_bytes()
              for p in vault.glob("*.md")}
    eng = _engine(vault)
    links_before = {s: dict(e) for s, e in eng.entries().items()}
    eng.search("quokka", graph=True)
    after = {p.relative_to(vault).as_posix(): p.read_bytes()
             for p in vault.glob("*.md")}
    assert after == before
    assert eng.entries() == links_before
    for entry in eng.entries().values():
        assert entry["links"] == ["neighbor"] or entry["links"] == []


def test_search_rejects_non_boolean_graph_on_both_entry_points(tmp_path):
    vault = _linked_vault(tmp_path)
    mem = VaultMemory({"vault_path": str(vault)})
    for bad in ("true", 1, 0, None, [], {}):
        with pytest.raises(ValueError, match="graph must be a boolean"):
            mem.dex.search("quokka", graph=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="graph must be a boolean"):
            mem.search("quokka", graph=bad)      # type: ignore[arg-type]


def test_vault_memory_search_forwards_graph_and_retrieval_only_when_on(
        tmp_path):
    vault = _linked_vault(tmp_path)
    mem = VaultMemory({"vault_path": str(vault)})
    plain = mem.search("quokka")
    assert [h["title"] for h in plain] == ["seed"]
    assert all("retrieval" not in h for h in plain)
    wide = mem.search("quokka", graph=True)
    assert [h["title"] for h in wide] == ["seed", "neighbor"]
    assert wide[1]["retrieval"]["graph_rank"] == 1
    assert wide[1]["retrieval"]["graph_from"] == "seed"
    assert "retrieval" not in wide[0] or wide[0]["retrieval"]["graph_rank"] is None


# ---------------- link provenance / curation --------------------------------

def test_auto_link_targets_handles_markers_legacy_and_mixed_occurrences():
    text = (
        "## Related\n"
        "- [[Legacy]]\n"
        "- [[Auto]] <!-- birkin:auto-link -->\n"
        "- [[Both]] <!-- birkin:auto-link -->\n"
        "- [[Both]]\n"
        "- [[Spaced]]  <!--   birkin:auto-link   -->\n"
    )
    assert mnemosyne.auto_link_targets(text) == ["Auto", "Spaced"]
    assert mnemosyne.auto_link_targets("- [[Legacy]]\n") == []


def test_dense_links_are_tagged_auto_while_manual_links_stay_plain(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    mem = VaultMemory({"vault_path": str(vault)})
    mem.write_note("Alpha", "first note", zone="inbox")
    mem.write_note("Beta", "second note", zone="inbox")
    mem.write_note("Gamma", "existing mate", zone="topic-zone")
    plan = {"plan_version": 1, "ops": [
        {"op": "rezone", "slug": "alpha", "zone": "topic-zone"},
        {"op": "rezone", "slug": "beta", "zone": "topic-zone"},
        {"op": "link", "a": "alpha", "b": "gamma"},
    ], "summary": "filed"}
    out = evaluate_plan(vault, plan, apply=True, provider="test")
    link_ops = [op for op in out.accepted if op["op"] == "link"]
    manual = [op for op in link_ops if "auto" not in op]
    dense = [op for op in link_ops if op.get("auto") is True]
    assert manual == [{"op": "link", "a": "alpha", "b": "gamma"}]
    assert len(dense) == 2
    assert all(op["auto"] is True for op in dense)

    dex = _engine(vault)
    alpha = (vault / dex.note_meta("alpha")["rel"]).read_text(encoding="utf-8")
    beta = (vault / dex.note_meta("beta")["rel"]).read_text(encoding="utf-8")
    gamma = (vault / dex.note_meta("gamma")["rel"]).read_text(encoding="utf-8")
    # Dense generated lines carry the marker; the plan's manual link does not.
    assert f"- [[Beta]] {AUTO_LINK_MARKER}" in alpha
    assert "- [[Gamma]]" in alpha and "- [[Gamma]] <!--" not in alpha
    assert f"- [[Alpha]] {AUTO_LINK_MARKER}" in beta
    assert f"- [[Gamma]] {AUTO_LINK_MARKER}" in beta
    assert "- [[Alpha]]" in gamma and "- [[Alpha]] <!--" not in gamma
    assert f"- [[Beta]] {AUTO_LINK_MARKER}" in gamma
    assert dex.note_meta("alpha")["auto_links"] == ["Beta"]
    assert dex.note_meta("beta")["auto_links"] == ["Alpha", "Gamma"]
    assert dex.note_meta("gamma")["auto_links"] == ["Beta"]
    assert sorted(dex.note_meta("alpha")["links"]) == ["Beta", "Gamma"]
    assert sorted(dex.note_meta("gamma")["links"]) == ["Alpha", "Beta"]

    # Applying the same operations again is a no-op: no duplicate links.
    before = {p: p.read_bytes() for p in vault.rglob("*.md")}
    dex2 = _engine(vault)
    again = apply_curation_plan(link_ops, vault, dex2)
    assert not any(op["op"] == "link" for op in again)
    after = {p: p.read_bytes() for p in vault.rglob("*.md")}
    assert after == before
    assert alpha.count("[[Beta]]") == 1
    assert gamma.count("[[Alpha]]") == 1


def test_manual_link_op_cannot_forge_auto_provenance(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    mem = VaultMemory({"vault_path": str(vault)})
    mem.write_note("Source", "source body", zone="inbox")
    mem.write_note("Target", "target body", zone="inbox")
    plan = {"plan_version": 1, "ops": [
        {"op": "link", "a": "source", "b": "target", "auto": True},
    ], "summary": "manual"}
    out = evaluate_plan(vault, plan, apply=True, provider="test")
    (link_op,) = [op for op in out.accepted if op["op"] == "link"]
    assert "auto" not in link_op
    dex = _engine(vault)
    text = (vault / dex.note_meta("source")["rel"]).read_text(encoding="utf-8")
    assert "[[Target]]" in text
    assert AUTO_LINK_MARKER not in text
    assert dex.note_meta("source")["auto_links"] == []


def test_legacy_dense_links_without_marker_count_as_manual(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "seed", "quokka habitat", links=("legacy", "manual"))
    _raw_note(vault, "legacy", "wombat burrow")
    _raw_note(vault, "manual", "tapir den")
    eng = _engine(vault)
    assert eng.entries()["seed"]["auto_links"] == []
    hits = eng.search("quokka", graph=True)
    by_slug = {h["slug"]: h for h in hits}
    assert by_slug["legacy"]["retrieval"]["graph_score"] == pytest.approx(1.0)
    assert by_slug["manual"]["retrieval"]["graph_score"] == pytest.approx(1.0)


def test_auto_link_marker_survives_a_note_rewrite_and_index_reload(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    _raw_note(vault, "source", "original body", auto_links=("target",))
    _raw_note(vault, "target", "target body")
    mem = VaultMemory({"vault_path": str(vault)})
    mem.search("original")  # populate/refresh the index
    mem.write_note("source", "appended body", append=True, zone="inbox")
    text = (vault / "source.md").read_text(encoding="utf-8")
    assert f"- [[target]] {AUTO_LINK_MARKER}" in text
    assert "appended body" in text
    reloaded = _engine(vault)
    assert reloaded.entries()["source"]["auto_links"] == ["target"]


def test_auto_marker_is_provenance_only_not_scoring_text():
    raw = (
        "---\ntitle: Marker note\ntype: topic\n---\n\n"
        "quokka body [[Target]] <!-- keep-this-comment -->\n"
        f"- [[Target]] {AUTO_LINK_MARKER}\n"
        "variant <!--   birkin:auto-link   --> tail\n"
    ).encode("utf-8")
    text = scoring_text(raw)
    assert "birkin:auto-link" not in text
    assert "keep-this-comment" in text          # arbitrary comments stay
    assert "[[Target]]" in text                 # wikilinks stay
    assert "tail" in text
    provenance = provenance_text(raw)
    assert AUTO_LINK_MARKER in provenance
    assert "keep-this-comment" in provenance
    assert "birkin:auto-link" in provenance
    assert "<!--   birkin:auto-link   -->" in provenance


def test_auto_marker_does_not_change_terms_doclen_or_lexical_scores(tmp_path):
    auto_raw = (
        "---\ntitle: Shared\ntype: topic\n---\n\nquokka habitat\n\n"
        f"## Related\n- [[Target]] {AUTO_LINK_MARKER}\n"
    ).encode("utf-8")
    manual_raw = (
        "---\ntitle: Shared\ntype: topic\n---\n\nquokka habitat\n\n"
        "## Related\n- [[Target]]\n"
    ).encode("utf-8")
    auto_entry = mnemosyne._entry_from_bytes(
        auto_raw, "source.md", 0.0, len(auto_raw))
    manual_entry = mnemosyne._entry_from_bytes(
        manual_raw, "source.md", 0.0, len(manual_raw))
    assert auto_entry["terms"] == manual_entry["terms"]
    assert auto_entry["doclen"] == manual_entry["doclen"]
    assert auto_entry["summary"] == manual_entry["summary"]
    assert auto_entry["links"] == manual_entry["links"] == ["Target"]
    assert auto_entry["auto_links"] == ["Target"]
    assert manual_entry["auto_links"] == []

    roots = []
    for name, linked in (("auto", True), ("manual", False)):
        root = tmp_path / name
        root.mkdir()
        _raw_note(
            root, "source", "quokka habitat",
            links=() if linked else ("target",),
            auto_links=("target",) if linked else ())
        _raw_note(root, "target", "wombat burrow")
        roots.append((root, _engine(root)))
    auto_root, auto_eng = roots[0]
    manual_root, manual_eng = roots[1]
    for query in ("quokka", "target"):
        auto_hits = auto_eng.search(query)
        manual_hits = manual_eng.search(query)
        assert [h["slug"] for h in auto_hits] == [
            h["slug"] for h in manual_hits]
        assert [h["score"] for h in auto_hits] == pytest.approx(
            [h["score"] for h in manual_hits])
    # Full note reads and raw files keep the provenance marker; a displayed
    # snippet never exposes the marker words as if they were note content.
    raw_auto = (auto_root / "source.md").read_text(encoding="utf-8")
    assert f"- [[target]] {AUTO_LINK_MARKER}" in raw_auto
    mem = VaultMemory({"vault_path": str(auto_root)})
    assert AUTO_LINK_MARKER in (mem.get_note("source") or "")
    source_hit = next(h for h in mem.search("target")
                      if h["title"] == "source")
    assert AUTO_LINK_MARKER not in source_hit["snippet"]
    assert "birkin:auto-link" not in source_hit["snippet"]
    assert "[[target]]" in source_hit["snippet"] or "target" in source_hit[
        "snippet"].lower()
    assert (manual_root / "source.md").read_text(
        encoding="utf-8").count(AUTO_LINK_MARKER) == 0


def test_dense_auto_marker_is_not_searchable_but_graph_and_file_keep_it(
        tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    mem = VaultMemory({"vault_path": str(vault)})
    mem.write_note("Alpha", "quokka habitat", zone="inbox")
    mem.write_note("Beta", "wombat burrow", zone="inbox")
    mem.write_note("Gamma", "tapir den", zone="topic-zone")
    plan = {"plan_version": 1, "ops": [
        {"op": "rezone", "slug": "alpha", "zone": "topic-zone"},
        {"op": "rezone", "slug": "beta", "zone": "topic-zone"},
    ], "summary": "filed"}
    out = evaluate_plan(vault, plan, apply=True, provider="test")
    assert any(op.get("auto") is True for op in out.accepted
               if op["op"] == "link")
    eng = _engine(vault)
    alpha_path = vault / eng.note_meta("alpha")["rel"]
    raw_alpha = alpha_path.read_text(encoding="utf-8")
    assert AUTO_LINK_MARKER in raw_alpha
    assert "[[Gamma]]" in raw_alpha

    # The marker words never become searchable terms, with graph off or on.
    for query in ("birkin", "auto link", "auto-link", "birkin:auto-link"):
        assert eng.search(query) == []
        assert eng.search(query, graph=True) == []
    # Ordinary terms and the auto link's structural edge still work.
    plain = eng.search("quokka")
    assert [h["slug"] for h in plain] == ["alpha"]
    assert all("retrieval" not in h for h in plain)
    wide = eng.search("quokka", graph=True)
    assert [h["slug"] for h in wide] == ["alpha", "beta", "gamma"]
    assert wide[1]["retrieval"]["graph_hops"] == 1


# ---------------- host surfaces (MCP / Hermes / CLI) ------------------------

def test_mcp_memory_search_graph_is_strict_opt_in_and_explains_hits(tmp_path):
    mcp = pytest.importorskip("mcp")
    from birkin_mnemosyne._mcp_app import create_server

    vault = _linked_vault(tmp_path)

    async def run(query, **arguments):
        async with mcp.Client(create_server(vault)) as client:
            return await client.call_tool(
                "memory_search", {"query": query, **arguments})

    plain = asyncio.run(run("quokka"))
    assert not plain.is_error, plain.content
    plain_results = plain.structured_content["results"]
    assert [hit["slug"] for hit in plain_results] == ["seed"]
    assert "retrieval" not in plain_results[0]

    wide = asyncio.run(run("quokka", graph=True))
    assert not wide.is_error, wide.content
    wide_results = wide.structured_content["results"]
    assert [hit["slug"] for hit in wide_results] == ["seed", "neighbor"]
    assert wide_results[1]["retrieval"]["graph_rank"] == 1
    assert wide_results[1]["retrieval"]["graph_from"] == "seed"

    for bad in ("true", "false", 1, None):
        refused = asyncio.run(run("quokka", graph=bad))
        assert refused.is_error, (bad, refused.structured_content)


def _hermes_provider_module():
    source = (Path(__file__).resolve().parents[1] / "integrations"
              / "hermes" / "provider.py")
    spec = importlib.util.spec_from_file_location("p3a_hermes_provider", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_hermes_search_graph_schema_provider_and_strict_validation(tmp_path):
    module = _hermes_provider_module()
    provider = module.VaultProvider()
    provider.initialize("session", hermes_home=str(tmp_path / "home"))
    try:
        schemas = {schema["name"]: schema["parameters"]
                   for schema in provider.get_tool_schemas()}
        search_schema = schemas["birkin_memory_search"]
        assert search_schema["properties"]["graph"]["type"] == "boolean"
        assert search_schema["properties"]["graph"]["default"] is False
        assert search_schema["additionalProperties"] is False

        vault = tmp_path / "home" / "birkin-mnemosyne" / "vault"
        _raw_note(vault, "seed", "quokka habitat", links=("neighbor",))
        _raw_note(vault, "neighbor", "wombat burrow")

        def call(**arguments):
            return json.loads(provider.handle_tool_call(
                "birkin_memory_search", arguments))

        plain = call(query="quokka")
        assert plain["success"]
        assert [hit["slug"] for hit in plain["results"]] == ["seed"]
        assert "retrieval" not in plain["results"][0]

        wide = call(query="quokka", graph=True)
        assert wide["success"]
        assert [hit["slug"] for hit in wide["results"]] == ["seed", "neighbor"]
        assert wide["results"][1]["retrieval"]["graph_rank"] == 1
        assert wide["results"][1]["retrieval"]["graph_hops"] == 1

        for bad in ("true", "false", 1, None, [], {}):
            refused = call(query="quokka", graph=bad)
            assert not refused["success"]
            assert "graph" in refused["error"]
    finally:
        provider.shutdown()


def test_cli_search_graph_flag_is_opt_in_and_prints_retrieval(tmp_path):
    from test_cli_vault_resolution import run_cli

    vault = _linked_vault(tmp_path)
    plain = run_cli("search", "quokka", "--vault", str(vault), cwd=tmp_path)
    assert plain.returncode == 0, plain.stderr
    plain_results = json.loads(plain.stdout)["results"]
    assert [hit["slug"] for hit in plain_results] == ["seed"]
    assert "retrieval" not in plain_results[0]

    wide = run_cli("search", "quokka", "--graph", "--vault", str(vault),
                   cwd=tmp_path)
    assert wide.returncode == 0, wide.stderr
    wide_results = json.loads(wide.stdout)["results"]
    assert [hit["slug"] for hit in wide_results] == ["seed", "neighbor"]
    assert wide_results[1]["retrieval"]["graph_rank"] == 1
    assert wide_results[1]["retrieval"]["graph_from"] == "seed"


def _superseded_linked_vault(vault: Path) -> Path:
    vault.mkdir(parents=True, exist_ok=True)
    _raw_note(vault, "seed", "quokka habitat", links=("neighbor", "old"))
    _raw_note(vault, "neighbor", "wombat burrow")
    _raw_note(vault, "old", "wombat burrow",
              extra_lines=("superseded_by: knowledge/seed.md",))
    return vault


def test_mcp_hermes_cli_combine_graph_and_include_superseded(tmp_path):
    mcp = pytest.importorskip("mcp")
    from test_cli_vault_resolution import run_cli
    from birkin_mnemosyne._mcp_app import create_server

    mcp_vault = _superseded_linked_vault(tmp_path / "mcp_vault")

    async def run_mcp(**arguments):
        async with mcp.Client(create_server(mcp_vault)) as client:
            return await client.call_tool(
                "memory_search", {"query": "quokka", **arguments})

    default_graph = asyncio.run(run_mcp(graph=True))
    assert not default_graph.is_error, default_graph.content
    assert [hit["slug"] for hit in
            default_graph.structured_content["results"]] == [
                "seed", "neighbor"]
    both = asyncio.run(run_mcp(graph=True, include_superseded=True))
    assert not both.is_error, both.content
    by_slug = {hit["slug"]: hit for hit in
               both.structured_content["results"]}
    assert set(by_slug) == {"seed", "neighbor", "old"}
    assert by_slug["old"]["status"] == "superseded"
    assert by_slug["old"]["superseded_by"] == "knowledge/seed.md"
    assert by_slug["old"]["retrieval"]["graph_rank"] is not None
    assert by_slug["old"]["retrieval"]["graph_from"] == "seed"
    assert "status" not in by_slug["neighbor"]
    assert by_slug["neighbor"]["retrieval"]["graph_rank"] is not None

    module = _hermes_provider_module()
    provider = module.VaultProvider()
    provider.initialize("session", hermes_home=str(tmp_path / "home"))
    try:
        hermes_vault = tmp_path / "home" / "birkin-mnemosyne" / "vault"
        _superseded_linked_vault(hermes_vault)

        def call(**arguments):
            return json.loads(provider.handle_tool_call(
                "birkin_memory_search", {"query": "quokka", **arguments}))

        default = call(graph=True)
        assert default["success"]
        assert [hit["slug"] for hit in default["results"]] == [
            "seed", "neighbor"]
        hermes_both = call(graph=True, include_superseded=True)
        assert hermes_both["success"]
        hermes_by_slug = {hit["slug"]: hit
                          for hit in hermes_both["results"]}
        assert set(hermes_by_slug) == {"seed", "neighbor", "old"}
        assert hermes_by_slug["old"]["status"] == "superseded"
        assert hermes_by_slug["old"]["superseded_by"] == (
            "knowledge/seed.md")
        assert hermes_by_slug["old"]["retrieval"]["graph_rank"] is not None
        invalid = call(graph=True, include_superseded="yes")
        assert not invalid["success"]
        assert "include_superseded" in invalid["error"]
    finally:
        provider.shutdown()

    cli_vault = _superseded_linked_vault(tmp_path / "cli_vault")
    cli_default = run_cli("search", "quokka", "--graph", "--vault",
                          str(cli_vault), cwd=tmp_path)
    assert cli_default.returncode == 0, cli_default.stderr
    assert [hit["slug"] for hit in
            json.loads(cli_default.stdout)["results"]] == ["seed", "neighbor"]
    cli_both = run_cli("search", "quokka", "--graph",
                       "--include-superseded", "--vault", str(cli_vault),
                       cwd=tmp_path)
    assert cli_both.returncode == 0, cli_both.stderr
    cli_by_slug = {hit["slug"]: hit
                   for hit in json.loads(cli_both.stdout)["results"]}
    assert set(cli_by_slug) == {"seed", "neighbor", "old"}
    assert cli_by_slug["old"]["status"] == "superseded"
    assert cli_by_slug["old"]["superseded_by"] == "knowledge/seed.md"
    assert cli_by_slug["old"]["retrieval"]["graph_rank"] is not None


def test_retrieval_benchmark_exposes_graph_engine_without_changing_default():
    import sys

    bench_dir = (Path(__file__).resolve().parents[1]
                 / "benchmarks" / "retrieval")
    sys.path.insert(0, str(bench_dir))
    try:
        import bench_retrieval as br
        import bench_graph as bg
        import engines
    finally:
        sys.path.remove(str(bench_dir))
    assert "bm25-graph" in engines.ENGINES
    assert bg.GraphEngine is engines.GraphEngine
    assert issubclass(engines.GraphEngine, engines.BM25Engine)
    # The wrapper reuses the frozen benchmark driver and only adds the
    # opt-in on/off comparison.
    assert bg.br is br
