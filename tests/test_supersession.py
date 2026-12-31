"""Supersession as first-class memory state (P1a).

Curation ``supersede`` writes additive frontmatter metadata on both notes,
keeps the human-readable marker/related link, journals both exact originals in
one review transaction, hides stale notes from ordinary recall and render, and
reports state/integrity without writing.  Full as_of/validity queries are P1b.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from test_cli_vault_resolution import run_cli

from birkin_mnemosyne import (
    Consolidation,
    MemoryIndex,
    VaultMemory,
    curation,
    frontmatter,
    supersession,
)
from birkin_mnemosyne.doctor import diagnose_vault
from birkin_mnemosyne.memory import VaultMemory as _VaultMemory
from birkin_mnemosyne.mnemosyne import INDEX_FILE, INDEX_VERSION, Mnemosyne
from birkin_mnemosyne.review_journal import ReviewError
from birkin_mnemosyne.store import FileStore, Source, SqliteStore, migrate

NOW = datetime(2026, 7, 3, 12, 0, tzinfo=timezone.utc)
STAMP = "2026-07-03T12:00:00+00:00"

OLD = "knowledge/old-region.md"
NEW = "knowledge/new-region.md"
MID = "knowledge/mid-region.md"
FINAL = "knowledge/final-region.md"
PLAN_A = "a/plan.md"
PLAN_B = "b/plan.md"
PLAN_REPL = "knowledge/new-plan.md"
PLAN_OTHER = "knowledge/other.md"


def _vault(tmp_path: Path) -> tuple[VaultMemory, Path]:
    vault = tmp_path / "vault"
    vault.mkdir()
    return _VaultMemory({"vault_path": str(vault)}), vault


def _write_raw(vault: Path, rel: str, raw: str | bytes) -> Path:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(raw, str):
        path.write_text(raw, encoding="utf-8", newline="")
    else:
        path.write_bytes(raw)
    return path


def _note(title: str, body: str, extra: str = "") -> str:
    return (f"---\ntitle: {title}\ntype: fact\nupdated: 2026-01-01\n"
            f"{extra}---\n\n{body}\n")


def _apply(vault: Path, ops: list[dict[str, Any]], *, apply: bool = True):
    return curation.evaluate_plan(
        vault, {"plan_version": 1, "ops": ops, "summary": "test"},
        apply=apply, provider="test", now=NOW)


def _old_new(vault: Path, *, old_extra: str = "", new_extra: str = "") -> None:
    _write_raw(vault, OLD, _note("Old region", "The region was eu-west. sharedtoken",
                                 old_extra))
    _write_raw(vault, NEW, _note("New region", "The region is us-east. sharedtoken",
                                 new_extra))


def _same_stem_vault(tmp_path: Path):
    """Two notes share the title/stem ``plan``; the bare slug belongs to b."""
    _memory, vault = _vault(tmp_path)
    a = _write_raw(vault, PLAN_A, _note(
        "Plan", "version A plan body sharedtoken"))
    b = _write_raw(vault, PLAN_B, _note(
        "Plan", "version B plan body sharedtoken"))
    other = _write_raw(vault, PLAN_OTHER, _note(
        "Other", "other note sharedtoken"))
    repl = _write_raw(vault, PLAN_REPL, _note(
        "New plan", "replacement sharedtoken"))
    os.utime(a, (1_700_000_000, 1_700_000_000))
    os.utime(other, (1_700_000_000, 1_700_000_000))
    os.utime(repl, (1_700_000_000, 1_700_000_000))
    os.utime(b, (1_700_000_100, 1_700_000_100))   # newest: owns bare "plan"
    dex = Mnemosyne(vault)
    keys = {key: entry["rel"] for key, entry in dex.entries().items()}
    assert keys["plan"] == PLAN_B and keys["a/plan"] == PLAN_A
    return vault, a, b, other, repl


# -- apply, metadata, preservation, refusal ----------------------------------

def test_apply_writes_metadata_markers_and_preserves_handwritten_headers(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    old_raw = (
        "\ufeff---\r\n# keep this comment\r\ntitle: Old region\r\ntype: fact\r\n"
        "updated: 2026-01-01\r\ncustom: keep me\r\ntags:\r\n  - one\r\n  - two\r\n"
        "---\r\n\r\nOld body line.\r\n")
    new_raw = (
        "---\n# new header comment\ntitle: New region\ntype: fact\n"
        "updated: 2026-01-01\ncustom-new: stays\n"
        'supersedes: ["knowledge/earlier-old.md"]  # keep this comment\n'
        "---\n\nNew body line.\n\n## Related\n- [[Old region]]\n")
    old = _write_raw(vault, OLD, old_raw.encode("utf-8"))
    new = _write_raw(vault, NEW, new_raw)
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    assert out.dropped == []
    record, = out.effected
    assert record["op"] == "supersede" and record["stale"] == "old-region"
    assert len(record["transaction_id"]) == 32
    assert old.exists() and new.exists() and not any(
        p.name.startswith("_archive") for p in vault.rglob("*.md"))

    old_bytes = old.read_bytes()
    assert old_bytes.startswith(b"\xef\xbb\xbf---\r\n")
    old_text = old_bytes.decode("utf-8-sig")
    meta, body = frontmatter.parse(old_text)
    assert meta["superseded_by"] == NEW
    assert meta["superseded_at"] == STAMP
    assert meta["custom"] == "keep me" and meta["tags"] == ["one", "two"]
    assert "# keep this comment" in old_text and "\r\n" in old_text
    assert "Old body line." in body
    assert "> Superseded by [[New region]]" in old_text

    new_text = new.read_text(encoding="utf-8")
    new_meta, new_body = frontmatter.parse(new_text)
    assert new_meta["supersedes"] == ["knowledge/earlier-old.md", OLD]
    assert new_meta["custom-new"] == "stays"
    assert "# new header comment" in new_text and "# keep this comment" in new_text
    assert new_text.count("supersedes:") == 1
    assert "## Related" in new_text and new_text.count("- [[Old region]]") == 1
    assert "New body line." in new_body
    assert new_text.startswith("---\n"); assert "custom-new: stays" in new_text

    # A second identical supersede is refused, not silently overwritten.
    before_old, before_new = old.read_bytes(), new.read_bytes()
    again = _apply(vault, [{"op": "supersede", "stale": "old-region",
                            "by": "new-region"}])
    assert again.accepted == [] and again.effected == []
    assert [d["reason"] for d in again.dropped] == ["already superseded"]
    assert old.read_bytes() == before_old and new.read_bytes() == before_new


def test_notes_without_frontmatter_get_a_minimal_header_and_keep_their_body(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    old = _write_raw(vault, OLD, "Plain old body, no header.\n")
    new = _write_raw(vault, NEW, "Plain new body, no header.\n")
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    assert [e["op"] for e in out.effected] == ["supersede"]

    old_text = old.read_text(encoding="utf-8")
    new_text = new.read_text(encoding="utf-8")
    assert old_text.startswith("---\n")
    assert old_text.endswith("\n\n> Superseded by [[new-region]]\n")
    assert "Plain old body, no header." in old_text
    meta, body = frontmatter.parse(old_text)
    assert meta["superseded_by"] == NEW and meta["superseded_at"] == STAMP
    assert "Plain old body, no header." in body

    new_meta, new_body = frontmatter.parse(new_text)
    assert new_meta["supersedes"] == [OLD]
    assert "Plain new body, no header." in new_body
    assert "## Related\n- [[old-region]]" in new_text


@pytest.mark.parametrize("which, malformed", [
    ("old", "---\ntitle: Old region\ntype: fact\nupdated: 2026-01-01\n"),
    ("old", "---\ntitle: Old region\ntitle: Again\ntype: fact\n---\n\nOld.\n"),
    ("old", "---\ntitle: Old region\nstray header text\ntype: fact\n---\n\nOld.\n"),
    ("old", "---\ntitle: Old region\nowner:\n  - a\n  b: 1\n---\n\nOld.\n"),
    ("new", "---\ntitle: New region\ntype: fact\nupdated: 2026-01-01\n"),
    ("new", "---\ntitle: New region\ntitle: Again\ntype: fact\n---\n\nNew.\n"),
    ("new", "---\ntitle: New region\nstray header text\ntype: fact\n---\n\nNew.\n"),
])
def test_malformed_header_is_refused_cleanly_for_either_note(
        tmp_path: Path, which: str, malformed: str) -> None:
    _memory, vault = _vault(tmp_path)
    valid_old = _note("Old region", "Old body.")
    valid_new = _note("New region", "New body.")
    old = _write_raw(vault, OLD, malformed if which == "old" else valid_old)
    new = _write_raw(vault, NEW, malformed if which == "new" else valid_new)
    before_old, before_new = old.read_bytes(), new.read_bytes()

    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    assert out.accepted and out.accepted[0]["op"] == "supersede"
    record, = out.effected
    assert "error" in record and "frontmatter" in record["error"]
    assert "transaction_id" not in record
    assert old.read_bytes() == before_old and new.read_bytes() == before_new
    assert not list(vault.glob(".mnemosyne-reviews/*.json"))
    assert "superseded_by" not in old.read_text(encoding="utf-8", errors="replace")
    assert "supersedes" not in new.read_text(encoding="utf-8", errors="replace")


def test_supersedes_existing_multiline_form_is_left_untouched(tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _write_raw(vault, OLD, _note("Old region", "Old."))
    new = _write_raw(vault, NEW, _note(
        "New region", "New.", "supersedes:\n  - knowledge/earlier.md\n"))
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    assert out.effected and "transaction_id" in out.effected[0]
    text = new.read_text(encoding="utf-8")
    # Optional additive field: an exotic/multiline existing value is not
    # rewritten, while the reciprocal Related link is still added.
    assert "supersedes:\n  - knowledge/earlier.md\n" in text
    assert "- [[Old region]]" in text


@pytest.mark.parametrize("bad", [
    "knowledge/bad\nname.md",
    "knowledge/bad\rname.md",
    "knowledge/bad\r\nname.md",
    "knowledge/bad\x00name.md",
    "knowledge/bad\x1fname.md",
    "knowledge/bad\x7fname.md",
    "knowledge/bad\x85name.md",
    "knowledge/bad\u2028name.md",
    "knowledge/bad\u2029name.md",
])
def test_reference_path_validation_refuses_control_and_line_breaks(bad: str) -> None:
    with pytest.raises(supersession.SupersessionError,
                       match="control characters or line breaks"):
        supersession.validate_reference_path(bad)
    # A safe vault-relative path (including spaces/unicode) is returned as is.
    for good in (OLD, "knowledge/my note (v2).md", "knowledge/한글.md"):
        assert supersession.validate_reference_path(good) == good
    with pytest.raises(supersession.SupersessionError, match="empty path"):
        supersession.validate_reference_path("")


def test_compose_refuses_line_breaks_in_either_written_path() -> None:
    stale_raw = _note("Old region", "Old body.").encode("utf-8")
    replacement_raw = _note("New region", "New body.").encode("utf-8")
    for stale_rel, replacement_rel in (
        ("knowledge/bad\nold.md", NEW),
        (OLD, "knowledge/bad\rnew.md"),
        ("knowledge/bad\u2028old.md", NEW),
    ):
        with pytest.raises(supersession.SupersessionError,
                           match="control characters or line breaks"):
            supersession.compose_supersede(
                stale_raw, replacement_raw,
                stale_title="Old region", replacement_title="New region",
                stale_rel=stale_rel, replacement_rel=replacement_rel, now=NOW)
    # Originals are never modified by the pure composition/refusal.
    assert stale_raw == _note("Old region", "Old body.").encode("utf-8")
    assert replacement_raw == _note("New region", "New body.").encode("utf-8")


@pytest.mark.parametrize("bad_value", [
    "knowledge/bad\nname.md", "knowledge/bad\rname.md",
    "knowledge/bad\u2028name.md", "knowledge/bad\x00name.md",
])
@pytest.mark.parametrize("bad_field", ["stale", "by"])
def test_gate_and_apply_refuse_control_characters_in_bound_paths_before_writing(
        tmp_path: Path, bad_field: str, bad_value: str) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    dex = Mnemosyne(vault)
    dex.refresh()
    snap = curation._snapshot(dex)
    before = {OLD: (vault / OLD).read_bytes(),
              NEW: (vault / NEW).read_bytes()}
    bindings = {
        "old-region": bad_value if bad_field == "stale" else OLD,
        "new-region": bad_value if bad_field == "by" else NEW,
    }
    plan = {"plan_version": 1, "summary": "bad path", "ops": [
        {"op": "supersede", "stale": "old-region", "by": "new-region"}]}
    gated = curation.validate_clamp(
        plan, dex, snap, now=NOW, bindings=bindings)
    assert gated.accepted == [] and len(gated.dropped) == 1
    assert gated.dropped[0].reason == supersession.UNSAFE_PATH_MESSAGE

    from birkin_mnemosyne.curation_apply import apply_plan
    records = apply_plan(
        [{"op": "supersede", "stale": "old-region", "by": "new-region"}],
        vault, dex, now=NOW, bindings=bindings)
    record, = records
    assert "error" in record and "transaction_id" not in record
    assert "control characters or line breaks" in record["error"]
    assert {OLD: (vault / OLD).read_bytes(),
            NEW: (vault / NEW).read_bytes()} == before
    assert not list(vault.glob(".mnemosyne-reviews/*.json"))


# -- path-stable plan references (same-stem duplicate notes) -----------------

def test_link_rekey_does_not_retarget_later_supersede_full_plan_path(
        tmp_path: Path) -> None:
    vault, a, b, other, repl = _same_stem_vault(tmp_path)
    before_a, before_b = a.read_bytes(), b.read_bytes()
    ops = [
        {"op": "link", "a": "a/plan", "b": "other"},
        {"op": "supersede", "stale": "plan", "by": "new-plan"},
    ]
    dry = _apply(vault, ops, apply=False)
    assert dry.accepted == ops and dry.dropped == []
    assert a.read_bytes() == before_a and b.read_bytes() == before_b

    out = _apply(vault, ops, apply=True)
    assert out.accepted == ops and out.dropped == []
    assert [e["op"] for e in out.effected] == ["link", "supersede"]
    record = out.effected[1]
    assert record["stale"] == "plan" and record["by"] == "new-plan"
    assert len(record["transaction_id"]) == 32

    # The link updated a/plan.md (and made it the newest same-stem file), but
    # "plan" still names the note it named at plan start: b/plan.md.
    meta_a, _ = frontmatter.parse(a.read_text(encoding="utf-8"))
    meta_b, body_b = frontmatter.parse(b.read_text(encoding="utf-8"))
    assert "superseded_by" not in meta_a and "superseded_at" not in meta_a
    assert "- [[Other]]" in a.read_text(encoding="utf-8")
    assert "Superseded by" not in a.read_text(encoding="utf-8")
    assert meta_b["superseded_by"] == PLAN_REPL
    assert meta_b["superseded_at"] == STAMP
    assert "> Superseded by [[New plan]]" in body_b
    meta_repl, _ = frontmatter.parse(repl.read_text(encoding="utf-8"))
    assert meta_repl["supersedes"] == [PLAN_B]
    assert "- [[Plan]]" in repl.read_text(encoding="utf-8")
    assert [e["op"] for e in out.effected if e["op"] == "supersede"] == [
        "supersede"]
    # The other same-stem note was neither superseded nor journaled.
    journal = json.loads((
        vault / ".mnemosyne-reviews" / f"{record['transaction_id']}.json"
    ).read_text(encoding="utf-8"))
    assert {c["source"] for c in journal["changes"]} == {PLAN_B, PLAN_REPL}


def test_rezone_rekey_after_link_still_targets_plan_start_note(
        tmp_path: Path) -> None:
    vault, a, b, _other, repl = _same_stem_vault(tmp_path)
    ops = [
        {"op": "link", "a": "a/plan", "b": "other"},
        {"op": "rezone", "slug": "a/plan", "zone": "infrastructure"},
        {"op": "supersede", "stale": "plan", "by": "new-plan"},
    ]
    out = _apply(vault, ops, apply=True)
    assert out.dropped == []
    assert [e["op"] for e in out.effected] == ["link", "rezone", "supersede"]
    # a/plan.md moved to infrastructure/plan.md and kept its link, but was not
    # marked stale; b/plan.md is still the note bound to bare "plan".
    moved_a = vault / "infrastructure" / "plan.md"
    assert moved_a.is_file() and not a.exists()
    meta_moved, _ = frontmatter.parse(moved_a.read_text(encoding="utf-8"))
    assert "superseded_by" not in meta_moved and "- [[Other]]" in (
        moved_a.read_text(encoding="utf-8"))
    meta_b, _ = frontmatter.parse(b.read_text(encoding="utf-8"))
    assert meta_b["superseded_by"] == PLAN_REPL
    meta_repl, _ = frontmatter.parse(repl.read_text(encoding="utf-8"))
    assert meta_repl["supersedes"] == [PLAN_B]


def test_run_curation_pass_keeps_plan_start_binding_for_same_stem(
        tmp_path: Path) -> None:
    vault, a, b, _other, repl = _same_stem_vault(tmp_path)
    before_a = a.read_bytes()

    def complete(_prompt: str) -> str:
        return json.dumps({"plan_version": 1, "summary": "update plan", "ops": [
            {"op": "link", "a": "a/plan", "b": "other"},
            {"op": "supersede", "stale": "plan", "by": "new-plan"},
        ]})

    out = curation.run_curation_pass(
        vault, complete, provider="test", now=NOW)
    assert out.dropped == []
    assert [e["op"] for e in out.effected] == ["link", "supersede"]
    assert len(out.effected[1]["transaction_id"]) == 32
    meta_a, _ = frontmatter.parse(a.read_text(encoding="utf-8"))
    assert "superseded_by" not in meta_a
    assert "- [[Other]]" in a.read_text(encoding="utf-8")
    assert a.read_bytes() != before_a   # the link itself did edit a/plan.md
    meta_b, _ = frontmatter.parse(b.read_text(encoding="utf-8"))
    assert meta_b["superseded_by"] == PLAN_REPL
    assert meta_b["superseded_at"] == STAMP
    meta_repl, _ = frontmatter.parse(repl.read_text(encoding="utf-8"))
    assert meta_repl["supersedes"] == [PLAN_B]


def test_supersede_follows_moved_stale_note_and_moved_replacement(
        tmp_path: Path) -> None:
    vault, _a, b, _other, repl = _same_stem_vault(tmp_path)
    ops = [
        {"op": "rezone", "slug": "plan", "zone": "infrastructure"},
        {"op": "rezone", "slug": "new-plan", "zone": "infrastructure"},
        {"op": "supersede", "stale": "plan", "by": "new-plan"},
    ]
    out = _apply(vault, ops, apply=True)
    assert out.dropped == []
    assert [e["op"] for e in out.effected] == [
        "rezone", "rezone", "supersede"]
    assert len(out.effected[2]["transaction_id"]) == 32
    moved_stale = vault / "infrastructure" / "plan.md"
    moved_repl = vault / "infrastructure" / "new-plan.md"
    assert moved_stale.is_file() and moved_repl.is_file()
    assert not b.exists() and not repl.exists()
    meta_stale, _ = frontmatter.parse(moved_stale.read_text(encoding="utf-8"))
    meta_repl, _ = frontmatter.parse(moved_repl.read_text(encoding="utf-8"))
    assert meta_stale["superseded_by"] == "infrastructure/new-plan.md"
    assert meta_repl["supersedes"] == ["infrastructure/plan.md"]
    # a/plan.md never became the target despite the moves/rekeying.
    meta_a, _ = frontmatter.parse((vault / PLAN_A).read_text(encoding="utf-8"))
    assert "superseded_by" not in meta_a
    assert "- [[Other]]" not in (vault / PLAN_A).read_text(encoding="utf-8")


def test_single_op_apply_plan_uses_plan_start_identity(tmp_path: Path) -> None:
    vault, a, b, _other, repl = _same_stem_vault(tmp_path)
    before_a = a.read_bytes()
    dex = Mnemosyne(vault)
    dex.refresh()
    from birkin_mnemosyne.curation_apply import apply_plan
    records = apply_plan(
        [{"op": "supersede", "stale": "plan", "by": "new-plan"}],
        vault, dex, now=NOW)
    record, = records
    assert record["op"] == "supersede" and "transaction_id" in record
    assert a.read_bytes() == before_a
    meta_b, _ = frontmatter.parse(b.read_text(encoding="utf-8"))
    assert meta_b["superseded_by"] == PLAN_REPL
    meta_repl, _ = frontmatter.parse(repl.read_text(encoding="utf-8"))
    assert meta_repl["supersedes"] == [PLAN_B]


# -- curation gate safety -----------------------------------------------------

def test_gate_rejects_self_supersede(tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    before_old = (vault / OLD).read_bytes()
    before_new = (vault / NEW).read_bytes()
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "old-region"}])
    assert out.accepted == [] and out.effected == []
    assert [d["reason"] for d in out.dropped] == ["self-supersede"]
    assert (vault / OLD).read_bytes() == before_old
    assert (vault / NEW).read_bytes() == before_new


def test_already_superseded_note_refuses_conflicting_and_duplicate_supersede(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _write_raw(vault, FINAL, _note("Final region", "The region is ap-south."))
    first = _apply(vault, [{"op": "supersede", "stale": "old-region",
                            "by": "new-region"}])
    assert "transaction_id" in first.effected[0]
    old_after, new_after = (vault / OLD).read_bytes(), (vault / NEW).read_bytes()

    for by in ("new-region", "final-region"):
        out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                              "by": by}])
        assert out.accepted == [] and out.effected == []
        assert [d["reason"] for d in out.dropped] == ["already superseded"]
    assert (vault / OLD).read_bytes() == old_after
    assert (vault / NEW).read_bytes() == new_after
    final_meta = frontmatter.parse((vault / FINAL).read_text(encoding="utf-8"))[0]
    assert "supersedes" not in final_meta and "superseded_by" not in final_meta


def test_chain_is_allowed_and_cycle_is_rejected(tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _write_raw(vault, MID, _note("Mid region", "The region moved to eu-central."))
    _write_raw(vault, FINAL, _note("Final region", "The region is ap-south."))

    first = _apply(vault, [{"op": "supersede", "stale": "old-region",
                            "by": "mid-region"}])
    assert "transaction_id" in first.effected[0]
    # Middle may itself be superseded later: A -> B -> C is a valid chain.
    second = _apply(vault, [{"op": "supersede", "stale": "mid-region",
                             "by": "final-region"}])
    assert "transaction_id" in second.effected[0]
    states = {
        "old-region": frontmatter.parse((vault / OLD).read_text(encoding="utf-8"))[0],
        "mid-region": frontmatter.parse((vault / MID).read_text(encoding="utf-8"))[0],
        "final-region": frontmatter.parse((vault / FINAL).read_text(encoding="utf-8"))[0],
    }
    assert states["old-region"]["superseded_by"] == MID
    assert states["mid-region"]["superseded_by"] == FINAL
    assert "superseded_by" not in states["final-region"]
    assert states["mid-region"]["supersedes"] == [OLD]
    assert states["final-region"]["supersedes"] == [MID]

    # C -> A closes the three-note cycle and is dropped by the gate.
    before = {rel: (vault / rel).read_bytes() for rel in (OLD, MID, FINAL)}
    cyclic = _apply(vault, [{"op": "supersede", "stale": "final-region",
                             "by": "old-region"}])
    assert cyclic.accepted == [] and cyclic.effected == []
    assert [d["reason"] for d in cyclic.dropped] == ["supersede cycle"]
    assert {rel: (vault / rel).read_bytes() for rel in (OLD, MID, FINAL)} == before


def test_two_note_cycle_in_one_plan_drops_the_cycle_without_writing(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    before = {rel: (vault / rel).read_bytes() for rel in (OLD, NEW)}
    dry = _apply(vault, [
        {"op": "supersede", "stale": "old-region", "by": "new-region"},
        {"op": "supersede", "stale": "new-region", "by": "old-region"}],
        apply=False)
    assert dry.accepted == [{"op": "supersede", "stale": "old-region",
                             "by": "new-region"}]
    assert dry.dropped == [{"op": {"op": "supersede", "stale": "new-region",
                                   "by": "old-region"},
                            "reason": "supersede cycle"}]
    applied = _apply(vault, [
        {"op": "supersede", "stale": "old-region", "by": "new-region"},
        {"op": "supersede", "stale": "new-region", "by": "old-region"}])
    assert [e["op"] for e in applied.effected] == ["supersede"]
    assert "transaction_id" in applied.effected[0]
    meta_new = frontmatter.parse((vault / NEW).read_text(encoding="utf-8"))[0]
    assert "superseded_by" not in meta_new
    assert (vault / OLD).read_bytes() != before[OLD]


def test_gate_rejects_archived_replacement_and_direct_apply_rechecks_state(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    # Archive the replacement through the normal curation path.
    archived = _apply(vault, [{"op": "archive", "slug": "new-region"}])
    assert any(e["op"] == "archive" for e in archived.effected)
    before_old = (vault / OLD).read_bytes()
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    assert out.accepted == [] and out.effected == []
    assert [d["reason"] for d in out.dropped] == ["replacement note is archived"]
    assert (vault / OLD).read_bytes() == before_old

    # Bypassing the gate with apply_plan still refuses archived targets.
    _write_raw(vault, FINAL, _note("Final region", "Final."))
    dex = Mnemosyne(vault)
    from birkin_mnemosyne.curation_apply import apply_plan
    records = apply_plan([{"op": "supersede", "stale": "old-region",
                           "by": "new-region"}], vault, dex, now=NOW)
    assert records and "error" in records[0]
    assert "archived" in records[0]["error"]
    assert (vault / OLD).read_bytes() == before_old


# -- journal / undo -----------------------------------------------------------

def test_supersede_is_journaled_and_undo_restores_both_notes_byte_exact(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    old = _write_raw(vault, OLD, _note("Old region", "Old body."))
    new = _write_raw(vault, NEW, _note("New region", "New body."))
    before_old, before_new = old.read_bytes(), new.read_bytes()
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    txn = out.effected[0]["transaction_id"]
    journal = vault / ".mnemosyne-reviews" / f"{txn}.json"
    assert journal.is_file()
    manifest = json.loads(journal.read_text(encoding="utf-8"))
    assert manifest["state"] == "committed" and len(manifest["changes"]) == 2
    assert {c["source"] for c in manifest["changes"]} == {OLD, NEW}
    assert all(c["before_sha256"] and c["after_sha256"]
               for c in manifest["changes"])
    assert all(c["before"] and c["after"] for c in manifest["changes"])
    assert "superseded_by" in old.read_text(encoding="utf-8")
    assert "supersedes" in new.read_text(encoding="utf-8")

    receipt = Consolidation(vault).undo(txn)
    assert receipt.state == "undone"
    assert old.read_bytes() == before_old and new.read_bytes() == before_new
    assert "superseded_by" not in old.read_text(encoding="utf-8")
    assert "supersedes" not in new.read_text(encoding="utf-8")
    with pytest.raises(ReviewError, match="already restored"):
        Consolidation(vault).undo(txn)


@pytest.mark.parametrize("edited", ["old", "new"])
def test_undo_refuses_if_either_post_image_was_edited(
        tmp_path: Path, edited: str) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    txn = out.effected[0]["transaction_id"]
    target = vault / (OLD if edited == "old" else NEW)
    target.write_bytes(target.read_bytes() + b"\nmanual edit\n")
    edited_bytes = target.read_bytes()
    other = vault / (NEW if edited == "old" else OLD)
    other_before_undo = other.read_bytes()
    with pytest.raises(ReviewError, match="post-image changed"):
        Consolidation(vault).undo(txn)
    # Nothing was partially restored: both files remain at their post-images.
    assert target.read_bytes() == edited_bytes
    assert other.read_bytes() == other_before_undo
    assert json.loads((vault / ".mnemosyne-reviews" / f"{txn}.json").read_text(
        encoding="utf-8"))["state"] == "committed"


def test_multiple_supersede_ops_each_get_a_transaction_and_undo_in_order(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _write_raw(vault, OLD, _note("Old region", "First stale."))
    _write_raw(vault, MID, _note("Mid region", "Second stale."))
    _write_raw(vault, FINAL, _note("Final region", "Current."))
    before = {rel: (vault / rel).read_bytes() for rel in (OLD, MID, FINAL)}
    out = _apply(vault, [
        {"op": "supersede", "stale": "old-region", "by": "mid-region"},
        {"op": "supersede", "stale": "mid-region", "by": "final-region"}])
    records = [e for e in out.effected if e["op"] == "supersede"]
    assert len(records) == 2 and all("transaction_id" in e for e in records)
    t1, t2 = (e["transaction_id"] for e in records)
    assert t1 != t2
    assert len(list(vault.glob(".mnemosyne-reviews/*.json"))) == 2
    after_first = {rel: (vault / rel).read_bytes() for rel in (OLD, MID, FINAL)}

    # Undo the second transaction: it restores Mid/Final to their state after
    # the first transaction, leaving A -> B in place.
    assert Consolidation(vault).undo(t2).state == "undone"
    mid_after_t2 = (vault / MID).read_bytes()
    assert frontmatter.parse(mid_after_t2.decode("utf-8"))[0].get(
        "superseded_by") is None
    assert frontmatter.parse(mid_after_t2.decode("utf-8"))[0].get(
        "supersedes") == [OLD]
    assert (vault / FINAL).read_bytes() == before[FINAL]
    assert (vault / OLD).read_bytes() == after_first[OLD]
    # Undo the first transaction: both originals are byte-exact again.
    assert Consolidation(vault).undo(t1).state == "undone"
    assert {rel: (vault / rel).read_bytes() for rel in (OLD, MID, FINAL)} == before


def test_failed_second_write_rolls_back_both_notes_no_partial_commit(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _memory, vault = _vault(tmp_path)
    old = _write_raw(vault, OLD, _note("Old region", "Old body."))
    new = _write_raw(vault, NEW, _note("New region", "New body."))
    before_old, before_new = old.read_bytes(), new.read_bytes()
    from birkin_mnemosyne import review_journal

    original = review_journal._replace_captured
    calls = {"n": 0}

    def fail_second(captures: Path, source: Path, expected: bytes,
                    replacement: bytes) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full (simulated)")
        original(captures, source, expected, replacement)

    monkeypatch.setattr(review_journal, "_replace_captured", fail_second)
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    record, = out.effected
    assert "error" in record and "rolled back" in record["error"]
    assert old.read_bytes() == before_old and new.read_bytes() == before_new
    journal = next(iter(vault.glob(".mnemosyne-reviews/*.json")))
    assert json.loads(journal.read_text(encoding="utf-8"))["state"] == "rolled-back"


# -- recall, list, get, render, cache -----------------------------------------

def test_search_excludes_superseded_by_default_and_preserves_active_scores(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _write_raw(vault, "knowledge/other-a.md",
               _note("Other A", "Another sharedtoken region note."))
    _write_raw(vault, "knowledge/other-b.md",
               _note("Other B", "sharedtoken sharedtoken region elsewhere."))
    dex = Mnemosyne(vault)
    before = dex.search("sharedtoken region", limit=50)
    assert {h["slug"] for h in before} >= {"old-region", "new-region",
                                           "other-a", "other-b"}
    assert all("status" not in h and "superseded_by" not in h
               for h in before)

    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"}])
    dex = Mnemosyne(vault)
    entries = dex.entries()
    assert entries["old-region"]["superseded_by"] == NEW
    assert entries["old-region"]["superseded_at"] == STAMP
    assert entries["new-region"]["superseded_by"] is None
    assert entries["other-a"]["superseded_by"] is None

    included = dex.search("sharedtoken region", limit=50,
                          include_superseded=True)
    default = dex.search("sharedtoken region", limit=50)
    # Excluding the stale note happens before the candidate cut and without
    # any rescoring or reordering: every remaining hit keeps exactly the same
    # score and relative order it has in the unfiltered ranking.
    assert default == [h for h in included if h["slug"] != "old-region"]
    assert [h["slug"] for h in default] == [
        h["slug"] for h in included if h["slug"] != "old-region"]
    assert all(h["score"] == next(other["score"] for other in included
                                  if other["slug"] == h["slug"])
               for h in default)
    old_hit = next(h for h in included if h["slug"] == "old-region")
    assert old_hit["status"] == "superseded"
    assert old_hit["superseded_by"] == NEW and old_hit["superseded_at"] == STAMP
    assert all("status" not in h for h in included if h["slug"] != "old-region")

    # The migration/service wrapper forwards the flag and keeps provenance
    # declared-only (#121) while adding state fields only to stale hits.
    memory = _VaultMemory({"vault_path": str(vault)})
    wrapped_default = memory.search("sharedtoken region", limit=50)
    assert "old-region" not in {h["title"] for h in wrapped_default}
    assert all("status" not in h and "basis" not in h for h in wrapped_default)
    wrapped = memory.search("sharedtoken region", limit=50,
                            include_superseded=True)
    stale = next(h for h in wrapped if h["title"] == "old-region")
    assert stale["status"] == "superseded"
    assert stale["superseded_by"] == NEW and stale["superseded_at"] == STAMP
    assert all("basis" not in h for h in wrapped)
    active = next(h for h in wrapped if h["title"] == "new-region")
    assert "status" not in active and "superseded_by" not in active


def test_expired_and_archived_visibility_is_unchanged(tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _write_raw(vault, "knowledge/expired.md",
               _note("Expired region", "sharedtoken expired region.",
                     "expires_at: 2026-01-01\n"))
    _write_raw(vault, "knowledge/archived.md",
               _note("Archived region", "sharedtoken archived region."))
    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"},
                   {"op": "archive", "slug": "archived"}])
    dex = Mnemosyne(vault)
    names = {h["slug"] for h in dex.search("sharedtoken region", limit=50)}
    assert "expired" not in names and "archived" not in names
    assert "old-region" not in names and "new-region" in names
    included = {h["slug"] for h in dex.search(
        "sharedtoken region", limit=50, include_superseded=True)}
    assert "old-region" in included
    assert "expired" not in included and "archived" not in included
    archived = dex.search("sharedtoken", limit=50, include_archive=True)
    assert {h["slug"] for h in archived} == {"archived", "new-region"}


def test_render_omits_superseded_digest_but_complete_index_bundle_is_unchanged(
        tmp_path: Path) -> None:
    memory, vault = _vault(tmp_path)
    _old_new(vault)
    before = memory.render(limit=20)
    assert "Old region" in before and "New region" in before
    index = MemoryIndex(vault)
    index.register("region", OLD)
    index.register("region", NEW)
    bundle_before = index.read().context
    memory = _VaultMemory({"vault_path": str(vault)})
    assert "Old region" in memory.render(limit=20)   # also in INDEX context
    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"}])
    memory = _VaultMemory({"vault_path": str(vault)})
    digest = memory.render(limit=20)
    # The always-loaded digest drops the stale note; the complete routed INDEX
    # bundle is preserved untouched (authors should route current notes).
    assert "New region" in digest
    assert digest.count("- [[Old region]]") == 0
    assert index.read().context == bundle_before


def test_get_list_and_show_report_supersession_state(tmp_path: Path) -> None:
    memory, vault = _vault(tmp_path)
    _old_new(vault)
    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"}])
    memory = _VaultMemory({"vault_path": str(vault)})
    listed = {entry["title"]: entry for entry in memory.list_notes()}
    assert set(listed) == {"Old region", "New region"}
    assert listed["Old region"]["superseded_by"] == NEW
    assert listed["Old region"]["superseded_at"] == STAMP
    assert listed["Old region"]["status"] == "superseded"
    assert "status" not in listed["New region"]
    assert "superseded_by" not in listed["New region"]


def test_old_index_cache_without_supersession_fields_is_rebuilt(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"}])
    fresh = Mnemosyne(vault)
    entries = fresh.entries()
    assert entries["old-region"]["superseded_by"] == NEW
    # Simulate a cache written by INDEX_VERSION 5: same fingerprints, no
    # supersession keys, a lower version that must force a rebuild.
    stale_notes = {}
    for slug, entry in entries.items():
        stale_notes[slug] = {key: value for key, value in entry.items()
                             if key not in {"superseded_by", "superseded_at"}}
    stale = {"version": INDEX_VERSION - 1, "notes": stale_notes}
    (vault / INDEX_FILE).write_bytes(zlib.compress(
        json.dumps(stale, separators=(",", ":")).encode("utf-8")))
    rebuilt = Mnemosyne(vault)
    assert rebuilt.search("sharedtoken", limit=10) and all(
        h["slug"] != "old-region" for h in rebuilt.search("sharedtoken", limit=10))
    included = rebuilt.search("sharedtoken", limit=10, include_superseded=True)
    old_hit = next(h for h in included if h["slug"] == "old-region")
    assert old_hit["status"] == "superseded"
    stored = json.loads(zlib.decompress((vault / INDEX_FILE).read_bytes()))
    assert stored["version"] == INDEX_VERSION
    assert stored["notes"]["old-region"]["superseded_by"] == NEW


# -- MCP surface --------------------------------------------------------------

def _mcp_ok(vault: Path, name: str, arguments: dict[str, Any] | None = None
            ) -> dict[str, Any]:
    from mcp import Client
    from birkin_mnemosyne._mcp_app import create_server

    async def run() -> Any:
        async with Client(create_server(vault)) as client:
            return await client.call_tool(name, arguments or {})

    result = asyncio.run(run())
    assert not result.is_error, result.content
    return result.structured_content


def _mcp_raw(vault: Path, name: str, arguments: dict[str, Any]
             ) -> Any:
    from mcp import Client
    from birkin_mnemosyne._mcp_app import create_server

    async def run() -> Any:
        async with Client(create_server(vault)) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(run())


def test_mcp_search_get_list_curate_and_review_undo_surface(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    before_old, before_new = (vault / OLD).read_bytes(), (vault / NEW).read_bytes()

    # Schema exposes the optional flag with default false.
    from mcp import Client
    from birkin_mnemosyne._mcp_app import create_server

    async def tools() -> dict[str, Any]:
        async with Client(create_server(vault)) as client:
            listed = await client.list_tools()
            return {tool.name: tool for tool in listed.tools}

    schema = asyncio.run(tools())["memory_search"].input_schema
    assert "include_superseded" in schema["properties"]
    assert schema["properties"]["include_superseded"].get("default") is False

    # memory_curate(apply=True) returns the transaction id in effected.
    curate = _mcp_ok(vault, "memory_curate", {
        "plan": {"plan_version": 1, "summary": "update region",
                 "ops": [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}]},
        "apply": True})
    record, = curate["effected"]
    assert record["op"] == "supersede" and len(record["transaction_id"]) == 32
    expected_stamp = frontmatter.parse(
        (vault / OLD).read_text(encoding="utf-8"))[0]["superseded_at"]
    assert expected_stamp.endswith("+00:00")

    default = _mcp_ok(vault, "memory_search",
                      {"query": "sharedtoken", "limit": 10})["results"]
    assert [h["slug"] for h in default] == ["new-region"]
    assert all("status" not in h for h in default)
    included = _mcp_ok(vault, "memory_search", {
        "query": "sharedtoken", "limit": 10, "include_superseded": True
    })["results"]
    by_slug = {h["slug"]: h for h in included}
    assert set(by_slug) == {"old-region", "new-region"}
    assert by_slug["old-region"]["status"] == "superseded"
    assert by_slug["old-region"]["superseded_by"] == NEW
    assert by_slug["old-region"]["superseded_at"] == expected_stamp
    assert "status" not in by_slug["new-region"]

    old_detail = _mcp_ok(vault, "memory_get_note", {"note": "old-region"})
    assert old_detail["status"] == "superseded"
    assert old_detail["superseded_by"] == NEW
    assert old_detail["superseded_at"] == expected_stamp
    new_detail = _mcp_ok(vault, "memory_get_note", {"note": "new-region"})
    assert new_detail["status"] == "active"
    assert new_detail["superseded_by"] is None
    assert new_detail["superseded_at"] is None

    listed = {n["slug"]: n for n in _mcp_ok(vault, "memory_list")["notes"]}
    assert set(listed) == {"old-region", "new-region"}
    assert listed["old-region"]["status"] == "superseded"
    assert listed["old-region"]["superseded_by"] == NEW
    assert listed["old-region"]["superseded_at"] == expected_stamp
    assert "status" not in listed["new-region"]
    assert "superseded_by" not in listed["new-region"]

    # Dry undo changes nothing; confirmed undo restores the exact originals.
    dry = _mcp_ok(vault, "memory_review_undo", {
        "transaction_id": record["transaction_id"], "confirm": False})
    assert dry["dry_run"] is True
    assert (vault / OLD).read_bytes() != before_old
    undone = _mcp_ok(vault, "memory_review_undo", {
        "transaction_id": record["transaction_id"], "confirm": True})
    assert undone["dry_run"] is False and undone["state"] == "undone"
    assert (vault / OLD).read_bytes() == before_old
    assert (vault / NEW).read_bytes() == before_new


def test_mcp_review_undo_refuses_edited_postimage_without_partial_restore(
        tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    txn = out.effected[0]["transaction_id"]
    edited = (vault / NEW).read_bytes() + b"\nmanual edit\n"
    (vault / NEW).write_bytes(edited)
    result = _mcp_raw(vault, "memory_review_undo",
                      {"transaction_id": txn, "confirm": True})
    assert result.is_error
    assert b"post-image changed" in str(result.content).encode()
    assert (vault / NEW).read_bytes() == edited
    assert "superseded_by" in (vault / OLD).read_text(encoding="utf-8")


# -- CLI surface --------------------------------------------------------------

def test_cli_search_show_and_list_expose_supersession(tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"}])

    result = run_cli("search", "sharedtoken", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    hits = json.loads(result.stdout)["results"]
    assert [h["slug"] for h in hits] == ["new-region"]
    assert "status" not in hits[0]
    result = run_cli("search", "sharedtoken", "--include-superseded",
                     "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    by_slug = {h["slug"]: h for h in json.loads(result.stdout)["results"]}
    assert set(by_slug) == {"old-region", "new-region"}
    assert by_slug["old-region"]["status"] == "superseded"
    assert by_slug["old-region"]["superseded_by"] == NEW
    assert by_slug["old-region"]["superseded_at"] == STAMP
    assert "status" not in by_slug["new-region"]

    show_old = run_cli("show", "old-region", "--vault", str(vault), cwd=tmp_path)
    assert show_old.returncode == 0, show_old.stderr
    detail = json.loads(show_old.stdout)
    assert detail["status"] == "superseded"
    assert detail["superseded_by"] == NEW and detail["superseded_at"] == STAMP
    show_new = run_cli("show", "new-region", "--vault", str(vault), cwd=tmp_path)
    assert show_new.returncode == 0, show_new.stderr
    active = json.loads(show_new.stdout)
    assert active["status"] == "active"
    assert active["superseded_by"] is None and active["superseded_at"] is None

    listed = run_cli("list", "--vault", str(vault), cwd=tmp_path)
    assert listed.returncode == 0, listed.stderr
    entries = {n["slug"]: n for n in json.loads(listed.stdout)["notes"]}
    assert set(entries) == {"old-region", "new-region"}
    assert entries["old-region"]["status"] == "superseded"
    assert entries["old-region"]["superseded_by"] == NEW
    assert entries["old-region"]["superseded_at"] == STAMP
    assert "status" not in entries["new-region"]
    assert "superseded_by" not in entries["new-region"]


# -- Hermes provider ----------------------------------------------------------

_HERMES = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
_spec = importlib.util.spec_from_file_location("mnemosyne_hermes_supersession", _HERMES)
assert _spec is not None and _spec.loader is not None
_hermes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hermes)


@pytest.fixture
def hermes_provider(tmp_path: Path):
    instance = _hermes.VaultProvider()
    instance.initialize("test-session", hermes_home=str(tmp_path / "home"))
    yield instance
    instance.shutdown()


def _hermes_call(provider: Any, name: str, **arguments: Any) -> dict[str, Any]:
    return json.loads(provider.handle_tool_call(name, arguments))


def test_hermes_search_schema_flag_provider_and_prefetch_exclusion(
        hermes_provider: Any) -> None:
    schemas = {schema["name"]: schema["parameters"]
               for schema in hermes_provider.get_tool_schemas()}
    search = schemas["birkin_memory_search"]
    assert search["additionalProperties"] is False
    flag = search["properties"]["include_superseded"]
    assert flag["type"] == "boolean" and flag["default"] is False

    vault = Path(hermes_provider._memory.vault)
    _old_new(vault)
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    assert "transaction_id" in out.effected[0]

    default = _hermes_call(hermes_provider, "birkin_memory_search",
                           query="sharedtoken")
    assert [h["slug"] for h in default["results"]] == ["new-region"]
    assert all("status" not in h for h in default["results"])
    included = _hermes_call(hermes_provider, "birkin_memory_search",
                            query="sharedtoken", include_superseded=True)
    by_slug = {h["slug"]: h for h in included["results"]}
    assert set(by_slug) == {"old-region", "new-region"}
    assert by_slug["old-region"]["status"] == "superseded"
    assert by_slug["old-region"]["superseded_by"] == NEW
    assert by_slug["old-region"]["superseded_at"] == STAMP
    assert "status" not in by_slug["new-region"]

    invalid = _hermes_call(hermes_provider, "birkin_memory_search",
                           query="sharedtoken", include_superseded="yes")
    assert not invalid["success"] and "include_superseded" in invalid["error"]

    old_detail = _hermes_call(hermes_provider, "birkin_memory_get_note",
                              title="old-region")
    assert old_detail["status"] == "superseded"
    assert old_detail["superseded_by"] == NEW
    assert old_detail["superseded_at"] == STAMP
    new_detail = _hermes_call(hermes_provider, "birkin_memory_get_note",
                              title="new-region")
    assert new_detail["status"] == "active"
    assert new_detail["superseded_by"] is None
    assert new_detail["superseded_at"] is None
    declared = set(_hermes.ToolResponse.__annotations__)
    for response in (default, included, old_detail, new_detail):
        assert set(response) <= declared

    # Legacy ranked prefetch uses ordinary recall: stale note is not routed.
    payload = hermes_provider.prefetch("sharedtoken")
    prefetched = json.loads(payload.split("\n", 1)[1])
    assert [h["slug"] for h in prefetched] == ["new-region"]


# -- store parity -------------------------------------------------------------

def test_sqlite_store_migration_and_recall_carry_supersession_parity(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"}])
    source = Source("run-p1a", "person:test", "test")
    system = tmp_path / "system"
    system.mkdir()
    sqlite_path = system / "memory.db"
    report = migrate(vault, sqlite_path, default_source=source)
    assert report.memories == 2
    # FileStore over the original vault and the migrated SQLite store agree.
    file_default = FileStore(vault).recall("sharedtoken", limit=10)
    file_included = FileStore(vault).recall(
        "sharedtoken", limit=10, include_superseded=True)
    with SqliteStore(sqlite_path) as store:
        sql_default = store.recall("sharedtoken", limit=10)
        sql_included = store.recall("sharedtoken", limit=10,
                                    include_superseded=True)
        engine = store._engine
        assert engine._notes is not None
        entries = engine._notes
        assert entries["old-region"]["superseded_by"] == NEW
        assert entries["old-region"]["superseded_at"] == STAMP
        assert entries["new-region"]["superseded_by"] is None
        assert sql_default == file_default
        assert sql_included == file_included
        old_hit = next(h for h in sql_included if h["slug"] == "old-region")
        assert old_hit["status"] == "superseded"
        assert old_hit["superseded_by"] == NEW
        assert old_hit["superseded_at"] == STAMP
        assert all("status" not in h for h in sql_default)


# -- doctor -------------------------------------------------------------------

def test_doctor_reports_superseded_count_and_is_read_only(tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _old_new(vault)
    _apply(vault, [{"op": "supersede", "stale": "old-region",
                    "by": "new-region"}])
    before = {p.relative_to(vault).as_posix(): p.read_bytes()
              for p in vault.rglob("*.md")}
    report = diagnose_vault(vault)
    section = report["supersession"]
    assert section["superseded"] == 1 and section["issues"] == []
    assert section["ok"] is True and section["legacy_markers"] == 0
    assert report["notes"]["superseded"] == 1
    assert report["ok"] is True
    assert {p.relative_to(vault).as_posix(): p.read_bytes()
            for p in vault.rglob("*.md")} == before

    result = run_cli("doctor", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["supersession"]["superseded"] == 1
    assert payload["notes"]["superseded"] == 1


def test_doctor_reports_broken_target_cycle_archived_target_and_duplicate(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _write_raw(vault, "knowledge/broken.md",
               _note("Broken", "Body.", 'superseded_by: "knowledge/missing.md"\n'
                     'superseded_at: "2026-07-03T12:00:00+00:00"\n'))
    # Use a relative POSIX reference for the cycle pair.
    _write_raw(vault, "knowledge/a.md",
               _note("A", "Body.", 'superseded_by: "knowledge/b.md"\n'))
    _write_raw(vault, "knowledge/b.md",
               _note("B", "Body.", 'superseded_by: "knowledge/a.md"\n'))
    _write_raw(vault, "knowledge/dup.md",
               _note("Dup", "Body.", 'superseded_by: "knowledge/x.md"\n'
                     'superseded_by: "knowledge/y.md"\n'))
    # Create archived target C in the archive zone and a stale note pointing to it.
    _write_raw(vault, "_archive/knowledge/c.md", _note("C archived", "Old."))
    _write_raw(vault, "knowledge/points-archived.md",
               _note("Points archived", "Body.",
                     'superseded_by: "_archive/knowledge/c.md"\n'))
    before = {p.relative_to(vault).as_posix(): p.read_bytes()
              for p in vault.rglob("*.md")}
    report = diagnose_vault(vault)
    section = report["supersession"]
    kinds = {(issue["kind"], issue["note"]) for issue in section["issues"]}
    assert ("broken_target", "knowledge/broken.md") in kinds
    assert ("target_archived", "knowledge/points-archived.md") in kinds
    assert ("duplicate_key", "knowledge/dup.md") in kinds
    cycle_notes = {issue["note"] for issue in section["issues"]
                   if issue["kind"] == "cycle"}
    assert cycle_notes and cycle_notes <= {"knowledge/a.md", "knowledge/b.md"}
    assert section["superseded"] == 5
    assert section["ok"] is False and report["ok"] is False
    assert any("supersession" in warning for warning in report["warnings"])
    assert {p.relative_to(vault).as_posix(): p.read_bytes()
            for p in vault.rglob("*.md")} == before


def test_doctor_counts_legacy_text_marker_without_treating_it_as_state(
        tmp_path: Path) -> None:
    _memory, vault = _vault(tmp_path)
    _write_raw(vault, OLD, _note(
        "Old region", "Old body.\n\n> Superseded by [[New region]]"))
    _write_raw(vault, NEW, _note("New region", "New body."))
    report = diagnose_vault(vault)
    assert report["supersession"]["superseded"] == 0
    assert report["supersession"]["legacy_markers"] == 1
    assert report["supersession"]["ok"] is True and report["ok"] is True
    dex = Mnemosyne(vault)
    assert {h["slug"] for h in dex.search("body", limit=10)} == {
        "old-region", "new-region"}
    # Applying supersede upgrades the legacy marker to metadata without
    # duplicating the human-readable line.
    out = _apply(vault, [{"op": "supersede", "stale": "old-region",
                          "by": "new-region"}])
    assert "transaction_id" in out.effected[0]
    text = (vault / OLD).read_text(encoding="utf-8")
    assert text.count("> Superseded by [[New region]]") == 1
    assert frontmatter.parse(text)[0]["superseded_by"] == NEW
