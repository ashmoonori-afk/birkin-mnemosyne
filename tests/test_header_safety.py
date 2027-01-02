"""A write never loses text or header fields the user wrote by hand."""

from __future__ import annotations

from pathlib import Path

import pytest

from birkin_mnemosyne import Consolidation, KibitzerAdapter, VaultMemory, frontmatter, label_frontmatter
from birkin_mnemosyne.consolidation import Answer
from birkin_mnemosyne.doctor import diagnose_vault
from birkin_mnemosyne.label_values import LabelError
from birkin_mnemosyne.note_lifecycle import forget_note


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


@pytest.mark.parametrize("append", [True, False])
def test_commented_negative_note_stays_protected_on_update(tmp_path, append):
    memory, note = _vault(tmp_path, (
        b"---\ntitle: Plan\npolarity: negative # do not repeat\nversion: 2 # bump\n"
        b'labels: ["topic:a # b"] # mine\r\nstatus: open # keep\n---\nOne.\n'))
    memory.write_note("Other", "Two active notes allow an archive.")
    before = forget_note(memory.dex, "plan")
    memory.write_note("Plan", "Two.", append=append)
    raw = note.read_bytes()
    meta, body = frontmatter.parse(raw.decode("utf-8"))
    assert (meta["polarity"], meta["version"]) == ("negative", 3)
    assert body.strip() == ("One.\n\nTwo." if append else "Two.")
    assert b'labels: ["topic:a # b"] # mine\r\nstatus: open # keep\n' in raw
    for result in (before, forget_note(memory.dex, "plan", confirm=True)):
        assert not result["allowed"] and not result["archived"]
        assert result["dropped"][0]["reason"] == "protected note"
    assert note.exists()


@pytest.mark.parametrize("value, expected", [
    ("negative # do not repeat", "negative"),
    ("Fix #118 bug", "Fix"),
    ("2 # bump", 2),
    ("true\t# note", True),
    ("null # none", None),
    ("https://example.com#frag", "https://example.com#frag"),
    ("C# # language", "C#"),
    ("foo#bar", "foo#bar"),
    ("Issue#118", "Issue#118"),
    ("don't # comment", "don't"),
    ("'negative # keep' # trailing", "negative # keep"),
    ("'it''s # here' # trailing", "it's # here"),
    ('"negative # keep" # trailing', "negative # keep"),
    (r'"say \"#hi\" # keep" # trailing', 'say "#hi" # keep'),
    ('[a, "b # c"] # trailing', ["a", "b # c"]),
    ("[a, # first\n  'b # c',\n  C#] # trailing", ["a", "b # c", "C#"]),
    ("[a, #first, a comment\n  b]", ["a", "b"]),
    ("[a, #first] ignored\n  b] # trailing", ["a", "b"]),
    ("[[a] # inner\n  ] # outer", [["a"]]),
    ("['a, # b', c] # comment ending in ]", ["a, # b", "c"]),
    ("[work, #urgent] # trailing", ["work", "#urgent"]),
    ("[work, #two words]", ["work", "#two words"]),
    ("[Ticket #42, email]", ["Ticket #42", "email"]),
    ("#urgent", "#urgent"),
    ("['90s, music, rock]", ["'90s", "music", "rock"]),
    ("['90s, '00s]", ["'90s", "'00s"]),
])
def test_frontmatter_comment_boundaries(value, expected):
    meta, body = frontmatter.parse(f"---\nk: {value}\n---\nBody # untouched")
    assert meta == {"k": expected}
    assert body == "Body # untouched"


def test_hand_typed_hashtags_survive_note_updates(tmp_path):
    cases = [
        (b"---\ntitle: Plan\ntags: [work, #two words]\n---\nOne.\n", "tags", ["work", "#two words"]),
        (b"---\ntitle: Plan\nsources: [Ticket #42, email]\n---\nOne.\n", "sources", ["Ticket #42", "email"]),
        (b"---\ntitle: Plan\ntags: #urgent\n---\nOne.\n", "tags", ["#urgent"]),
        (b"---\ntitle: Plan\ntags:\n  - #urgent\n---\nOne.\n", "tags", ["#urgent"]),
        (b"---\ntitle: Plan\ntags: ['90s, music, rock]\n---\nOne.\n", "tags", ["'90s", "music", "rock"]),
    ]
    for idx, (raw, field, expected) in enumerate(cases):
        sub = tmp_path / f"case_{idx}"
        sub.mkdir()
        memory, note = _vault(sub, raw)
        memory.write_note("Plan", "Two.", append=True)
        meta = frontmatter.parse(note.read_text(encoding="utf-8"))[0]
        assert meta[field] == expected


