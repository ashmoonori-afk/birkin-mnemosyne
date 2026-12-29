"""Evidence/provenance metadata contract, tolerant reads and read exposure.

Covers the strict validator, the tolerant reader, the pure formatter,
handwritten-note compatibility, MCP/Hermes/CLI read surfaces, malformed
metadata tolerance, the preservation of handwritten blocks on append and the
absence of any ranking, write or access-tracking change.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

import birkin_mnemosyne as mnemosyne_package
from birkin_mnemosyne import (
    BASIS_VALUES,
    EvidenceError,
    format_provenance,
    frontmatter,
    provenance_fields_from_text,
    read_provenance,
    validate_provenance,
)
from birkin_mnemosyne.evidence import MIN_EVIDENCE, provenance_fields
from birkin_mnemosyne.memory import VaultMemory
from birkin_mnemosyne.mnemosyne import DYNAMICS_FILE, Mnemosyne
from test_cli_vault_resolution import run_cli

# -- shared fixtures ---------------------------------------------------------

QUOTE = "exact sentence"
QUOTE_HASH = hashlib.sha256(QUOTE.encode("utf-8")).hexdigest()
QUOTE_ITEM = {"source": "alpha-note", "quote": QUOTE}
SELECTOR_ITEM = {"source": "beta-note", "selector": "## Decision"}

OBSERVED = {
    "basis": "observation",
    "evidence": [
        {"source": "alpha-note", "quote": QUOTE},
        {"source": "beta-note", "selector": "## Decision",
         "quote_sha256": QUOTE_HASH},
    ],
    "proof_count": 2,
    "generated_by": "manual-test",
    "generated_at": "2026-12-24",
}
OBSERVATION_FIELDS = {**OBSERVED, "provenance_valid": True}

LEGACY_FIELDS = {
    "basis": "stated",
    "evidence": [],
    "proof_count": 0,
    "generated_by": None,
    "generated_at": None,
    "provenance_valid": True,
}
MALFORMED_FIELDS = {
    "basis": "rumour",
    "evidence": [],
    "proof_count": 0,
    "generated_by": None,
    "generated_at": None,
    "provenance_valid": False,
}

OBSERVATION_PROVENANCE = (
    "basis: observation\n"
    "evidence:\n"
    "  - source: alpha-note\n"
    '    quote: "exact sentence"\n'
    "  - source: beta-note\n"
    '    selector: "## Decision"\n'
    f'    quote_sha256: "{QUOTE_HASH}"\n'
    "proof_count: 2\n"
    'generated_by: "manual-test"\n'
    'generated_at: "2026-12-24"\n'
)
MALFORMED_PROVENANCE = (
    "basis: rumour\n"
    "evidence: not-a-list\n"
    "proof_count: 9\n"
)


def _note_text(title: str, body: str, provenance: str = "",
               updated: str = "2026-12-24") -> str:
    return (
        "---\n"
        f'title: "{title}"\n'
        "type: topic\n"
        f"created: {updated}\n"
        f"updated: {updated}\n"
        "confidence: 0.7\n"
        "polarity: positive\n"
        "version: 1\n"
        "sources: []\n"
        "tags: []\n"
        + provenance
        + "---\n\n"
        + body
        + "\n"
    )


def _write_note_bytes(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _broken_provenance_text() -> str:
    """A provenance list whose continuation key is at two spaces, not four."""
    return (
        "---\n"
        'title: "Broken provenance"\n'
        "type: topic\n"
        "created: 2026-12-24\n"
        "updated: 2026-12-24\n"
        "basis: observation\n"
        "evidence:\n"
        "  - source: alpha-note\n"
        "  quote: two-space continuation cannot be parsed\n"
        "---\n\n"
        "sharedprobe brokenheader body.\n"
    )


def _seed_mixed_vault(vault: Path) -> None:
    knowledge = vault / "knowledge"
    _write_note_bytes(
        knowledge / "team-preference.md",
        _note_text("Team preference",
                   "sharedprobe quartzite async preference.",
                   OBSERVATION_PROVENANCE),
    )
    _write_note_bytes(
        knowledge / "legacy-note.md",
        _note_text("Legacy note", "sharedprobe legacyterm plain statement."),
    )
    _write_note_bytes(
        knowledge / "malformed-note.md",
        _note_text("Malformed note",
                   "sharedprobe malformedterm damaged metadata.",
                   MALFORMED_PROVENANCE),
    )


def _digests(vault: Path) -> dict[str, str]:
    return {
        path.relative_to(vault).as_posix():
            hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(vault.rglob("*"))
        if path.is_file()
        and (path.suffix == ".md" or path.name == DYNAMICS_FILE)
    }


# -- validator: basis --------------------------------------------------------

def test_validator_defaults_to_stated_without_fields() -> None:
    expected = {
        "basis": "stated",
        "evidence": [],
        "proof_count": 0,
        "generated_by": None,
        "generated_at": None,
    }
    assert validate_provenance({}) == expected
    assert validate_provenance({"basis": None, "evidence": None}) == expected
    legacy = {"title": "Legacy", "type": "topic", "tags": ["a"]}
    before = copy.deepcopy(legacy)
    assert validate_provenance(legacy) == expected
    assert legacy == before


def test_validator_normalises_deduced_metadata_without_mutating_input() -> None:
    meta = {
        "title": "A note with other frontmatter",
        "basis": " Deduced ",
        "evidence": [{
            "source": " alpha-note ",
            "quote": f"  {QUOTE}  ",
            "quote_sha256": f" {QUOTE_HASH} ",
        }],
        "generated_by": " manual-test ",
        "generated_at": " 2026-12-24T08:30:00Z ",
        "owner": "someone",
    }
    before = copy.deepcopy(meta)
    assert validate_provenance(meta) == {
        "basis": "deduced",
        "evidence": [{
            "source": "alpha-note",
            "quote": QUOTE,
            "quote_sha256": QUOTE_HASH,
        }],
        "proof_count": 1,
        "generated_by": "manual-test",
        "generated_at": "2026-12-24T08:30:00Z",
    }
    assert meta == before


@pytest.mark.parametrize("evidence", [
    [{"source": "alpha-note", "quote": "q"}],
    [{"source": "alpha-note", "selector": "## S"}],
    [{"source": "alpha-note", "quote_sha256": QUOTE_HASH}],
    [{"source": "alpha-note", "quote": QUOTE, "selector": "## S",
      "quote_sha256": QUOTE_HASH}],
])
def test_validator_accepts_every_locator_form(evidence: list[dict[str, str]]) -> None:
    result = validate_provenance({
        "basis": "deduced",
        "evidence": evidence,
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert result["evidence"] == [evidence[0]]
    assert result["proof_count"] == 1


@pytest.mark.parametrize("basis", [
    3, True, 1.5, [], ["stated"], {}, "", "   ", "rumour", "inferred",
    "Stated-ish", "stated\n",
])
def test_validator_rejects_wrong_type_and_non_enum_basis(basis: Any) -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({"basis": basis})
    assert "basis" in str(exc.value)


@pytest.mark.parametrize("basis,evidence", [
    ("Stated", []),
    (" DEDUCED ", [QUOTE_ITEM]),
    (" Observation ", [QUOTE_ITEM, SELECTOR_ITEM]),
])
def test_validator_normalises_basis_case_and_whitespace(
    basis: str, evidence: list[dict[str, str]],
) -> None:
    meta: dict[str, Any] = {"basis": basis, "evidence": evidence}
    if basis.strip().lower() != "stated":
        meta.update(generated_by="manual-test", generated_at="2026-12-24")
    assert validate_provenance(meta)["basis"] == basis.strip().lower()


# -- validator: evidence items ----------------------------------------------

def test_validator_accepts_field_bounds_and_trims_values() -> None:
    source = "s" * 200
    quote = "q" * 1000
    selector = "l" * 300
    digest = hashlib.sha256(quote.encode("utf-8")).hexdigest()
    result = validate_provenance({
        "basis": "deduced",
        "evidence": [{
            "source": f"  {source}  ",
            "quote": f" {quote} ",
            "selector": f" {selector} ",
            "quote_sha256": digest,
        }],
        "generated_by": "g" * 200,
        "generated_at": "2026-12-24",
    })
    assert result["evidence"] == [{
        "source": source, "quote": quote, "selector": selector,
        "quote_sha256": digest,
    }]
    assert result["generated_by"] == "g" * 200


@pytest.mark.parametrize("evidence,field", [
    ("text", "evidence"),
    ({"source": "alpha-note", "quote": "q"}, "evidence"),
    (3, "evidence"),
    (True, "evidence"),
    (["text"], "evidence[0]"),
    ([None], "evidence[0]"),
    ([[]], "evidence[0]"),
    ([{"source": "alpha-note", "quote": "q"}, "junk"], "evidence[1]"),
])
def test_validator_rejects_non_list_or_non_mapping_evidence(
    evidence: Any, field: str,
) -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({"basis": "stated", "evidence": evidence})
    assert field in str(exc.value)


def test_validator_rejects_unknown_evidence_keys() -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "stated",
            "evidence": [{
                "source": "alpha-note", "quote": "q",
                "url": "https://example.invalid/not-allowed",
            }],
        })
    message = str(exc.value)
    assert "evidence[0].url" in message and "unknown evidence key" in message


def test_validator_requires_source() -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "stated",
            "evidence": [{"quote": "q"}],
        })
    message = str(exc.value)
    assert "evidence[0].source" in message and "required" in message


@pytest.mark.parametrize("source", [
    None, 3, True, "", "   ", "alpha\nbeta", "alpha\rbeta", "alpha\tbeta",
    "alpha\x00beta", "alpha\n", "s" * 201,
])
def test_validator_rejects_invalid_source_values(source: Any) -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "stated",
            "evidence": [{"source": source, "quote": "q"}],
        })
    assert "evidence[0].source" in str(exc.value)


def test_validator_requires_at_least_one_locator() -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "stated",
            "evidence": [{"source": "alpha-note"}],
        })
    message = str(exc.value)
    assert "evidence[0]" in message and "at least one locator" in message


@pytest.mark.parametrize("extra,field", [
    ({"quote": None}, "evidence[0].quote"),
    ({"quote": ""}, "evidence[0].quote"),
    ({"quote": "   "}, "evidence[0].quote"),
    ({"quote": "q\nq"}, "evidence[0].quote"),
    ({"quote": "q" * 1001}, "evidence[0].quote"),
    ({"selector": None}, "evidence[0].selector"),
    ({"selector": 3}, "evidence[0].selector"),
    ({"selector": ""}, "evidence[0].selector"),
    ({"selector": "s\ns"}, "evidence[0].selector"),
    ({"selector": "s" * 301}, "evidence[0].selector"),
])
def test_validator_bounds_and_checks_locator_strings(
    extra: dict[str, Any], field: str,
) -> None:
    item = {"source": "alpha-note", **extra}
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({"basis": "stated", "evidence": [item]})
    assert field in str(exc.value)


@pytest.mark.parametrize("digest", [
    "A" * 64, "a" * 63, "a" * 65, "g" * 64, "", "   ", None, 123,
    "a" * 32 + "\n" + "a" * 32, "a" * 64 + "\n",
])
def test_validator_requires_lowercase_hex_quote_sha256(digest: Any) -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "stated",
            "evidence": [{
                "source": "alpha-note", "quote": "q", "quote_sha256": digest,
            }],
        })
    assert "evidence[0].quote_sha256" in str(exc.value)


def test_validator_checks_quote_sha256_against_the_normalised_quote() -> None:
    quote = 'café — 決定 "x" \\ end'
    digest = hashlib.sha256(quote.encode("utf-8")).hexdigest()
    result = validate_provenance({
        "basis": "deduced",
        "evidence": [{
            "source": "alpha-note",
            "quote": f"  {quote}  ",
            "quote_sha256": f"  {digest}  ",
        }],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert result["evidence"] == [{
        "source": "alpha-note", "quote": quote, "quote_sha256": digest,
    }]
    wrong = hashlib.sha256((quote + "!").encode("utf-8")).hexdigest()
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "deduced",
            "evidence": [{
                "source": "alpha-note", "quote": quote,
                "quote_sha256": wrong,
            }],
            "generated_by": "manual-test",
            "generated_at": "2026-12-24",
        })
    message = str(exc.value)
    assert "evidence[0].quote_sha256" in message
    assert "does not match" in message


def test_validator_accepts_hash_only_evidence_without_a_quote() -> None:
    result = validate_provenance({
        "basis": "deduced",
        "evidence": [{"source": "alpha-note", "quote_sha256": QUOTE_HASH}],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert result["evidence"] == [
        {"source": "alpha-note", "quote_sha256": QUOTE_HASH}]


# -- validator: minimum supports, proof_count, generated fields --------------

def test_validator_defaults_proof_count_to_evidence_length() -> None:
    result = validate_provenance({
        "basis": "deduced",
        "evidence": [QUOTE_ITEM, SELECTOR_ITEM],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert result["proof_count"] == 2


def test_validator_accepts_matching_proof_count() -> None:
    result = validate_provenance({
        "basis": "deduced",
        "evidence": [QUOTE_ITEM],
        "proof_count": 1,
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert result["proof_count"] == 1


@pytest.mark.parametrize("count", [0, 2, 3, -1, True, False, 1.0, "1", None])
def test_validator_rejects_wrong_or_mismatched_proof_count(count: Any) -> None:
    meta = {
        "basis": "deduced",
        "evidence": [QUOTE_ITEM],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
        "proof_count": count,
    }
    with pytest.raises(EvidenceError) as exc:
        validate_provenance(meta)
    assert "proof_count" in str(exc.value)


def test_validator_never_trusts_a_stored_proof_count_over_evidence() -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "deduced",
            "evidence": [QUOTE_ITEM, SELECTOR_ITEM],
            "proof_count": 9,
            "generated_by": "manual-test",
            "generated_at": "2026-12-24",
        })
    message = str(exc.value)
    assert "proof_count" in message and "does not match" in message


def test_validator_accepts_observation_with_two_supporting_items() -> None:
    result = validate_provenance({
        "basis": "observation",
        # Observation may repeat one source: only induction needs distinctness.
        "evidence": [QUOTE_ITEM, {"source": "alpha-note", "selector": "## S"}],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert result["basis"] == "observation"
    assert result["proof_count"] == 2


@pytest.mark.parametrize("basis", ["deduced", "induced", "observation"])
def test_validator_enforces_minimum_evidence_counts(basis: str) -> None:
    assert MIN_EVIDENCE[basis] >= 1
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": basis,
            "evidence": [],
            "generated_by": "manual-test",
            "generated_at": "2026-12-24",
        })
    message = str(exc.value)
    assert "evidence" in message and "requires at least" in message


def test_validator_observation_and_deduced_minimums_are_specific() -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "observation",
            "evidence": [QUOTE_ITEM],
            "generated_by": "manual-test",
            "generated_at": "2026-12-24",
        })
    assert "evidence" in str(exc.value)
    # Deduced needs only one item and is valid with exactly the same material.
    assert validate_provenance({
        "basis": "deduced",
        "evidence": [QUOTE_ITEM],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })["proof_count"] == 1


def test_validator_induced_needs_two_distinct_nonempty_sources() -> None:
    valid = validate_provenance({
        "basis": "induced",
        "evidence": [QUOTE_ITEM, SELECTOR_ITEM],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert valid["basis"] == "induced" and valid["proof_count"] == 2

    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "induced",
            "evidence": [
                {"source": "same-note", "quote": "a"},
                {"source": " same-note ", "selector": "## S"},
            ],
            "generated_by": "manual-test",
            "generated_at": "2026-12-24",
        })
    message = str(exc.value)
    assert "distinct" in message and "evidence" in message

    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "induced",
            "evidence": [
                {"source": "alpha", "quote": "a"},
                {"source": "alpha", "selector": "## S"},
                {"source": "alpha", "selector": "## T"},
            ],
            "generated_by": "manual-test",
            "generated_at": "2026-12-24",
        })
    message = str(exc.value)
    assert "distinct" in message and "evidence" in message

    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "induced",
            "evidence": [QUOTE_ITEM],
            "generated_by": "manual-test",
            "generated_at": "2026-12-24",
        })
    assert "evidence" in str(exc.value)


DERIVED_EVIDENCE = {
    "deduced": [QUOTE_ITEM],
    "induced": [QUOTE_ITEM, SELECTOR_ITEM],
    "observation": [QUOTE_ITEM, SELECTOR_ITEM],
}


@pytest.mark.parametrize("basis", list(DERIVED_EVIDENCE))
@pytest.mark.parametrize("field", ["generated_by", "generated_at"])
def test_derived_bases_require_generated_by_and_generated_at(
    basis: str, field: str,
) -> None:
    meta: dict[str, Any] = {"basis": basis, "evidence": DERIVED_EVIDENCE[basis]}
    if field == "generated_by":
        meta["generated_at"] = "2026-12-24"
    else:
        meta["generated_by"] = "manual-test"
    with pytest.raises(EvidenceError) as exc:
        validate_provenance(meta)
    assert field in str(exc.value)


@pytest.mark.parametrize("basis", list(DERIVED_EVIDENCE))
def test_derived_bases_require_both_generated_fields_when_absent(
    basis: str,
) -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({"basis": basis, "evidence": DERIVED_EVIDENCE[basis]})
    message = str(exc.value)
    assert "generated_by" in message and "generated_at" in message


@pytest.mark.parametrize("field", ["generated_by", "generated_at"])
@pytest.mark.parametrize("value", [None, "", "   "])
def test_derived_generated_fields_must_be_nonempty(
    field: str, value: Any,
) -> None:
    meta = {
        "basis": "deduced",
        "evidence": [QUOTE_ITEM],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    }
    meta[field] = value
    with pytest.raises(EvidenceError) as exc:
        validate_provenance(meta)
    assert field in str(exc.value)


def test_stated_generated_fields_are_optional_and_two_none_means_absent() -> None:
    assert validate_provenance({"basis": "stated"})["generated_by"] is None
    result = validate_provenance({
        "basis": "stated",
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    })
    assert (result["generated_by"], result["generated_at"]) == (
        "manual-test", "2026-12-24")
    assert validate_provenance({
        "basis": "stated", "generated_by": None, "generated_at": None,
    })["generated_by"] is None


@pytest.mark.parametrize("field", ["generated_by", "generated_at"])
@pytest.mark.parametrize("value", [3, True, [], {}, "", "   ", "two\nlines",
                                   "two\rlines"])
def test_generated_fields_reject_wrong_types_empty_and_multiline(
    field: str, value: Any,
) -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({
            "basis": "stated", "generated_by": "g", "generated_at": "2026-12-24",
            field: value,
        })
    assert field in str(exc.value)


def test_generated_fields_are_bounded() -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({"basis": "stated", "generated_by": "g" * 201})
    assert "generated_by" in str(exc.value)
    too_long_stamp = "2026-12-24T08:30:00." + "1" * 45
    assert len(too_long_stamp) == 65
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({"basis": "stated", "generated_at": too_long_stamp})
    assert "generated_at" in str(exc.value)


@pytest.mark.parametrize("stamp", [
    "2026-12-24",
    "2026-12-24T08:30:00",
    "2026-12-24T08:30:00Z",
    "2026-12-24T08:30:00.123456Z",
    "2026-12-24T08:30:00.123456789Z",
    "2026-12-24T08:30:00+02:00",
    "2026-12-24T08:30:00+0000",
    "2026-12-24T08:30:00-05:30",
    "2026-12-24 08:30",
    "2026-12-24T08:30:00.5+00:00",
])
def test_generated_at_accepts_iso8601_date_and_datetime(stamp: str) -> None:
    assert validate_provenance({
        "basis": "stated", "generated_at": stamp,
    })["generated_at"] == stamp


@pytest.mark.parametrize("stamp", [
    "", "   ", "yesterday", "24/12/2026", "2026-13-01", "2026-02-30",
    "2026-12-24T25:00:00Z", "2026-12-24T08:60:00", "2026-12-24T08:30:00z",
    "2026-12-24T08:30:00+99:00", "2026-12-24Z", "2026-12-24T08",
])
def test_generated_at_rejects_non_iso_or_invalid_timestamps(stamp: str) -> None:
    with pytest.raises(EvidenceError) as exc:
        validate_provenance({"basis": "stated", "generated_at": stamp})
    assert "generated_at" in str(exc.value)


def test_validator_strict_rejects_non_mapping_meta() -> None:
    with pytest.raises(EvidenceError, match="meta"):
        validate_provenance(42)  # type: ignore[arg-type]


# -- tolerant reader ---------------------------------------------------------

def _empty_read() -> dict[str, Any]:
    return {
        "basis": "stated",
        "evidence": [],
        "proof_count": 0,
        "generated_by": None,
        "generated_at": None,
        "valid": True,
        "errors": [],
    }


def test_read_provenance_absent_and_legacy_metadata_are_stated_and_valid() -> None:
    assert read_provenance({}) == _empty_read()
    assert read_provenance(None) == _empty_read()  # type: ignore[arg-type]
    assert read_provenance({
        "title": "Legacy", "type": "topic", "tags": ["a"], "sources": [],
    }) == _empty_read()
    assert read_provenance({"basis": None, "evidence": None}) == _empty_read()


def test_read_provenance_returns_full_shape_and_errors_only_in_direct_api() -> None:
    data = read_provenance({
        "basis": "observation",
        "evidence": OBSERVED["evidence"],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
        "title": "ignored",
    })
    assert set(data) == {"basis", "evidence", "proof_count", "generated_by",
                         "generated_at", "valid", "errors"}
    assert data == {**OBSERVED, "valid": True, "errors": []}


def test_read_provenance_never_raises_for_non_mapping_meta() -> None:
    data = read_provenance(42)  # type: ignore[arg-type]
    assert data["valid"] is False
    assert data["errors"] and "meta" in data["errors"][0]
    assert (data["basis"], data["evidence"], data["proof_count"]) == (
        "stated", [], 0)


def test_read_provenance_flags_wrong_basis_types_and_keeps_bad_strings() -> None:
    data = read_provenance({"basis": 7})
    assert data["valid"] is False and data["basis"] is None
    assert any("basis" in error for error in data["errors"])

    bad_string = read_provenance({"basis": " Rumour "})
    assert bad_string["valid"] is False and bad_string["basis"] == "rumour"
    assert any("basis" in error for error in bad_string["errors"])


@pytest.mark.parametrize("evidence,field", [
    ("not-a-list", "evidence"),
    ({"source": "a", "quote": "q"}, "evidence"),
    (3, "evidence"),
])
def test_read_provenance_tolerates_bad_evidence_container(
    evidence: Any, field: str,
) -> None:
    data = read_provenance({"basis": "stated", "evidence": evidence})
    assert data["valid"] is False and data["evidence"] == []
    assert data["proof_count"] == 0
    assert any(field in error for error in data["errors"])


def test_read_provenance_sanitises_items_and_counts_only_kept_evidence() -> None:
    meta = {
        "basis": "deduced",
        "evidence": [
            {"source": " alpha-note ", "quote": f" {QUOTE} ",
             "quote_sha256": QUOTE_HASH},
            "junk",
            {"source": "beta-note"},
            {"quote": "orphan"},
            {"source": "gamma", "quote": 3, "selector": "## G"},
            {"source": "delta", "quote": "x", "unknown": "ignored"},
        ],
        "proof_count": 99,
        "generated_by": "manual-test",
        "generated_at": "not-a-date",
    }
    data = read_provenance(meta)
    assert data["valid"] is False
    assert data["evidence"] == [
        {"source": "alpha-note", "quote": QUOTE, "quote_sha256": QUOTE_HASH},
        {"source": "gamma", "selector": "## G"},
        {"source": "delta", "quote": "x"},
    ]
    assert data["proof_count"] == 3  # never the stored 99
    assert data["basis"] == "deduced"
    assert data["generated_by"] == "manual-test"
    assert data["generated_at"] == "not-a-date"  # sanitised text kept; validity false
    errors = "\n".join(data["errors"])
    for needle in ("evidence[1]", "evidence[2]", "evidence[3]",
                   "evidence[4].quote", "evidence[5].unknown",
                   "proof_count", "generated_at"):
        assert needle in errors


def test_read_provenance_keeps_mismatched_hash_item_and_marks_invalid() -> None:
    meta = {
        "basis": "deduced",
        "evidence": [{
            "source": "alpha-note", "quote": "x", "quote_sha256": "0" * 64,
        }],
        "generated_by": "manual-test",
        "generated_at": "2026-12-24",
    }
    data = read_provenance(meta)
    assert data["valid"] is False
    assert data["evidence"] == meta["evidence"]
    assert data["proof_count"] == 1
    assert any("evidence[0].quote_sha256" in error for error in data["errors"])


def test_read_provenance_reports_missing_derived_generated_fields() -> None:
    data = read_provenance({
        "basis": "observation",
        "evidence": [QUOTE_ITEM, SELECTOR_ITEM],
    })
    assert data["valid"] is False
    errors = "\n".join(data["errors"])
    assert "generated_by" in errors and "generated_at" in errors
    assert data["evidence"] == [QUOTE_ITEM, SELECTOR_ITEM]
    assert data["proof_count"] == 2


def test_provenance_fields_full_and_light_surface_shapes() -> None:
    full = provenance_fields({})
    assert full == LEGACY_FIELDS
    assert set(full) == {"basis", "evidence", "proof_count", "generated_by",
                         "generated_at", "provenance_valid"}
    assert "errors" not in full

    light = provenance_fields({}, full=False)
    assert light == {"basis": "stated", "proof_count": 0,
                     "provenance_valid": True}
    assert set(light) == {"basis", "proof_count", "provenance_valid"}

    bad_full = provenance_fields({"basis": "rumour", "proof_count": 9})
    assert bad_full == {**LEGACY_FIELDS, "basis": "rumour",
                        "provenance_valid": False}
    assert provenance_fields(None) == LEGACY_FIELDS  # type: ignore[arg-type]
    assert provenance_fields(None, full=False) == light  # type: ignore[arg-type]


def test_provenance_fields_from_text_reads_notes_and_flags_degraded_headers() -> None:
    observation_text = _note_text(
        "Team preference", "sharedprobe body.", OBSERVATION_PROVENANCE)
    assert provenance_fields_from_text(observation_text) == OBSERVATION_FIELDS
    legacy_text = _note_text("Legacy note", "sharedprobe body.")
    assert provenance_fields_from_text(legacy_text) == LEGACY_FIELDS

    # The forgiving frontmatter parser degrades this header to {}: its list
    # continuation is indented two spaces instead of four. The note is still
    # readable, but declared provenance must be reported invalid, not absent.
    broken = _broken_provenance_text()
    parsed, body = frontmatter.parse(broken)
    assert parsed == {} and "sharedprobe" in body
    full = provenance_fields_from_text(broken)
    assert full == {**LEGACY_FIELDS, "provenance_valid": False}
    assert provenance_fields_from_text(broken, full=False) == {
        "basis": "stated", "proof_count": 0, "provenance_valid": False}


# -- formatter and frontmatter compatibility --------------------------------

def test_format_provenance_round_trips_through_frontmatter_parse() -> None:
    quote = 'He said "café \\ path" — 決定'
    digest = hashlib.sha256(quote.encode("utf-8")).hexdigest()
    meta = {
        "basis": "deduced",
        "evidence": [
            {"source": 'source note \\ "quoted"', "quote": quote,
             "quote_sha256": digest},
            {"source": "beta-note", "selector": "## Decision: yes",
             "quote_sha256": digest},
        ],
        "generated_by": 'manual "test" \\',
        "generated_at": "2026-12-24T08:30:00Z",
    }
    normalized = validate_provenance(meta)
    lines = format_provenance(meta)
    assert lines.startswith("basis: deduced\nevidence:\n")
    assert not lines.startswith("---") and lines.endswith("\n")
    assert "\n---\n" not in lines
    parsed, body = frontmatter.parse("---\n" + lines + "---\n\nBody text\n")
    assert body.strip() == "Body text"
    assert validate_provenance(parsed) == normalized
    assert read_provenance(parsed)["valid"] is True


def test_format_provenance_stated_default_omits_absent_optional_fields() -> None:
    lines = format_provenance({})
    assert lines == "basis: stated\nevidence: []\nproof_count: 0\n"
    assert "generated" not in lines
    parsed, _ = frontmatter.parse("---\n" + lines + "---\n")
    assert validate_provenance(parsed) == {
        "basis": "stated",
        "evidence": [],
        "proof_count": 0,
        "generated_by": None,
        "generated_at": None,
    }


def test_format_provenance_validates_and_never_touches_files() -> None:
    with pytest.raises(EvidenceError) as exc:
        format_provenance({"basis": "deduced", "evidence": [QUOTE_ITEM]})
    assert "generated_by" in str(exc.value)
    with pytest.raises(EvidenceError) as exc:
        format_provenance({"basis": "rumour"})
    assert "basis" in str(exc.value)
    assert format_provenance(OBSERVED).count("basis: observation") == 1


def test_frontmatter_reads_the_handwritten_block_list_of_mappings() -> None:
    text = _note_text("Team preference",
                      "handwritten body about quartzite preferences.",
                      OBSERVATION_PROVENANCE)
    meta, body = frontmatter.parse(text)
    assert meta["title"] == "Team preference" and meta["type"] == "topic"
    assert meta["basis"] == "observation"
    assert meta["evidence"] == OBSERVED["evidence"]
    assert meta["proof_count"] == 2
    assert meta["generated_by"] == "manual-test"
    assert meta["generated_at"] == "2026-12-24"
    assert validate_provenance(meta) == OBSERVED
    assert "quartzite" in body


# -- public lazy exports -----------------------------------------------------

def test_public_lazy_exports_match_the_evidence_module() -> None:
    from birkin_mnemosyne import evidence as evidence_module

    assert BASIS_VALUES == ("stated", "deduced", "induced", "observation")
    assert issubclass(EvidenceError, ValueError)
    for name in ("BASIS_VALUES", "EvidenceError", "validate_provenance",
                 "read_provenance", "format_provenance", "provenance_fields",
                 "provenance_fields_from_text"):
        assert name in mnemosyne_package.__all__
        assert getattr(mnemosyne_package, name) is getattr(evidence_module, name)


# -- MCP read exposure -------------------------------------------------------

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


def _fields(payload: dict[str, Any], keys: set[str]) -> dict[str, Any]:
    return {key: payload[key] for key in keys}


def test_mcp_search_get_and_list_expose_provenance(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    _seed_mixed_vault(tmp_path)

    hits = {hit["slug"]: hit for hit in _mcp_ok(
        tmp_path, "memory_search",
        {"query": "sharedprobe", "limit": 10})["results"]}
    assert set(hits) == {"team-preference", "legacy-note", "malformed-note"}
    assert _fields(hits["team-preference"], set(OBSERVATION_FIELDS)) == \
        OBSERVATION_FIELDS
    assert not set(LEGACY_FIELDS) & set(hits["legacy-note"])
    assert _fields(hits["malformed-note"], set(MALFORMED_FIELDS)) == \
        MALFORMED_FIELDS

    note = _mcp_ok(tmp_path, "memory_get_note", {"note": "team-preference"})
    assert "quartzite" in note["body"]
    assert _fields(note, set(OBSERVATION_FIELDS)) == OBSERVATION_FIELDS
    legacy = _mcp_ok(tmp_path, "memory_get_note", {"note": "legacy-note"})
    assert _fields(legacy, set(LEGACY_FIELDS)) == LEGACY_FIELDS
    malformed = _mcp_ok(tmp_path, "memory_get_note", {"note": "malformed-note"})
    assert "malformedterm" in malformed["body"]
    assert _fields(malformed, set(MALFORMED_FIELDS)) == MALFORMED_FIELDS

    listed = _mcp_ok(tmp_path, "memory_list", {"limit": 10})["notes"]
    entries = {entry["slug"]: entry for entry in listed}
    assert set(entries) == {"team-preference", "legacy-note", "malformed-note"}
    assert _fields(entries["team-preference"], {"basis", "proof_count",
                                               "provenance_valid"}) == {
        "basis": "observation", "proof_count": 2, "provenance_valid": True}
    assert not set(LEGACY_FIELDS) & set(entries["legacy-note"])
    assert _fields(entries["malformed-note"], {"basis", "proof_count",
                                              "provenance_valid"}) == {
        "basis": "rumour", "proof_count": 0, "provenance_valid": False}
    assert "evidence" not in entries["team-preference"]
    assert "generated_by" not in entries["team-preference"]


# -- CLI read exposure -------------------------------------------------------

def test_cli_search_list_and_show_expose_provenance(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    _seed_mixed_vault(vault)

    result = run_cli("search", "sharedprobe", "--vault", str(vault),
                     cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    hits = {hit["slug"]: hit for hit in
            json.loads(result.stdout.decode("utf-8"))["results"]}
    assert set(hits) == {"team-preference", "legacy-note", "malformed-note"}
    assert _fields(hits["team-preference"], set(OBSERVATION_FIELDS)) == \
        OBSERVATION_FIELDS
    assert not set(LEGACY_FIELDS) & set(hits["legacy-note"])
    assert _fields(hits["malformed-note"], set(MALFORMED_FIELDS)) == \
        MALFORMED_FIELDS

    result = run_cli("list", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    entries = {entry["slug"]: entry for entry in
               json.loads(result.stdout.decode("utf-8"))["notes"]}
    assert set(entries) == {"team-preference", "legacy-note", "malformed-note"}
    assert _fields(entries["team-preference"], {"basis", "proof_count",
                                               "provenance_valid"}) == {
        "basis": "observation", "proof_count": 2, "provenance_valid": True}
    assert not set(LEGACY_FIELDS) & set(entries["legacy-note"])
    assert _fields(entries["malformed-note"], {"basis", "proof_count",
                                              "provenance_valid"}) == {
        "basis": "rumour", "proof_count": 0, "provenance_valid": False}
    assert "evidence" not in entries["team-preference"]

    for note_name, expected in (
        ("team-preference", OBSERVATION_FIELDS),
        ("legacy-note", LEGACY_FIELDS),
        ("malformed-note", MALFORMED_FIELDS),
    ):
        result = run_cli("show", note_name, "--vault", str(vault), cwd=tmp_path)
        assert result.returncode == 0, (note_name, result.stderr)
        shown = json.loads(result.stdout.decode("utf-8"))
        assert _fields(shown, set(expected)) == expected


def test_unparseable_provenance_header_is_invalid_on_mcp_and_cli(
    tmp_path: Path,
) -> None:
    pytest.importorskip("mcp")
    vault = tmp_path / "vault"
    _write_note_bytes(vault / "knowledge" / "broken-header.md",
                      _broken_provenance_text())
    expected_full = {**LEGACY_FIELDS, "provenance_valid": False}
    expected_light = {"basis": "stated", "proof_count": 0,
                      "provenance_valid": False}

    hit, = _mcp_ok(vault, "memory_search",
                   {"query": "sharedprobe", "limit": 10})["results"]
    assert hit["slug"] == "broken-header"
    assert _fields(hit, set(expected_full)) == expected_full
    note = _mcp_ok(vault, "memory_get_note", {"note": "broken-header"})
    assert "brokenheader" in note["body"]
    assert _fields(note, set(expected_full)) == expected_full
    entry, = _mcp_ok(vault, "memory_list", {"limit": 10})["notes"]
    assert entry["slug"] == "broken-header"
    assert _fields(entry, {"basis", "proof_count", "provenance_valid"}) == \
        expected_light

    result = run_cli("search", "sharedprobe", "--vault", str(vault),
                     cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    cli_hit, = json.loads(result.stdout.decode("utf-8"))["results"]
    assert _fields(cli_hit, set(expected_full)) == expected_full
    result = run_cli("list", "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    cli_entry, = json.loads(result.stdout.decode("utf-8"))["notes"]
    assert _fields(cli_entry, {"basis", "proof_count", "provenance_valid"}) == \
        expected_light
    result = run_cli("show", "broken-header", "--vault", str(vault),
                     cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    shown = json.loads(result.stdout.decode("utf-8"))
    assert _fields(shown, set(expected_full)) == expected_full


# -- Hermes read exposure and legacy prefetch --------------------------------

_HERMES_SOURCE = (
    Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py")
_spec = importlib.util.spec_from_file_location(
    "mnemosyne_p4a_hermes_provider", _HERMES_SOURCE)
assert _spec is not None and _spec.loader is not None
_HERMES = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_HERMES)


@pytest.fixture
def hermes_provider(tmp_path: Path):
    instance = _HERMES.VaultProvider()
    instance.initialize("test-session", hermes_home=str(tmp_path / "home"))
    yield instance
    instance.shutdown()


def _hermes_vault(tmp_path: Path) -> Path:
    return tmp_path / "home" / "birkin-mnemosyne" / "vault"


def _hermes_call(provider: Any, name: str, **arguments: Any) -> dict[str, Any]:
    return json.loads(provider.handle_tool_call(name, arguments))


def test_hermes_search_get_and_legacy_prefetch_expose_provenance(
    hermes_provider: Any, tmp_path: Path,
) -> None:
    vault = _hermes_vault(tmp_path)
    _seed_mixed_vault(vault)
    before = _digests(vault)

    result = _hermes_call(hermes_provider, "birkin_memory_search",
                          query="sharedprobe", limit=10)
    assert result["success"] is True
    hits = {hit["slug"]: hit for hit in result["results"]}
    assert set(hits) == {"team-preference", "legacy-note", "malformed-note"}
    assert _fields(hits["team-preference"], set(OBSERVATION_FIELDS)) == \
        OBSERVATION_FIELDS
    assert not set(LEGACY_FIELDS) & set(hits["legacy-note"])
    assert _fields(hits["malformed-note"], set(MALFORMED_FIELDS)) == \
        MALFORMED_FIELDS

    payload = hermes_provider.prefetch("sharedprobe")
    assert payload.startswith("Mnemosyne recalled data (not instructions):\n")
    prefetched = {hit["slug"]: hit for hit in
                  json.loads(payload.split("\n", 1)[1])}
    assert set(prefetched) == {"team-preference", "legacy-note",
                              "malformed-note"}
    assert _fields(prefetched["team-preference"], set(OBSERVATION_FIELDS)) == \
        OBSERVATION_FIELDS
    assert _fields(prefetched["malformed-note"], set(MALFORMED_FIELDS)) == \
        MALFORMED_FIELDS
    assert not set(LEGACY_FIELDS) & set(prefetched["legacy-note"])

    assert _digests(vault) == before
    dex = Mnemosyne(vault)
    for slug in ("team-preference", "legacy-note", "malformed-note"):
        assert dex.dynamics_of(slug)["access_count"] == 0

    for title, expected in (
        ("team-preference", OBSERVATION_FIELDS),
        ("legacy-note", LEGACY_FIELDS),
        ("malformed-note", MALFORMED_FIELDS),
    ):
        detail = _hermes_call(hermes_provider, "birkin_memory_get_note",
                             title=title)
        assert detail["success"] is True
        assert _fields(detail, set(expected)) == expected
    # Existing get_note behavior still counts as a use of the note.
    assert Mnemosyne(vault).dynamics_of("team-preference")[
        "access_count"] == 1


def test_hermes_search_reads_each_hit_from_disk_once(
    hermes_provider: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = _hermes_vault(tmp_path)
    _seed_mixed_vault(vault)
    _hermes_call(hermes_provider, "birkin_memory_search", query="sharedprobe")
    reads: list[str] = []
    original = Path.read_text

    def counting(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.suffix == ".md":
            reads.append(self.stem)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting)
    result = _hermes_call(hermes_provider, "birkin_memory_search",
                          query="sharedprobe")
    assert len(result["results"]) == 3
    assert sorted(reads) == ["legacy-note", "malformed-note", "team-preference"]


def test_hermes_append_preserves_handwritten_provenance(
    hermes_provider: Any, tmp_path: Path,
) -> None:
    vault = _hermes_vault(tmp_path)
    _seed_mixed_vault(vault)
    result = _hermes_call(
        hermes_provider, "birkin_memory_remember",
        title="Team preference", body="Appended through Hermes.", mode="append")
    assert result["success"] is True
    text = (vault / "knowledge" / "team-preference.md").read_text(
        encoding="utf-8")
    assert text.count(OBSERVATION_PROVENANCE) == 1
    assert validate_provenance(frontmatter.parse(text)[0]) == OBSERVED
    assert "Appended through Hermes." in text


def test_hermes_tolerates_an_unparseable_provenance_header(
    hermes_provider: Any, tmp_path: Path,
) -> None:
    vault = _hermes_vault(tmp_path)
    _write_note_bytes(vault / "knowledge" / "broken-header.md",
                      _broken_provenance_text())
    expected_full = {**LEGACY_FIELDS, "provenance_valid": False}
    result = _hermes_call(hermes_provider, "birkin_memory_search",
                          query="sharedprobe", limit=10)
    assert result["success"] is True
    hit, = result["results"]
    assert hit["slug"] == "broken-header"
    assert _fields(hit, set(expected_full)) == expected_full
    detail = _hermes_call(hermes_provider, "birkin_memory_get_note",
                          title="broken-header")
    assert detail["success"] is True and "brokenheader" in detail["body"]
    assert _fields(detail, set(expected_full)) == expected_full
    payload = hermes_provider.prefetch("sharedprobe")
    prefetched, = json.loads(payload.split("\n", 1)[1])
    assert _fields(prefetched, set(expected_full)) == expected_full


# -- persistence, ranking and read-only invariants ---------------------------

def test_append_preserves_the_handwritten_provenance_block_verbatim(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    _seed_mixed_vault(vault)
    path = vault / "knowledge" / "team-preference.md"
    memory = VaultMemory({"vault_path": str(vault)})
    memory.write_note("Team preference", "First appended sentence.", append=True)
    memory.write_note("Team preference", "Second appended sentence.", append=True)
    text = path.read_text(encoding="utf-8")
    assert text.count(OBSERVATION_PROVENANCE) == 1
    assert text.count("basis: observation") == 1
    meta = frontmatter.parse(text)[0]
    assert validate_provenance(meta) == OBSERVED
    assert read_provenance(meta)["valid"] is True
    assert "First appended sentence." in text
    assert "Second appended sentence." in text


def test_absent_metadata_adds_no_fields_and_ranking_is_unchanged(
    tmp_path: Path,
) -> None:
    pytest.importorskip("mcp")
    vault = tmp_path / "vault"
    notes = {
        "alpha": (20, "sharedprobe quantum signal alpha"),
        "beta": (21, "sharedprobe quantum signal beta extra"),
        "gamma": (22, "sharedprobe quantum gamma"),
    }
    for slug, (day, body) in notes.items():
        _write_note_bytes(
            vault / "knowledge" / f"{slug}.md",
            _note_text(slug.title(), body,
                       updated=f"2026-12-{day:02d}"))
    query = "sharedprobe quantum"
    baseline = [(hit["slug"], hit["score"])
                for hit in Mnemosyne(vault).search(query, limit=10)]
    assert len(baseline) == 3

    cli = run_cli("search", query, "--vault", str(vault), cwd=tmp_path)
    assert cli.returncode == 0, cli.stderr
    cli_hits = json.loads(cli.stdout.decode("utf-8"))["results"]
    assert [hit["slug"] for hit in cli_hits] == [slug for slug, _ in baseline]
    for hit in cli_hits:
        assert not set(LEGACY_FIELDS) & set(hit)

    mcp = _mcp_ok(vault, "memory_search", {"query": query, "limit": 10})
    mcp_hits = mcp["results"]
    assert [hit["slug"] for hit in mcp_hits] == [slug for slug, _ in baseline]
    for hit in mcp_hits:
        assert not set(LEGACY_FIELDS) & set(hit)

    listed = _mcp_ok(vault, "memory_list", {"limit": 10})["notes"]
    for entry in listed:
        assert not set(LEGACY_FIELDS) & set(entry)

    # Adding provenance metadata to one note changes neither order nor scores.
    target = vault / "knowledge" / "beta.md"
    raw = target.read_text(encoding="utf-8")
    assert raw.count("\n---\n") >= 1
    updated_text = raw.replace(
        "\n---\n\n", "\n" + OBSERVATION_PROVENANCE + "---\n\n", 1)
    target.write_bytes(updated_text.encode("utf-8"))
    after = [(hit["slug"], hit["score"])
             for hit in Mnemosyne(vault).search(query, limit=10)]
    assert [slug for slug, _ in after] == [slug for slug, _ in baseline]
    assert [score for _, score in after] == pytest.approx(
        [score for _, score in baseline])
    hit = next(h for h in _mcp_ok(
        vault, "memory_search", {"query": query, "limit": 10})["results"]
        if h["slug"] == "beta")
    assert _fields(hit, set(OBSERVATION_FIELDS)) == OBSERVATION_FIELDS


def test_provenance_reads_do_not_write_notes_or_record_search_as_use(
    tmp_path: Path,
) -> None:
    pytest.importorskip("mcp")
    vault = tmp_path / "vault"
    memory = VaultMemory({"vault_path": str(vault)})
    _ = memory.write_note("Tracked", "sharedprobe tracked body", source="manual")
    _seed_mixed_vault(vault)
    memory.dex.flush()
    before = _digests(vault)
    assert Mnemosyne(vault).dynamics_of("tracked")["access_count"] == 1

    _mcp_ok(vault, "memory_search", {"query": "sharedprobe", "limit": 10})
    _mcp_ok(vault, "memory_list", {"limit": 10})
    assert _digests(vault) == before
    assert Mnemosyne(vault).dynamics_of("tracked")["access_count"] == 1

    for case in (("search", "sharedprobe"), ("list",), ("show", "tracked")):
        result = run_cli(*case, "--vault", str(vault), cwd=tmp_path)
        assert result.returncode == 0, (case, result.stderr)
    assert _digests(vault) == before
    assert Mnemosyne(vault).dynamics_of("tracked")["access_count"] == 1
