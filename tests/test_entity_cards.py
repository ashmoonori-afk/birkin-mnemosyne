"""Deterministic, read-only entity cards: library, MCP, CLI and Hermes."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from birkin_mnemosyne import (
    DEFAULT_MAX_CARDS,
    MAX_CARDS,
    MAX_FACTS_PER_CARD,
    discover_entities,
    entity_cards,
    matching_entities,
    render_cards,
    render_entity_cards,
)

OBSERVATION = (
    'basis: observation\n'
    'evidence:\n'
    '  - source: "alpha"\n'
    '    quote: "first report"\n'
    '  - source: "beta"\n'
    '    selector: "## Pattern"\n'
    'proof_count: 2\n'
    'generated_by: "hand-written"\n'
    'generated_at: "2026-12-24"\n'
)
MALFORMED_OBSERVATION = (
    'basis: observation\n'
    'evidence: "not a list"\n'
    'proof_count: 999\n'
    'generated_by: ""\n'
)


def _write(vault: Path, rel: str, *, title: str, labels: list[str] | None = None,
           body: str = "", updated: str | None = None, note_type: str | None = None,
           extra: str = "") -> Path:
    """Write one raw fixture note (no library writes are exercised by tests)."""
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---", f'title: "{title}"']
    if note_type is not None:
        lines.append(f"type: {note_type}")
    if updated is not None:
        lines.append(f'updated: "{updated}"')
    if labels is not None:
        quoted = ", ".join(json.dumps(label, ensure_ascii=False) for label in labels)
        lines.append(f"labels: [{quoted}]")
    if extra:
        lines.extend(extra.rstrip("\n").splitlines())
    text = "\n".join(lines) + "\n---\n\n" + body + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def _snapshot(vault: Path) -> dict[str, bytes]:
    if not vault.exists():
        return {}
    return {path.relative_to(vault).as_posix(): path.read_bytes()
            for path in sorted(vault.rglob("*")) if path.is_file()}


def _keys(card: dict) -> list[str]:
    return [fact["key"] for fact in card["facts"]]


def test_label_backed_person_project_and_entity_cards(entity_vault):
    vault = entity_vault
    _write(vault, "facts/alice.md", title="Alice fact",
           labels=["Person:Alice", "Project:Apollo", "entity:Solar"],
           updated="2026-12-20", body="Alice ships Apollo.")
    _write(vault, "facts/bob.md", title="Bob fact",
           labels=["person:Bob"], updated="2026-12-21", body="Bob only.")
    cards = entity_cards(
        vault, entities=["person:Alice", "project:Apollo", "entity:Solar"])
    assert [card["id"] for card in cards] == [
        "entity:Solar", "person:Alice", "project:Apollo"]
    alice = next(card for card in cards if card["id"] == "person:Alice")
    assert alice["namespace"] == "person" and alice["name"] == "Alice"
    assert alice["anchor"] is None and alice["max_facts"] == 40
    assert alice["total_facts"] == 1 and not alice["truncated"]
    fact = alice["facts"][0]
    assert fact["source"] == "[[Alice fact]]"
    assert fact["key"] == "facts/alice" and fact["title"] == "Alice fact"
    assert fact["via"] == ["label"] and fact["declared"] is True
    assert fact["basis"] == "stated" and fact["proof_count"] == 0
    assert fact["provenance_valid"] is True
    assert fact["updated"] == "2026-12-20"
    assert fact["excerpt"] == "Alice ships Apollo."
    apollo = next(card for card in cards if card["id"] == "project:Apollo")
    assert [fact["key"] for fact in apollo["facts"]] == ["facts/alice"]
    assert "person:Bob" not in [card["id"] for card in cards]
    # Selection is explicit-only unless a task names entities.
    assert entity_cards(vault) == []
    assert entity_cards(vault, task="") == []
    assert entity_cards(vault, entities=[]) == []


@pytest.fixture
def entity_vault(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    return vault


def test_entity_card_matching_requires_named_entities(entity_vault):
    _write(entity_vault, "facts/alice.md", title="Alice fact",
           labels=["person:Alice"], updated="2026-12-20", body="Alice fact.")
    assert discover_entities(entity_vault) == [{
        "id": "person:Alice", "namespace": "person", "name": "Alice",
        "aliases": [], "anchor": None}]
    assert matching_entities(entity_vault, "Who is Alice?") == ["person:Alice"]
    assert render_entity_cards(entity_vault, task="Who is ALICE?") == (
        render_cards(entity_cards(entity_vault, task="Who is ALICE?")))
    assert render_entity_cards(entity_vault, task="malice") == ""
    assert render_entity_cards(entity_vault, task="alicia") == ""
    assert matching_entities(entity_vault, "") == []


def test_note_backed_entities_and_incoming_outgoing_wikilink_neighbors(entity_vault):
    _write(entity_vault, "people/alice.md", title="Alice", note_type="person",
           labels=[], updated="2026-12-24", body="Alice leads projects. [[Apollo]]")
    _write(entity_vault, "projects/apollo.md", title="Apollo", note_type="project",
           labels=[], updated="2026-12-23", body="Apollo is the lunar project.")
    _write(entity_vault, "notes/mention.md", title="Mention", labels=[],
           updated="2026-12-22", body="Mentions [[Alice]].")
    _write(entity_vault, "notes/typed.md", title="Typed", labels=[],
           updated="2026-12-21", body="Typed [[person:alice]].")
    _write(entity_vault, "notes/slug.md", title="Slug", labels=[],
           updated="2026-12-20", body="Slug [[alice]].")
    _write(entity_vault, "notes/path.md", title="Path", labels=[],
           updated="2026-12-19", body="Path [[people/alice.md]].")
    _write(entity_vault, "notes/unrelated.md", title="Unrelated", labels=[],
           updated="2026-12-25", body="Mentions nobody.")
    cards = entity_cards(
        entity_vault, entities=["person:Alice", "project:Apollo"])
    alice, apollo = cards
    assert alice["anchor"] == "people/alice"
    assert alice["total_facts"] == 6
    assert _keys(alice) == [
        "people/alice", "projects/apollo", "notes/mention", "notes/typed",
        "notes/slug", "notes/path"]
    assert alice["facts"][0]["via"] == ["self"]
    assert alice["facts"][0]["excerpt"] == "Alice leads projects. [[Apollo]]"
    assert all(fact["via"] == ["link"] for fact in alice["facts"][1:])
    assert apollo["anchor"] == "projects/apollo"
    assert _keys(apollo) == ["people/alice", "projects/apollo"]
    assert apollo["facts"][0]["excerpt"] == "Alice leads projects. [[Apollo]]"
    assert apollo["facts"][1]["via"] == ["self"]
    assert apollo["facts"][1]["excerpt"] == "Apollo is the lunar project."
    assert discover_entities(entity_vault)[0]["anchor"] == "people/alice"


def test_direct_and_linked_evidence_for_same_note_are_deduplicated(entity_vault):
    _write(entity_vault, "people/alice.md", title="Alice", note_type="person",
           labels=["person:Alice"], updated="2026-12-24", body="Alice profile.")
    _write(entity_vault, "facts/fan.md", title="Fan", labels=["person:Alice"],
           updated="2026-12-23", body="Fan note links [[Alice]].")
    card, = entity_cards(entity_vault, entities=["person:Alice"])
    assert _keys(card) == ["people/alice", "facts/fan"]
    assert card["total_facts"] == 2
    facts = {fact["key"]: fact for fact in card["facts"]}
    assert facts["people/alice"]["via"] == ["label", "self"]
    assert facts["facts/fan"]["via"] == ["label", "link"]


def test_entity_note_self_fact_declared_inferred_and_own_text(entity_vault):
    past = (date.today() - timedelta(days=1)).isoformat()
    _write(entity_vault, "people/Alice.md", title="Alice", note_type="person",
           labels=["person:Alice"], updated="2026-12-24",
           body="Alice biography self text.")
    _write(entity_vault, "people/Bob.md", title="Bob", note_type="person",
           labels=[], updated="2026-12-23", body="Bob biography self text.")
    _write(entity_vault, "people/Carol.md", title="Carol", note_type="person",
           labels=[], updated="2026-12-22",
           body="Carol observed self pattern.", extra=OBSERVATION)
    # An active entity note is a fact about itself, but label+self is one fact.
    alice, = entity_cards(entity_vault, entities=["person:Alice"])
    assert _keys(alice) == ["people/Alice"]
    assert alice["total_facts"] == 1
    assert alice["facts"][0]["via"] == ["label", "self"]
    assert alice["facts"][0]["excerpt"] == "Alice biography self text."
    bob, = entity_cards(entity_vault, entities=["person:Bob"])
    assert _keys(bob) == ["people/Bob"]
    assert bob["total_facts"] == 1
    assert bob["facts"][0]["via"] == ["self"]
    assert bob["facts"][0]["excerpt"] == "Bob biography self text."
    assert bob["facts"][0]["declared"] is True
    rendered = render_entity_cards(entity_vault, entities=["person:Bob"])
    assert "[[Bob]] [basis: stated; proofs: 0]" in rendered
    assert "Bob biography self text." in rendered
    # The self fact follows the same declared/inferred provenance split.
    carol, = entity_cards(entity_vault, entities=["person:Carol"])
    assert _keys(carol) == ["people/Carol"]
    assert carol["facts"][0]["via"] == ["self"]
    assert carol["facts"][0]["declared"] is False
    assert carol["facts"][0]["basis"] == "observation"
    assert carol["facts"][0]["proof_count"] == 2
    assert carol["inferred_count"] == 1 and carol["declared_count"] == 0
    carol_text = render_entity_cards(entity_vault, entities=["person:Carol"])
    assert "Inferred (not stated as facts):" in carol_text
    assert "[[Carol]] [basis: observation; proofs: 2]" in carol_text
    # Archived/expired entity notes never contribute their own text.
    _write(entity_vault, "_archive/old-bob.md", title="Old Bob",
           note_type="person", labels=[], body="ARCHIVED_SELF_SENTINEL")
    _write(entity_vault, "expired-bob.md", title="Expired Bob",
           note_type="person", labels=[], body="EXPIRED_SELF_SENTINEL",
           extra=f"expires_at: {past}")
    assert entity_cards(
        entity_vault, entities=["person:Old Bob", "person:Expired Bob"]) == []
    discovered_ids = {entity["id"] for entity in discover_entities(entity_vault)}
    assert "person:Old Bob" not in discovered_ids
    assert "person:Expired Bob" not in discovered_ids
    assert "ARCHIVED_SELF_SENTINEL" not in render_entity_cards(
        entity_vault, entities=["person:Bob"])
    assert "EXPIRED_SELF_SENTINEL" not in render_entity_cards(
        entity_vault, entities=["person:Bob"])


def test_entity_note_self_fact_respects_cap_and_order(entity_vault):
    base = date(2026, 1, 1)
    _write(entity_vault, "projects/apollo.md", title="Apollo",
           note_type="project", labels=[], updated="2027-06-01",
           body="Apollo self biography sentence.")
    for index in range(45):
        _write(entity_vault, f"facts/f{index:02d}.md", title=f"Fact {index}",
               labels=["project:Apollo"],
               updated=(base + timedelta(days=index)).isoformat(),
               body=f"fact {index}")
    card, = entity_cards(entity_vault, entities=["project:Apollo"])
    assert len(card["facts"]) == 40 == MAX_FACTS_PER_CARD
    assert card["total_facts"] == 46 and card["truncated"] is True
    assert card["declared_count"] == 40
    assert _keys(card)[0] == "projects/apollo"
    self_fact = card["facts"][0]
    assert self_fact["via"] == ["self"]
    assert self_fact["declared"] is True
    assert self_fact["excerpt"] == "Apollo self biography sentence."
    assert "Apollo self biography sentence." in render_entity_cards(
        entity_vault, entities=["project:Apollo"])
    limited, = entity_cards(
        entity_vault, entities=["project:Apollo"], max_facts=1)
    assert _keys(limited) == ["projects/apollo"]
    assert limited["total_facts"] == 46 and limited["truncated"] is True


def test_order_declared_first_then_updated_descending_then_key(entity_vault):
    labels = ["person:Alice"]
    _write(entity_vault, "facts/a.md", title="Old", labels=labels,
           updated="2026-12-20", body="old")
    _write(entity_vault, "facts/b.md", title="New B", labels=labels,
           updated="2026-12-24", body="new b")
    _write(entity_vault, "facts/a-new.md", title="New A", labels=labels,
           updated="2026-12-24", body="new a")
    _write(entity_vault, "facts/malformed.md", title="Malformed", labels=labels,
           updated="not-a-date", body="bad date")
    _write(entity_vault, "facts/none.md", title="Missing", labels=labels,
           updated=None, body="missing date")
    _write(entity_vault, "facts/inferred-newer.md", title="Inferred",
           labels=labels, updated="2026-12-25", body="inferred", extra=OBSERVATION)
    card, = entity_cards(entity_vault, entities=["person:Alice"])
    assert _keys(card) == [
        "facts/a-new", "facts/b", "facts/a", "facts/malformed",
        "facts/none", "facts/inferred-newer"]
    assert [fact["declared"] for fact in card["facts"]] == [
        True, True, True, True, True, False]
    again, = entity_cards(entity_vault, entities=["person:Alice"])
    assert card == again


def test_max_40_facts_is_enforced_and_declared_priority_wins(entity_vault):
    base = date(2026, 1, 1)
    for index in range(50):
        _write(entity_vault, f"facts/f{index:02d}.md", title=f"Fact {index}",
               labels=["project:Apollo"],
               updated=(base + timedelta(days=index)).isoformat(),
               body=f"fact {index}")
    _write(entity_vault, "facts/zz-inferred.md", title="Newest observation",
           labels=["project:Apollo"], updated="2027-01-01",
           body="newest but inferred", extra=OBSERVATION)
    card, = entity_cards(entity_vault, entities=["project:Apollo"])
    assert len(card["facts"]) == 40 == MAX_FACTS_PER_CARD
    assert card["total_facts"] == 51 and card["truncated"] is True
    assert card["declared_count"] == 40 and card["inferred_count"] == 0
    assert _keys(card) == [f"facts/f{index:02d}" for index in range(49, 9, -1)]
    limited, = entity_cards(
        entity_vault, entities=["project:Apollo"], max_facts=5)
    assert len(limited["facts"]) == 5 and limited["max_facts"] == 5
    assert limited["total_facts"] == 51 and limited["truncated"] is True
    with pytest.raises(ValueError, match="max_facts.*1 to 40"):
        entity_cards(entity_vault, entities=["project:Apollo"], max_facts=0)
    with pytest.raises(ValueError, match="max_facts.*1 to 40"):
        entity_cards(entity_vault, entities=["project:Apollo"], max_facts=41)
    with pytest.raises(ValueError, match="max_cards.*1 to 50"):
        entity_cards(entity_vault, entities=["project:Apollo"], max_cards=0)
    with pytest.raises(ValueError, match="max_cards.*1 to 50"):
        entity_cards(entity_vault, entities=["project:Apollo"], max_cards=-1)
    with pytest.raises(ValueError, match="max_cards.*1 to 50"):
        entity_cards(entity_vault, entities=["project:Apollo"],
                     max_cards=MAX_CARDS + 1)
    empty_text = render_cards([{
        "id": "person:Empty", "facts": [], "total_facts": 0}])
    assert empty_text.endswith("No active facts (total 0).")
    assert "limit 0" not in empty_text


def test_task_matching_case_insensitive_multiword_aliases_and_boundaries(entity_vault):
    _write(entity_vault, "people/alice.md", title="Alice Smith", note_type="person",
           labels=[], updated="2026-12-24", body="Profile.",
           extra='aliases: ["Al", "Ally", "A"]')
    _write(entity_vault, "facts/apollo.md", title="Apollo spec",
           labels=["project:Apollo"], updated="2026-12-20", body="Spec.")
    assert discover_entities(entity_vault)[0]["aliases"] == ["A", "Al", "Ally"]
    assert matching_entities(
        entity_vault, "Review ALICE   SMITH with apollo.") == [
        "person:Alice Smith", "project:Apollo"]
    assert matching_entities(entity_vault, "Ask Ally about alice\n smith") == [
        "person:Alice Smith"]
    assert matching_entities(entity_vault, "project:apollo status") == [
        "project:Apollo"]
    assert matching_entities(entity_vault, "person:alice smith status") == [
        "person:Alice Smith"]
    # Single-character names/aliases and substring hits must not inject cards.
    assert matching_entities(entity_vault, "A plan") == []
    assert matching_entities(entity_vault, "Al plan") == ["person:Alice Smith"]
    assert matching_entities(entity_vault, "malice smith apollonian") == []
    assert matching_entities(entity_vault, "Alice") == []
    assert matching_entities(entity_vault, "Apollo") == ["project:Apollo"]
    explicit = entity_cards(
        entity_vault, task="this task names nobody",
        entities=["alice smith"])
    assert [card["id"] for card in explicit] == ["person:Alice Smith"]
    assert entity_cards(entity_vault, task="Apollo", entities=[]) == []
    capped = entity_cards(
        entity_vault, task="Alice Smith and Apollo", max_cards=1)
    assert [card["id"] for card in capped] == ["person:Alice Smith"]


def test_plain_link_exact_vault_key_and_path_beat_slug_alias(entity_vault):
    _write(entity_vault, "team/alice.md", title="Alice", note_type="person",
           labels=[], updated="2026-12-24", body="Team Alice profile text.")
    _write(entity_vault, "teamalice.md", title="teamalice", note_type="person",
           labels=[], updated="2026-12-23", body="Unrelated teamalice profile.")
    _write(entity_vault, "notes/key-link.md", title="Key link", labels=[],
           updated="2026-12-26", body="Key form [[team/alice]].")
    _write(entity_vault, "notes/path-link.md", title="Path link", labels=[],
           updated="2026-12-25", body="Path form [[team/alice.md]].")
    cards = entity_cards(
        entity_vault, entities=["person:Alice", "person:teamalice"])
    alice, unrelated = cards
    assert alice["anchor"] == "team/alice"
    assert _keys(alice) == [
        "notes/key-link", "notes/path-link", "team/alice"]
    assert alice["facts"][0]["via"] == ["link"]
    assert alice["facts"][1]["via"] == ["link"]
    assert alice["facts"][2]["via"] == ["self"]
    # The exact [[team/alice]] target must never also reach teamalice.md.
    assert unrelated["anchor"] == "teamalice"
    assert _keys(unrelated) == ["teamalice"]
    assert unrelated["total_facts"] == 1
    assert unrelated["facts"][0]["via"] == ["self"]


def test_existing_non_entity_exact_target_blocks_slug_fallback(entity_vault):
    _write(entity_vault, "team/alice.md", title="Team alice note",
           labels=[], updated="2026-12-24", body="Not an entity note.")
    _write(entity_vault, "teamalice.md", title="teamalice", note_type="person",
           labels=[], updated="2026-12-23", body="Unrelated teamalice profile.")
    _write(entity_vault, "notes/link.md", title="Link", labels=[],
           updated="2026-12-25", body="Only [[team/alice]].")
    card, = entity_cards(entity_vault, entities=["person:teamalice"])
    assert _keys(card) == ["teamalice"]
    assert card["total_facts"] == 1


def test_plain_links_keep_title_slug_and_typed_forms_with_slug_fallback(
        entity_vault):
    _write(entity_vault, "people/Alice Smith.md", title="Alice Smith",
           note_type="person", labels=[], updated="2026-12-24",
           body="Alice Smith profile.")
    _write(entity_vault, "notes/slug-link.md", title="Slug link", labels=[],
           updated="2026-12-26", body="Slug alias [[alice-smith]].")
    _write(entity_vault, "notes/path-link.md", title="Path link", labels=[],
           updated="2026-12-25", body="Exact path [[people/Alice Smith.md]].")
    _write(entity_vault, "notes/title-link.md", title="Title link", labels=[],
           updated="2026-12-23", body="Title [[Alice Smith]].")
    _write(entity_vault, "notes/typed-link.md", title="Typed link", labels=[],
           updated="2026-12-22", body="Typed [[person:Alice Smith]].")
    _write(entity_vault, "notes/key-link.md", title="Key link", labels=[],
           updated="2026-12-21", body="Exact key [[people/Alice Smith]].")
    card, = entity_cards(entity_vault, entities=["person:Alice Smith"])
    assert _keys(card) == [
        "notes/slug-link", "notes/path-link", "people/Alice Smith",
        "notes/title-link", "notes/typed-link", "notes/key-link"]
    assert card["facts"][0]["via"] == ["link"]   # slug fallback when no exact
    assert card["facts"][2]["via"] == ["self"]


def test_ambiguous_plain_link_is_refused_conservatively(entity_vault):
    _write(entity_vault, "people/apollo.md", title="Apollo", note_type="person",
           labels=[], updated="2026-12-24", body="Person Apollo profile.")
    _write(entity_vault, "projects/apollo.md", title="Apollo",
           note_type="project", labels=[], updated="2026-12-23",
           body="Project Apollo profile.")
    _write(entity_vault, "notes/link.md", title="Link", labels=[],
           updated="2026-12-25", body="Ambiguous [[Apollo]].")
    person_apollo, project_apollo = entity_cards(
        entity_vault, entities=["person:Apollo", "project:Apollo"])
    assert _keys(person_apollo) == ["people/apollo"]
    assert _keys(project_apollo) == ["projects/apollo"]
    assert all(card["total_facts"] == 1
               for card in (person_apollo, project_apollo))
    assert "notes/link" not in _keys(person_apollo)
    assert "notes/link" not in _keys(project_apollo)


def test_korean_attached_particles_honorifics_aliases_and_negatives(entity_vault):
    _write(entity_vault, "people/minsu.md", title="민수", note_type="person",
           labels=[], updated="2026-12-24", body="민수 프로필.")
    _write(entity_vault, "people/min.md", title="민", note_type="person",
           labels=[], updated="2026-12-23", body="단일 글자 이름.")
    _write(entity_vault, "people/chulsoo.md", title="김철수",
           note_type="person", labels=[], updated="2026-12-22",
           body="김철수 프로필.", extra='aliases: ["철수"]')
    _write(entity_vault, "people/younghee.md", title="영희 박",
           note_type="person", labels=[], updated="2026-12-21",
           body="두 단어 이름 프로필.")
    positives = (
        "민수가 뭐라고 했지?",
        "민수의 연봉",
        "민수는 왔다",
        "민수를 불러",
        "민수에게 물어봐",
        "민수에게도 알려줘",
        "민수님이 오셨다",
        "민수씨가 말했어",
        "민수도 왔어",
        "민수만 남았어",
        "민수야 뭐 해?",   # vocative is explicitly allowlisted
        "민수에게서도 연락왔어",
    )
    for query in positives:
        assert matching_entities(entity_vault, query) == ["person:민수"], query
    # Aliases use the same particle-aware matching.
    assert matching_entities(entity_vault, "철수에게 물어봐") == ["person:김철수"]
    assert matching_entities(entity_vault, "철수는 왔다") == ["person:김철수"]
    # Multi-word names apply the suffix only after the complete name.
    assert matching_entities(entity_vault, "영희 박씨가 왔다") == ["person:영희 박"]
    assert matching_entities(entity_vault, "영희\n박씨가 왔다") == ["person:영희 박"]
    # Only allowlisted suffixes ending at a non-word boundary may attach.
    negatives = (
        "민수원", "민수가방", "민수도서관", "민수만원", "민수입니다",
        "민이가 왔다",   # single-character name is always skipped
    )
    for query in negatives:
        assert matching_entities(entity_vault, query) == [], query
    assert matching_entities(entity_vault, "민수원과 민수가방") == []
    assert matching_entities(entity_vault, "민수") == ["person:민수"]


def test_japanese_attached_particles_honorifics_and_negatives(entity_vault):
    _write(entity_vault, "people/arisu.md", title="アリス", note_type="person",
           labels=[], updated="2026-12-24", body="アリスのプロフィール.")
    _write(entity_vault, "people/tanaka.md", title="田中", note_type="person",
           labels=[], updated="2026-12-23", body="田中のプロフィール.")
    _write(entity_vault, "people/one.md", title="ア", note_type="person",
           labels=[], updated="2026-12-22", body="一文字の名前.")
    positives = (
        "アリスさん",
        "アリスさんに聞いて",
        "アリスさんは来た",
        "アリスの予定",
        "アリスは来た",
        "アリスが言った",
        "アリスって誰",
        "アリス様の件",
        "アリスちゃんね",
        "アリスさん、元気？",
    )
    for query in positives:
        assert matching_entities(entity_vault, query) == ["person:アリス"], query
    # Kanji-ending names receive the same allowlisted Japanese suffixes.
    assert matching_entities(entity_vault, "田中さん") == ["person:田中"]
    assert matching_entities(entity_vault, "田中氏の件") == ["person:田中"]
    assert matching_entities(entity_vault, "田中は来た") == ["person:田中"]
    # Honorific/terminal suffixes require a non-word boundary; longer words and
    # unsupported katakana suffixes do not attach.
    negatives = (
        "アリスさんぽ", "アリスサン", "アリスカ", "アリスメ",
        "アさん",  # single-character name skipped
    )
    for query in negatives:
        assert matching_entities(entity_vault, query) == [], query
    assert matching_entities(entity_vault, "アリスさんぽとアリスカ") == []


def test_declared_and_inferred_groups_with_tolerant_provenance(entity_vault):
    labels = ["person:Alice"]
    _write(entity_vault, "facts/stated.md", title="Stated note", labels=labels,
           updated="2026-12-20", body="Alice stated this.")
    _write(entity_vault, "facts/observed.md", title="Observed note", labels=labels,
           updated="2026-12-25", body="Alice was observed repeatedly.",
           extra=OBSERVATION)
    _write(entity_vault, "facts/malformed.md", title="Malformed note",
           labels=labels, updated="2026-12-26", body="Broken provenance.",
           extra=MALFORMED_OBSERVATION)
    _write(entity_vault, "facts/unknown.md", title="Unknown basis",
           labels=labels, updated="2026-12-27", body="Unknown provenance.",
           extra='basis: banana')
    card, = entity_cards(entity_vault, entities=["person:Alice"])
    assert _keys(card) == [
        "facts/stated", "facts/unknown", "facts/malformed", "facts/observed"]
    assert card["declared_count"] == 1 and card["inferred_count"] == 3
    facts = {fact["key"]: fact for fact in card["facts"]}
    assert facts["facts/stated"]["declared"] is True
    observed = facts["facts/observed"]
    assert observed["declared"] is False and observed["basis"] == "observation"
    assert observed["proof_count"] == 2 and observed["provenance_valid"] is True
    malformed = facts["facts/malformed"]
    assert malformed["declared"] is False
    assert malformed["basis"] == "observation"
    assert malformed["proof_count"] == 0 and malformed["provenance_valid"] is False
    unknown = facts["facts/unknown"]
    assert unknown["declared"] is False and unknown["basis"] == "banana"
    assert unknown["provenance_valid"] is False
    rendered = render_entity_cards(entity_vault, entities=["person:Alice"])
    assert rendered.startswith("Entity card: person:Alice\n")
    declared_part, inferred_part = rendered.split(
        "Inferred (not stated as facts):", 1)
    assert "[[Stated note]] [basis: stated; proofs: 0]" in declared_part
    assert "Observed note" not in declared_part
    assert "Broken provenance." not in declared_part
    assert "[[Observed note]] [basis: observation; proofs: 2]" in inferred_part
    assert "[[Malformed note]] [basis: observation; proofs: 0; " \
           "provenance_valid: false]" in inferred_part
    assert "proofs: 999" not in rendered


def test_archive_expired_system_and_superseded_notes_are_excluded(entity_vault):
    future = (date.today() + timedelta(days=1)).isoformat()
    past = (date.today() - timedelta(days=1)).isoformat()
    labels = ["person:Alice"]
    _write(entity_vault, "active.md", title="Active", labels=labels,
           updated="2026-12-20", body="Active fact.")
    _write(entity_vault, "future.md", title="Future", labels=labels,
           updated="2026-12-19", body="Future expiry.", extra=f"expires_at: {future}")
    _write(entity_vault, "_archive/old.md", title="Archived root", labels=labels,
           body="Archived.")
    _write(entity_vault, "areas/_archive/old.md", title="Archived nested",
           labels=labels, body="Nested archive.")
    _write(entity_vault, "expired.md", title="Expired", labels=labels,
           body="Expired.", extra=f"expires_at: {past}")
    _write(entity_vault, "system/user.md", title="System profile", labels=labels,
           body="Runtime profile.", note_type="person")
    _write(entity_vault, "System/other.md", title="System other", labels=labels,
           body="Runtime profile.")
    _write(entity_vault, "superseded.md", title="Superseded", labels=labels,
           body="Old claim.", extra='superseded_by: "active"')
    _write(entity_vault, "_archive/ghost.md", title="Ghost", note_type="person",
           labels=[], body="Archived entity note.")
    # Anchor notes outside active scope do not create entities.
    _write(entity_vault, "expired-person.md", title="Expired Person",
           note_type="person", labels=[], extra=f"expires_at: {past}")
    card, = entity_cards(entity_vault, entities=["person:Alice"])
    assert _keys(card) == ["active", "future"]
    ids = [entity["id"] for entity in discover_entities(entity_vault)]
    assert ids == ["person:Alice"]
    assert matching_entities(entity_vault, "Ghost Expired Person System") == []
    assert entity_cards(
        entity_vault, entities=["person:Ghost", "person:Expired Person"]) == []


def test_raw_vault_bytes_unchanged_by_library_and_cli(entity_vault, capsys):
    from birkin_mnemosyne.memory_index_cli import main

    _write(entity_vault, "facts/alice.md", title="Alice fact",
           labels=["person:Alice"], updated="2026-12-20",
           body="Alice writes no files during recall.")
    _write(entity_vault, "facts/apollo.md", title="Apollo fact",
           labels=["project:Apollo"], updated="2026-12-19", body="Apollo too.")
    before = _snapshot(entity_vault)
    assert discover_entities(entity_vault)
    assert matching_entities(entity_vault, "Alice")
    assert entity_cards(entity_vault, task="Alice")
    assert render_entity_cards(entity_vault, task="Alice and Apollo")
    assert _snapshot(entity_vault) == before
    assert main(["--vault", str(entity_vault), "entity-cards",
                 "--task", "Alice", "--json"]) == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert set(payload) == {"cards", "rendered"}
    assert payload["cards"][0]["id"] == "person:Alice"
    assert "Entity card: person:Alice" in payload["rendered"]
    assert _snapshot(entity_vault) == before
    assert not (entity_vault / ".mnemosyne-index.json.z").exists()
    assert not (entity_vault / ".mnemosyne-dynamics.json").exists()
    assert not (entity_vault / ".mnemosyne-mcp.lock").exists()


def test_cli_aliases_rendered_output_selection_and_limits(entity_vault, capsys, tmp_path):
    from birkin_mnemosyne.memory_index_cli import main

    _write(entity_vault, "facts/alice.md", title="Alice fact",
           labels=["person:Alice"], updated="2026-12-20", body="Alice fact.")
    assert main(["--vault", str(entity_vault), "entities",
                 "--entity", "person:Alice"]) == 0
    rendered = capsys.readouterr().out
    assert rendered.startswith("Entity card: person:Alice\n")
    assert "Declared:" in rendered
    assert main(["--vault", str(entity_vault), "entity-card",
                 "--task", "nobody"]) == 0
    assert capsys.readouterr().out.strip() == ""
    assert main(["--vault", str(entity_vault), "entity-cards",
                 "--task", "Alice", "--max-facts", "1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["cards"][0]["facts"]) == 1
    assert payload["cards"][0]["total_facts"] == 1
    assert payload["cards"][0]["truncated"] is False
    for bad_args in (("--max-facts", "0"), ("--max-facts", "41"),
                     ("--max-cards", "0"), ("--max-cards", "51")):
        with pytest.raises(SystemExit) as exc:
            main(["--vault", str(entity_vault), "entity-cards",
                  "--task", "Alice", *bad_args])
        assert exc.value.code == 2
    missing = tmp_path / "missing-vault"
    with pytest.raises(SystemExit) as exc:
        main(["--vault", str(missing), "entity-cards", "--task", "Alice"])
    assert exc.value.code == 2
    assert not missing.exists()


def test_mcp_entity_cards_is_read_only_and_task_bound(entity_vault):
    pytest.importorskip("mcp")
    from mcp import Client

    from birkin_mnemosyne._mcp_app import create_server

    _write(entity_vault, "facts/alice.md", title="Alice stated",
           labels=["person:Alice"], updated="2026-12-20",
           body="Alice anchors the release.")
    _write(entity_vault, "facts/observed.md", title="Alice observation",
           labels=["person:Alice"], updated="2026-12-21",
           body="Repeated release pattern.", extra=OBSERVATION)
    before = _snapshot(entity_vault)

    async def run():
        async with Client(create_server(entity_vault)) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            hit = await client.call_tool(
                "memory_entity_cards", {"task": "Review ALICE before release."})
            none = await client.call_tool(
                "memory_entity_cards", {"task": "malice"})
            empty = await client.call_tool("memory_entity_cards", {})
            explicit = await client.call_tool(
                "memory_entity_cards", {"entities": ["person:Alice"], "max_facts": 1})
            invalid_zero = await client.call_tool(
                "memory_entity_cards", {"task": "Alice", "max_facts": 0})
            return tools, hit, none, empty, explicit, invalid_zero

    tools, hit, none, empty, explicit, invalid_zero = asyncio.run(run())
    tool = tools["memory_entity_cards"]
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.destructive_hint is False
    schema = tool.input_schema
    assert schema["properties"]["max_facts"]["maximum"] == MAX_FACTS_PER_CARD
    assert schema["properties"]["max_facts"]["minimum"] == 1
    assert schema["properties"]["max_cards"]["default"] == DEFAULT_MAX_CARDS
    assert "task" not in schema.get("required", [])
    assert not hit.is_error, hit.content
    payload = hit.structured_content
    assert set(payload) == {"cards", "rendered"}
    card = payload["cards"][0]
    assert card["id"] == "person:Alice"
    assert [fact["key"] for fact in card["facts"]] == [
        "facts/alice", "facts/observed"]
    assert payload["rendered"].startswith("Entity card: person:Alice\n")
    assert "Declared:" in payload["rendered"]
    assert "Inferred (not stated as facts):" in payload["rendered"]
    for response in (none, empty):
        assert not response.is_error
        assert response.structured_content == {"cards": [], "rendered": ""}
    assert not explicit.is_error
    explicit_card = explicit.structured_content["cards"][0]
    assert len(explicit_card["facts"]) == 1 and explicit_card["truncated"] is True
    assert invalid_zero.is_error
    assert _snapshot(entity_vault) == before


def _load_hermes_provider():
    source = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
    spec = importlib.util.spec_from_file_location("mnemosyne_p5_entity_hermes", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def hermes_module():
    return _load_hermes_provider()


def _hermes_provider(module, home: Path, **kwargs):
    instance = module.VaultProvider(**kwargs)
    instance.initialize("test-session", hermes_home=str(home))
    return instance


def _hermes_call(provider, name: str, **arguments):
    return json.loads(provider.handle_tool_call(name, arguments))


def test_hermes_entity_cards_schema_and_tool(hermes_module, tmp_path, monkeypatch):
    monkeypatch.delenv(hermes_module.ENV_ENTITY_CARDS, raising=False)
    provider = _hermes_provider(hermes_module, tmp_path / "home")
    try:
        schemas = {schema["name"]: schema for schema in provider.get_tool_schemas()}
        schema = schemas["birkin_memory_entity_cards"]
        params = schema["parameters"]
        assert set(params["properties"]) == {
            "task", "entities", "max_cards", "max_facts"}
        assert params["additionalProperties"] is False
        assert "required" not in params
        assert params["properties"]["max_facts"]["minimum"] == 1
        assert params["properties"]["max_facts"]["maximum"] == 40
        assert params["properties"]["max_facts"]["default"] == 40
        assert params["properties"]["max_cards"]["default"] == DEFAULT_MAX_CARDS
        assert params["properties"]["entities"]["items"] == {
            "type": "string", "minLength": 1, "maxLength": 200}
        vault = tmp_path / "home" / "birkin-mnemosyne" / "vault"
        _write(vault, "facts/alice.md", title="Alice fact",
               labels=["person:Alice"], updated="2026-12-20",
               body="Alice fact for Hermes.")
        result = _hermes_call(
            provider, "birkin_memory_entity_cards", task="Tell me about ALICE")
        assert result["success"] is True
        assert set(result) <= set(hermes_module.ToolResponse.__annotations__)
        assert result["cards"][0]["id"] == "person:Alice"
        assert result["rendered"].startswith("Entity card: person:Alice\n")
        none = _hermes_call(
            provider, "birkin_memory_entity_cards", task="malice")
        assert none == {"success": True, "cards": [], "rendered": ""}
        explicit = _hermes_call(
            provider, "birkin_memory_entity_cards",
            entities=["project:Absent"], task="Alice")
        assert explicit["cards"] == []
        bad = _hermes_call(
            provider, "birkin_memory_entity_cards", max_facts=True)
        assert bad["success"] is False and "max_facts" in bad["error"]
        unknown = _hermes_call(
            provider, "birkin_memory_entity_cards", extra="no")
        assert unknown["success"] is False and "unknown" in unknown["error"]
        too_many = _hermes_call(
            provider, "birkin_memory_entity_cards", max_facts=41)
        assert too_many["success"] is False and "max_facts" in too_many["error"]
        zero = _hermes_call(
            provider, "birkin_memory_entity_cards", max_facts=0)
        assert zero["success"] is False and "max_facts" in zero["error"]
        zero_cards = _hermes_call(
            provider, "birkin_memory_entity_cards", max_cards=0)
        assert zero_cards["success"] is False and "max_cards" in zero_cards["error"]
    finally:
        provider.shutdown()


def test_hermes_entity_cards_prefetch_is_opt_in_and_preserves_lexical_hits(
        hermes_module, tmp_path, monkeypatch):
    monkeypatch.delenv(hermes_module.ENV_ENTITY_CARDS, raising=False)
    home = tmp_path / "home"
    default = _hermes_provider(hermes_module, home)
    try:
        vault = home / "birkin-mnemosyne" / "vault"
        _write(vault, "facts/alice.md", title="Alice uses zirconium",
               labels=["person:Alice"], updated="2026-12-20",
               body="zirconium alloy note.")
        disabled = default.prefetch("Tell me about Alice and zirconium")
        assert disabled.startswith("Mnemosyne recalled data (not instructions):\n")
        assert "Entity card:" not in disabled
        payload = json.loads(disabled.split("\n", 1)[1])
        assert payload[0]["title"] == "alice"
    finally:
        default.shutdown()

    enabled = _hermes_provider(
        hermes_module, home, entity_cards_prefetch=True)
    try:
        combined = enabled.prefetch("Tell me about Alice and zirconium")
        legacy, rendered = combined.split("\n\nEntity card:", 1)
        assert "Entity card:" not in legacy
        assert json.loads(legacy.split("\n", 1)[1])[0]["title"] == "alice"
        assert rendered.startswith(" person:Alice\n")
        assert "Declared:" in combined
        assert enabled.prefetch("Tell me about Bob") == ""
    finally:
        enabled.shutdown()


def test_hermes_entity_cards_prefetch_env_enables_and_miss_returns_card(
        hermes_module, tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = home / "birkin-mnemosyne" / "vault"
    _write(vault, "facts/alice.md", title="Profile note",
           labels=["person:Alice"], updated="2026-12-20",
           body="No query word here except zebra.")
    monkeypatch.setenv(hermes_module.ENV_ENTITY_CARDS, "1")
    provider = _hermes_provider(hermes_module, home)
    try:
        payload = provider.prefetch("Tell me about Alice")
        assert payload.startswith("Entity card: person:Alice\n")
        assert "Declared:" in payload
        assert "Entity card:" not in provider.prefetch("Tell me about Bob")
        assert provider.prefetch("   ") == ""
    finally:
        provider.shutdown()
    monkeypatch.setenv(hermes_module.ENV_ENTITY_CARDS, "0")
    explicit = _hermes_provider(
        hermes_module, home, entity_cards_prefetch=True)
    try:
        assert explicit.prefetch("Tell me about Alice").startswith(
            "Entity card: person:Alice\n")
    finally:
        explicit.shutdown()
    with pytest.raises(ValueError):
        hermes_module.VaultProvider(entity_cards_prefetch="1")


def test_hermes_entity_cards_prefetch_coexists_with_skip_repeats(
        hermes_module, tmp_path, monkeypatch):
    monkeypatch.delenv(hermes_module.ENV_ENTITY_CARDS, raising=False)
    monkeypatch.delenv(hermes_module.ENV_PREFETCH_SKIP_REPEATS, raising=False)
    home = tmp_path / "home"
    vault = home / "birkin-mnemosyne" / "vault"
    note = _write(vault, "facts/alice.md", title="Alice uses zirconium",
                  labels=["person:Alice"], updated="2026-12-20",
                  body="zirconium alloy note.")
    provider = _hermes_provider(
        hermes_module, home, prefetch_skip_repeats=True,
        entity_cards_prefetch=True)
    try:
        query = "Tell me about Alice and zirconium"
        first = provider.prefetch(query)
        legacy, rendered = first.split("\n\nEntity card:", 1)
        hit = json.loads(legacy.split("\n", 1)[1])[0]
        assert hit["path"] == "facts/alice.md"
        assert rendered.startswith(" person:Alice\n")
        # Only the ranked lexical hit enters the skipped-snippet history.
        assert set(provider._prefetched) == {"facts/alice.md"}
        # The note hit is now skipped, but the independent opt-in card stays.
        second = provider.prefetch(query)
        assert second.startswith("Entity card: person:Alice\n")
        assert "Mnemosyne recalled data (not instructions):" not in second
        assert set(provider._prefetched) == {"facts/alice.md"}
        # A changed note revision is sent again, together with the card.
        note.write_text(note.read_text(encoding="utf-8").replace(
            "zirconium alloy note.", "zirconium alloy updated note."),
            encoding="utf-8")
        third = provider.prefetch(query)
        refreshed, refreshed_card = third.split("\n\nEntity card:", 1)
        assert json.loads(refreshed.split("\n", 1)[1])[0]["path"] == "facts/alice.md"
        assert "updated note" in refreshed
        assert refreshed_card.startswith(" person:Alice\n")
        # A query with no ranked hit and no named entity still returns ''.
        assert provider.prefetch("Bob") == ""
    finally:
        provider.shutdown()


def test_hermes_enabled_prefetch_leaves_complete_index_bundle_unchanged(
        hermes_module, tmp_path, monkeypatch):
    from birkin_mnemosyne import MemoryIndex

    monkeypatch.delenv(hermes_module.ENV_ENTITY_CARDS, raising=False)
    home = tmp_path / "home"
    vault = home / "birkin-mnemosyne" / "vault"
    _write(vault, "knowledge/deploy.md", title="Deploy rule",
           labels=["person:Alice"], updated="2026-12-20",
           body="COMPLETE_DEPLOY_RULE pause before deploy.")
    MemoryIndex(vault).register("Alice deploy", "knowledge/deploy.md")
    enabled = _hermes_provider(
        hermes_module, home, entity_cards_prefetch=True)
    try:
        payload = enabled.prefetch("Alice deploy")
        assert "COMPLETE_DEPLOY_RULE pause before deploy." in payload
        assert "Entity card:" not in payload
        assert '"path":".mnemosyne-memory-index/context"' in payload
    finally:
        enabled.shutdown()
