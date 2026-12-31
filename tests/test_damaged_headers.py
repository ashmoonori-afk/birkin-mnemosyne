"""One damaged header never takes the rest of the vault out of search."""

import pytest

from birkin_mnemosyne import frontmatter
from birkin_mnemosyne.mnemosyne import Mnemosyne

DAMAGED = {
    "a number longer than int() reads": "9" * 5000,
    "a negative one": "-" + "9" * 5000,
    "one inside a list": "[1, " + "9" * 5000 + "]",
    "lists nested past the recursion limit": "[" * 3000 + "]" * 3000,
}


@pytest.mark.parametrize("value", DAMAGED.values(), ids=DAMAGED)
@pytest.mark.parametrize("field", ["confidence", "tags", "proof_count", "evidence"])
def test_a_damaged_header_leaves_every_note_searchable(tmp_path, field, value):
    (tmp_path / "good.md").write_text("---\ntitle: Good\n---\nQuartz.\n", encoding="utf-8")
    (tmp_path / "bad.md").write_text(
        f"---\ntitle: Bad\n{field}: {value}\n---\nQuartz too.\n", encoding="utf-8")
    hits = Mnemosyne(tmp_path, semantic=False).search("quartz")
    assert {hit["slug"] for hit in hits} == {"good", "bad"}


def test_an_unreadable_number_stays_as_written():
    digits = "9" * 5000
    assert frontmatter.parse(f"---\nn: {digits}\nm: 12\n---\n")[0] == {"n": digits, "m": 12}


def test_a_header_indented_past_the_recursion_limit_has_no_metadata():
    header = "\n".join(f"{' ' * n}k:" for n in range(1100))
    assert frontmatter.parse(f"---\n{header}\n---\nQuartz.") == ({}, "Quartz.")
    with pytest.raises(ValueError, match="nested too deeply"):
        frontmatter.parse(f"---\n{header}\n---\nQuartz.", strict=True)
