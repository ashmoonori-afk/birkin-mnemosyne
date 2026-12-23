"""A write never loses text or header fields the user wrote by hand."""

from __future__ import annotations

from pathlib import Path

import pytest

from birkin_mnemosyne import Consolidation, KibitzerAdapter, VaultMemory, frontmatter
from birkin_mnemosyne.consolidation import Answer
from birkin_mnemosyne.doctor import diagnose_vault
from birkin_mnemosyne.label_values import LabelError


def _vault(tmp_path: Path, raw: bytes) -> tuple[VaultMemory, Path]:
    note = tmp_path / "plan.md"
    note.write_bytes(raw)
    return VaultMemory({"vault_path": str(tmp_path)}), note


@pytest.mark.parametrize("first", ["-----", "--- 3 May ---", "---- x"])
def test_append_keeps_a_note_that_opens_with_a_dash_line(tmp_path, first):
    text = f"{first}\nMeeting notes\nDecided X\n---\nFollow-up"
    memory, note = _vault(tmp_path, f"{text}\n".encode())
    memory.write_note("plan", "Added.", append=True)
    assert frontmatter.parse(note.read_text(encoding="utf-8"))[1].strip() == f"{text}\n\nAdded."


@pytest.mark.parametrize("opening", ["---", "---  "])
@pytest.mark.parametrize("append", [True, False])
def test_an_update_keeps_the_fields_it_does_not_own(tmp_path, opening, append):
    memory, note = _vault(tmp_path, (
        f"{opening}\r\ntitle: Plan\r\ntype: decision\r\naliases:\r\n  - ADR 7\r\n"
        "tags: work\r\nversion: 1\r\n# mine\r\nstatus: open\r\n---\r\nOne.\r\n").encode())
    for version in (2, 3):   # a second update keeps them once
        memory.write_note("Plan", "Two.", note_type="decision", append=append)
        text = note.read_text(encoding="utf-8")
        meta = frontmatter.parse(text)[0]
        assert (meta["type"], meta["tags"], meta["version"]) == ("decision", ["work"], version)
        assert text.count("aliases:\n  - ADR 7\n# mine\nstatus: open\n---\n") == 1


def test_a_new_note_still_needs_a_known_type(tmp_path):
    path = VaultMemory({"vault_path": str(tmp_path)}).write_note("New", "x", note_type="decision")
    assert frontmatter.parse(path.read_text(encoding="utf-8"))[0]["type"] == "topic"


def test_a_list_at_the_indentation_of_its_key_is_read():
    meta, body = frontmatter.parse("---\ntags:\n- a\n- b\n\ntitle: T\nempty:\n---\nBody")
    assert meta == {"tags": ["a", "b"], "title": "T", "empty": {}} and body == "Body"


def test_a_comment_inside_a_header_list_is_skipped():
    meta, _ = frontmatter.parse(
        "---\ntags:\n- a\n# why: b\n- b\nmore:\n  # note\n  - c\n# end\ntitle: T\n---\n")
    assert meta == {"tags": ["a", "b"], "more": ["c"], "title": "T"}


def test_an_update_keeps_a_single_source_and_fills_an_empty_date(tmp_path):
    memory, note = _vault(
        tmp_path, b"---\ntitle: Plan\ncreated:\nsources: https://example.org/a\n---\nOne.\n")
    memory.write_note("Plan", "Two.", append=True, source="s2")
    meta = frontmatter.parse(note.read_text(encoding="utf-8"))[0]
    assert meta["sources"] == ["https://example.org/a", "s2"]
    assert len(meta["created"]) == 10


@pytest.mark.parametrize("header", ["title: T\n- stray", "- stray\ntitle: T"])
def test_one_odd_header_does_not_stop_the_vault(tmp_path, header):
    memory, note = _vault(tmp_path, f"---\n{header}\n---\nZirconium.\n".encode())
    memory.write_note("Other", "Copper.")
    assert [hit["title"] for hit in memory.search("zirconium")] == ["plan"]
    assert memory.purge_expired() == 0
    assert diagnose_vault(tmp_path)["notes"]["active"] == 2
    before = note.read_bytes()   # readable, but never rewritten by a guess
    with pytest.raises(ValueError, match="mixes a list and keys"):
        memory.write_note("plan", "More.", append=True)
    assert note.read_bytes() == before


def test_add_link_reads_the_header_of_a_bom_note(tmp_path):
    memory, note = _vault(tmp_path, "\ufeff---\ntitle: Plan\ntype: fact\n---\nOne.\n".encode())
    assert memory.add_link("plan", "Target")
    meta, body = frontmatter.parse(note.read_text(encoding="utf-8"))
    assert (meta["title"], meta["type"]) == ("Plan", "fact")
    assert body.strip() == "One.\n\n## Related\n[[Target]]"