def test_nested_hashtag_list_does_not_swallow_indented_polarity(tmp_path):
    raw = (
        b"---\ntitle: Plan\nmetadata:\n  tags: [[work, #urgent]]\n"
        b"  polarity: negative\n---\nOne.\n"
    )
    meta, _ = frontmatter.parse(raw.decode("utf-8"))
    assert meta["metadata"] == {"tags": [["work", "#urgent"]], "polarity": "negative"}
    # Also verify top-level tags: [[work, #urgent]] followed by an indented polarity line.
    top_raw = b"---\ntitle: Plan\ntags: [[work, #urgent]]\n  polarity: negative\n---\nOne.\n"
    top_meta, _ = frontmatter.parse(top_raw.decode("utf-8"))
    assert top_meta["tags"] == [["work", "#urgent"]]
    assert top_meta["polarity"] == "negative"
    memory, note = _vault(tmp_path, top_raw)
    memory.write_note("Other", "Two active notes allow an archive.")
    memory.write_note("Plan", "Two.", append=True)
    after = frontmatter.parse(note.read_text(encoding="utf-8"))[0]
    assert after["polarity"] == "negative"
    res = forget_note(memory.dex, "plan", confirm=True)
    assert not res["allowed"] and not res["archived"]


def test_comment_only_values_introduce_nested_blocks():
    meta, _ = frontmatter.parse(
        "---\ntags: # list below\n  - negative # comment: ignored\n"
        '  - "a # b" # comment\n  - "a: # b" # comment\n  - key: val # comment\n'
        "  - key: 'v # w' # comment\n  - https://example.com#frag # link\n"
        "meta: # nested\n  k: v # comment\nempty: # nothing\n---\n")
    assert meta == {
        "tags": ["negative", "a # b", "a: # b", {"key": "val"}, {"key": "v # w"},
                 "https://example.com#frag"],
        "meta": {"k": "v"}, "empty": {},
    }


def test_block_items_can_introduce_commented_lists():
    meta, _ = frontmatter.parse(
        "---\nitems:\n  - key: # nested\n      - a # note\n    other: 2 # count\n"
        "  - [b, # first\n    'c # d'] # trailing\n"
        "  - # mapping\n    key: one # comment\n  - # list\n    - two # comment\n---\n")
    assert meta["items"] == [
        {"key": ["a"], "other": 2}, ["b", "c # d"], {"key": "one"}, ["two"],
    ]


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


@pytest.mark.parametrize("labels", [
    '["a:x",\n  "b:y"]',
    '["a:x] # inside",\n  "b:y"]',
    '["a:x",\t# a misleading ]\n  "b:y"]',
    '["a:x",\t#a misleading ]\n  "b:y"]',
    '["a:x", #misleading]\n  "b:y"]',
    '["a:x", #first, misleading ]\n  "b:y"]',
    '[topic:a #comment]\n  topic:b]',
    '["a:x", "b:y" #comment]\n  "c:z"]',
    '[["a:x"], #comment]\n  "b:y"]',
    '[["a:x"] # inner\n  ] # outer',
    '[["a:x"]\n  , "b:y"]',
])
def test_an_update_refuses_labels_that_go_on_over_lines(tmp_path, labels):
    memory, note = _vault(
        tmp_path, f"---\ntitle: Plan\nlabels: {labels}\n---\nOne.\n".encode())
    before = note.read_bytes()
    with pytest.raises(LabelError):
        memory.write_note("Plan", "Two.", append=True)
    assert note.read_bytes() == before
    edited, warning = label_frontmatter.apply_label_edit(before, '["topic:a"]')
    assert edited == before
    assert warning is not None


def test_other_fields_does_not_leak_column_zero_closing_bracket():
    raw = b"---\ntitle: Plan\ntags: [\n  a,\n  b\n]\nstatus: open\n---\nOne.\n"
    assert label_frontmatter.other_fields(raw, frozenset({b"title", b"tags"})) == "status: open\n"


def test_block_list_mapping_with_extra_spaces_after_dash_preserves_siblings():
    meta, _ = frontmatter.parse("---\nitems:\n  -   a:\n        x: 1\n      b: 2\n---\n")
    assert meta == {"items": [{"a": {"x": 1}, "b": 2}]}
    meta2, _ = frontmatter.parse(
        "---\nitems:\n  -   a:\n        - x\n      b: 2\n---\n", strict=True)
    assert meta2 == {"items": [{"a": ["x"], "b": 2}]}