@pytest.mark.parametrize("tags", [
    "[a,\n  b]", "[a, b]  # mine", "[\n  a,  # first\n  b\n  ]", "\n  # why\n  - a\n  # and\n  - b"])
def test_an_update_keeps_tags_in_any_list_form(tmp_path, tags):
    memory, note = _vault(tmp_path, f"---\ntitle: Plan\ntags: {tags}\nstatus: open\n---\nOne.\n".encode())
    for _ in range(2):
        memory.write_note("Plan", "Two.")
        meta = frontmatter.parse(note.read_text(encoding="utf-8"))[0]
        assert (meta["tags"], meta["status"]) == (["a", "b"], "open")


@pytest.mark.parametrize("written, items", [
    ('["Issue list, #12", "see [1] #2"]', ["Issue list, #12", "see [1] #2"]),
    ('["Issue list, #12"]  # mine', ["Issue list, #12"]),
    ("['a #1',\n  'b #2']  # mine", ["a #1", "b #2"]),
    ("[work, #urgent]", ["work", "#urgent"]),
])
def test_a_hash_inside_an_item_is_not_a_comment(tmp_path, written, items):
    memory, note = _vault(tmp_path, f"---\ntitle: Plan\nsources: {written}\n---\nOne.\n".encode())
    for _ in range(2):
        memory.write_note("Plan", "Two.")
        assert frontmatter.parse(note.read_text(encoding="utf-8"))[0]["sources"] == items


def test_an_update_refuses_labels_that_go_on_over_lines(tmp_path):
    memory, note = _vault(
        tmp_path, b'---\ntitle: Plan\nlabels: ["a:x",\n  "b:y"]\n---\nOne.\n')
    before = note.read_bytes()
    with pytest.raises(LabelError):
        memory.write_note("Plan", "Two.", append=True)
    assert note.read_bytes() == before


def test_updates_keep_every_comment_line_once(tmp_path):
    memory, note = _vault(tmp_path, (
        "---\n  # first\ntitle: Plan\ntags:\n  # why\n  - a\n"
        "aliases:\n  - A\n  # mine\n  - B\n---\nOne.\n").encode())
    for _ in range(2):
        memory.write_note("Plan", "Two.")
        text = note.read_text(encoding="utf-8")
        assert text.count("  # first\n  # why\naliases:\n  - A\n  # mine\n  - B\n---\n") == 1


@pytest.mark.parametrize("labels", ["", 'labels: ["a:x"]\n'])
def test_a_comment_at_the_margin_does_not_end_the_field_around_it(tmp_path, labels):
    memory, note = _vault(tmp_path, (
        f"---\ntitle: Plan\n{labels}tags:\n  - a\n# why b\n  - b\n"
        "aliases:\n  - A\n# mine\n  - B\n---\nOne.\n").encode())
    for _ in range(2):
        memory.write_note("Plan", "Two.", append=True)
        text = note.read_text(encoding="utf-8")
        meta = frontmatter.parse(text, strict=True)[0]
        assert (meta["title"], meta["tags"], meta["aliases"]) == ("Plan", ["a", "b"], ["A", "B"])
        assert text.count("# why b\naliases:\n  - A\n# mine\n  - B\n---\n") == 1


_SAME = "The release train leaves on Tuesday at noon sharp from platform nine."


def test_a_mixed_header_is_never_offered_for_review_or_rewritten(tmp_path):
    raw = f"---\ntitle: T\nowner:\n  - a\n  b: 1\nsources: book\n---\n{_SAME}\n".encode()
    memory, note = _vault(tmp_path, raw)
    memory.write_note("Other", _SAME)
    review = Consolidation(tmp_path)
    assert (review.questions(), review.skipped) == ((), ("plan.md",))
    assert "plan.md" in [c.path for c in KibitzerAdapter(tmp_path).recall("train").candidates]
    for write in (lambda: memory.write_note("plan", "Two."), lambda: memory.add_link("plan", "Target")):
        with pytest.raises(ValueError, match="mixes a list and keys"):
            write()
    assert note.read_bytes() == raw


def test_a_review_merge_keeps_a_single_source(tmp_path):
    memory, note = _vault(tmp_path, f"---\ntitle: Plan\nsources: book by Ana\n---\n{_SAME}\n".encode())
    memory.write_note("Other", _SAME, source="chat")
    review = Consolidation(tmp_path)
    question = review.questions()[0]
    survivor = "first" if question.first.path == "plan.md" else "second"
    review.apply(question, Answer(question.id, "merge", "Merged.", survivor))
    assert frontmatter.parse(note.read_text(encoding="utf-8"))[0]["sources"] == ["book by Ana", "chat"]