def test_nested_legacy_backslash_list_does_not_swallow_following_lines():
    meta, _ = frontmatter.parse(
        '---\nmetadata:\n  paths: ["D:\\dir\\"]\n  other: 1\n'
        'items:\n  - ["D:\\dir\\"]\n  - next\n---\n')
    assert meta == {"metadata": {"paths": ["D:\\dir\\"], "other": 1}, "items": [["D:\\dir\\"], "next"]}
    nested, _ = frontmatter.parse(
        '---\nmetadata:\n  paths: [["D:\\dir\\"]]\n  polarity: negative\n---\n')
    assert nested == {"metadata": {"paths": [["D:\\dir\\"]], "polarity": "negative"}}
    deep_nested, _ = frontmatter.parse(
        '---\nmetadata:\n  paths: [[["D:\\dir\\"], "x"]]\n  polarity: negative\n---\n')
    assert deep_nested["metadata"]["polarity"] == "negative"
    multiline, _ = frontmatter.parse(
        '---\nmetadata:\n  paths: [\n    "D:\\dir\\"]\n  polarity: negative\n---\n')
    assert multiline == {"metadata": {"paths": ["D:\\dir\\"], "polarity": "negative"}}


def test_multiline_comments_and_hashtag_lists_preserve_following_fields():
    assert frontmatter.parse("---\ntags: [a, #first] #comment\n  b]\n---\n")[0] == {"tags": ["a", "b"]}
    assert frontmatter.parse("---\ntags: [a, #see [1]\n  b]\n---\n")[0] == {"tags": ["a", "b"]}
    assert frontmatter.parse("---\ntags: [a, #first, see [1]\n  b]\n---\n")[0] == {"tags": ["a", "b"]}
    assert frontmatter.parse(
        "---\nmetadata:\n  tags: [[work, #urgent]] # keep\n  polarity: negative\n---\n")[0] == {
        "metadata": {"tags": [["work", "#urgent"]], "polarity": "negative"},
    }
    assert frontmatter.parse(
        "---\nmetadata:\n  tags: [work, #two words] # keep\n  polarity: negative\n---\n")[0] == {
        "metadata": {"tags": ["work", "#two words"], "polarity": "negative"},
    }
    assert frontmatter.parse(
        "---\nmetadata:\n  sources: [Ticket #42, email] # keep\n  polarity: negative\n---\n")[0] == {
        "metadata": {"sources": ["Ticket #42", "email"], "polarity": "negative"},
    }
    assert frontmatter.parse(
        "---\nmetadata:\n  tags: [\n    work,\n    #urgent]\n  polarity: negative\n---\n")[0] == {
        "metadata": {"tags": ["work", "#urgent"], "polarity": "negative"},
    }
    # Non-ASCII, numeric, dotted, `#`, and quoted sibling keys after hashtag lists
    for key_line, key_name, key_val in [
        ("  한글: 값", "한글", "값"),
        ("  2026: archived", "2026", "archived"),
        ("  a.b: 1", "a.b", 1),
        ("  c#: lang", "c#", "lang"),
        ('  "note": ok', '"note"', "ok"),
    ]:
        parsed = frontmatter.parse(
            f"---\nmetadata:\n  tags: [work, #urgent]\n{key_line}\n  polarity: negative\n---\n")[0]
        assert parsed == {"metadata": {"tags": ["work", "#urgent"], key_name: key_val, "polarity": "negative"}}
    # Sibling mapping values with quoted `]` must not be mistaken for flow continuations
    for val_raw, val_parsed in [
        ('"see ]"', "see ]"),
        ("'see ]'", "see ]"),
        ('"]"', "]"),
        ('"a" # see ]', "a"),
    ]:
        parsed = frontmatter.parse(
            f"---\nmetadata:\n  tags: [work, #urgent]\n  note: {val_raw}\n  polarity: negative\n---\n")[0]
        assert parsed == {"metadata": {"tags": ["work", "#urgent"], "note": val_parsed, "polarity": "negative"}}
    # Multiline flow continuation containing `: ` and closing `]`
    assert frontmatter.parse("---\ntags: [a, #first] #comment\n  Note: see ref]\n---\n")[0] == {
        "tags": ["a", "Note: see ref"],
    }
    # Valid multiline nested list with escaped quotes and comma must not trigger legacy fallback
    assert frontmatter.parse('---\nitems: [\n  ["say \\"a, b\\""],\n  ["c"]\n  ]\n---\n')[0] == {
        "items": [['say "a, b"'], ["c"]],
    }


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
