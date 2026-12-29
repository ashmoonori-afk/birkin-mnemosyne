"""Zero-model evidence/provenance metadata contract for derived notes.

A memory note may declare **how** its claim came to be known and ground it in
exact evidence from source notes. The vocabulary is deliberately small:

``stated``
    A claim reported as given (the legacy default when a note carries no
    provenance fields at all).
``deduced``
    A conclusion drawn by reasoning from at least one evidence item.
``induced``
    A generalisation drawn from at least two evidence items whose ``source``
    values are at least two distinct notes.
``observation``
    A pattern recorded from repeated observation: at least two evidence items.

The minimum counts are structural, not a semantic truth judgement: induction
and observation need multiple supports, deduction needs one, and a stated claim
needs none. The validator checks shape, bounds, hashes and those minimums; it
never decides whether a quote is accurate, whether its source really supports
the claim, or whether a conclusion is true.

Evidence items name their source as provided (a note key, title, vault-relative
path, or other note identifier chosen by the writer). This phase does not
resolve ``source`` to a note, verify the quoted text against it, or generate
provenance: those are deferred to the generator/write phase. No model, no
network and no new dependency are involved.

Public API
----------
``BASIS_VALUES`` / ``MIN_EVIDENCE`` / ``MIN_INDUCED_SOURCES``
    The vocabulary and deterministic minimums.
``validate_provenance(meta)``
    Strict normaliser; raises :class:`EvidenceError` naming each bad field.
``read_provenance(meta)``
    Tolerant reader for existing, legacy and malformed notes; never raises.
``format_provenance(data)``
    Pure renderer of frontmatter field lines the repository's own
    :func:`birkin_mnemosyne.frontmatter.parse` can read back.
``provenance_fields(meta, full=True)``
    Flat surface payload used by MCP, Hermes and the CLI.
``provenance_fields_from_text(text, full=True)``
    The same flat payload from a note's full Markdown text; a header that
    declares provenance keys but cannot be parsed is reported invalid rather
    than mistaken for absent metadata.
``declared_provenance_fields(text, full=True)``
    That payload for search hits and list entries: empty when the note's
    header declares no provenance key.

Frontmatter shape
-----------------
``frontmatter.parse`` reads a block list of mappings when the list item's first
key sits at two spaces after the ``evidence:`` key and the item's remaining
keys sit at four spaces::

    basis: observation
    evidence:
      - source: "alpha-note"
        quote: "exact sentence"
      - source: "beta-note"
        selector: "## Decision"
        quote_sha256: "<64 lowercase hex chars>"
    proof_count: 2
    generated_by: "manual-test"
    generated_at: "2026-12-24"

Each present string is trimmed; strings must be single-line (no control
characters or line separators). ``source`` is at most 200 characters,
``quote`` at most 1000, ``selector`` at most 300, ``generated_by`` at most 200
and ``generated_at`` at most 64. ``quote_sha256`` must be 64 lowercase
hexadecimal characters; when ``quote`` is also present it must equal the
SHA-256 of the normalised (trimmed) quote encoded as UTF-8. ``generated_at``
must be an ISO-8601 date or datetime; a trailing ``Z`` is accepted and the
string is stored as given (trimmed). ``proof_count`` is always reported as the
number of accepted evidence items: a stored count that disagrees is an error,
never trusted over the evidence.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

BASIS_VALUES = ("stated", "deduced", "induced", "observation")
MIN_EVIDENCE: dict[str, int] = {
    "stated": 0,
    "deduced": 1,
    "induced": 2,
    "observation": 2,
}
MIN_INDUCED_SOURCES = 2

EVIDENCE_ITEM_KEYS = ("source", "quote", "quote_sha256", "selector")
_LOCATOR_KEYS = ("quote", "quote_sha256", "selector")

MAX_SOURCE_CHARS = 200
MAX_QUOTE_CHARS = 1000
MAX_SELECTOR_CHARS = 300
MAX_GENERATED_BY_CHARS = 200
MAX_GENERATED_AT_CHARS = 64

_HEX64_RE = re.compile(r"[0-9a-f]{64}")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_DATETIME_RE = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2})[T ](?P<hour>\d{2}):(?P<minute>\d{2})"
    r"(?::(?P<second>\d{2})(?:\.(?P<fraction>\d+))?)?"
    r"(?P<zone>Z|[+-]\d{2}:?\d{2})?"
)

_FULL_FIELDS = ("basis", "evidence", "proof_count", "generated_by", "generated_at")
_LIGHT_FIELDS = ("basis", "proof_count")
_PROVENANCE_KEY_RE = re.compile(
    r"^(?:basis|evidence|proof_count|generated_by|generated_at)[ \t]*:",
    re.MULTILINE,
)


class EvidenceError(ValueError):
    """Raised by :func:`validate_provenance` for metadata outside the contract."""


def _has_control(value: str) -> bool:
    """True for C0/C1 control characters and Unicode line/paragraph separators."""
    for ch in value:
        code = ord(ch)
        if code < 0x20 or 0x7F <= code <= 0x9F or ch in "\u2028\u2029":
            return True
    return False


def _single_line(value: object, field: str, max_len: int,
                 errors: list[str]) -> str | None:
    """Trimmed single-line string within ``max_len``, or None with a recorded error."""
    if not isinstance(value, str):
        errors.append(f"{field}: must be a non-empty single-line string")
        return None
    if _has_control(value):
        errors.append(f"{field}: must be a single line without control characters")
        return None
    text = value.strip()
    if not text:
        errors.append(f"{field}: must not be empty")
        return None
    if len(text) > max_len:
        errors.append(f"{field}: must be at most {max_len} characters")
        return None
    return text


def _clean_sha256(value: object, field: str, errors: list[str]) -> str | None:
    if not isinstance(value, str):
        errors.append(f"{field}: must be 64 lowercase hexadecimal characters")
        return None
    if _has_control(value):
        errors.append(f"{field}: must be a single line without control characters")
        return None
    text = value.strip()
    if not text:
        errors.append(f"{field}: must not be empty")
        return None
    if not _HEX64_RE.fullmatch(text):
        errors.append(f"{field}: must be 64 lowercase hexadecimal characters")
        return None
    return text


def _valid_iso8601(value: str) -> bool:
    """Date (YYYY-MM-DD) or datetime in ISO-8601 form; trailing Z allowed.

    The datetime shape is normalised to a fixed six-digit fraction and a
    colon-form UTC offset before parsing, so any fractional precision and a
    trailing ``Z`` are accepted identically on Python 3.10 and newer.
    """
    if _ISO_DATE_RE.fullmatch(value):
        try:
            date.fromisoformat(value)
        except ValueError:
            return False
        return True
    match = _ISO_DATETIME_RE.fullmatch(value)
    if match is None:
        return False
    parts = match.groupdict()
    candidate = f"{parts['date']}T{parts['hour']}:{parts['minute']}"
    if parts["second"] is not None:
        candidate += f":{parts['second']}"
    if parts["fraction"] is not None:
        candidate += "." + (parts["fraction"] + "000000")[:6]
    zone = parts["zone"]
    if zone == "Z":
        candidate += "+00:00"
    elif zone is not None:
        digits = zone[1:].replace(":", "")
        candidate += f"{zone[0]}{digits[:2]}:{digits[2:]}"
    try:
        datetime.fromisoformat(candidate)
    except ValueError:
        return False
    return True


def _clean_generated(value: object, field: str, max_len: int,
                     errors: list[str]) -> str | None:
    """Optional single-line string; None/missing means absent."""
    if value is None:
        return None
    return _single_line(value, field, max_len, errors)


def _evidence_items(raw: object, errors: list[str]) -> list[dict[str, str]]:
    """Validate evidence and return the structurally complete sanitised items."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        errors.append("evidence: must be a list of evidence items")
        return []
    cleaned: list[dict[str, str]] = []
    for index, item in enumerate(raw):
        path = f"evidence[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{path}: must be a mapping")
            continue
        for key in item:
            if not isinstance(key, str) or key not in EVIDENCE_ITEM_KEYS:
                errors.append(
                    f"{path}.{key}: unknown evidence key "
                    f"(allowed: {', '.join(EVIDENCE_ITEM_KEYS)})")
        clean: dict[str, str] = {}
        if "source" not in item:
            errors.append(f"{path}.source: is required")
        else:
            source = _single_line(item["source"], f"{path}.source",
                                  MAX_SOURCE_CHARS, errors)
            if source is not None:
                clean["source"] = source
        if "quote" in item:
            quote = _single_line(item["quote"], f"{path}.quote",
                                 MAX_QUOTE_CHARS, errors)
            if quote is not None:
                clean["quote"] = quote
        if "selector" in item:
            selector = _single_line(item["selector"], f"{path}.selector",
                                    MAX_SELECTOR_CHARS, errors)
            if selector is not None:
                clean["selector"] = selector
        if "quote_sha256" in item:
            digest = _clean_sha256(item["quote_sha256"],
                                   f"{path}.quote_sha256", errors)
            if digest is not None:
                clean["quote_sha256"] = digest
        has_locator = any(key in clean for key in _LOCATOR_KEYS)
        if not has_locator:
            errors.append(
                f"{path}: at least one locator among quote, quote_sha256, "
                "selector is required")
        if ("quote" in clean and "quote_sha256" in clean
                and hashlib.sha256(clean["quote"].encode("utf-8")).hexdigest()
                != clean["quote_sha256"]):
            errors.append(
                f"{path}.quote_sha256: does not match sha256 of quote")
        if "source" in clean and has_locator:
            ordered = {key: clean[key] for key in EVIDENCE_ITEM_KEYS
                       if key in clean}
            cleaned.append(ordered)
    return cleaned


def _inspect(meta: object) -> tuple[dict[str, Any], list[str]]:
    """Validate and normalise one metadata mapping, collecting every problem."""
    errors: list[str] = []
    if not isinstance(meta, Mapping):
        return (_empty_fields(), ["meta: must be a mapping"])
    raw_basis = meta.get("basis")
    basis: str | None
    if raw_basis is None:
        basis = "stated"
    elif not isinstance(raw_basis, str):
        errors.append(
            f"basis: must be a string in {', '.join(BASIS_VALUES)}")
        basis = None
    elif _has_control(raw_basis):
        errors.append("basis: must be a single-line string in "
                      f"{', '.join(BASIS_VALUES)}")
        basis = None
    else:
        candidate = raw_basis.strip().lower()
        if candidate not in BASIS_VALUES:
            errors.append(
                f"basis: must be one of {', '.join(BASIS_VALUES)}; "
                f"got {raw_basis!r}")
            basis = candidate or None
        else:
            basis = candidate

    evidence = _evidence_items(meta.get("evidence"), errors)
    count = len(evidence)

    raw_count = meta.get("proof_count", _MISSING)
    if raw_count is _MISSING:
        pass  # absent: the accepted evidence count is the proof count
    elif type(raw_count) is not int or raw_count < 0:
        errors.append("proof_count: must be a non-negative integer (not bool)")
    elif raw_count != count:
        errors.append(
            f"proof_count: stored value {raw_count} does not match "
            f"{count} evidence item(s)")

    generated_by = _clean_generated(meta.get("generated_by"), "generated_by",
                                    MAX_GENERATED_BY_CHARS, errors)
    generated_at = _clean_generated(meta.get("generated_at"), "generated_at",
                                    MAX_GENERATED_AT_CHARS, errors)
    if generated_at is not None and not _valid_iso8601(generated_at):
        errors.append(
            "generated_at: must be an ISO-8601 date or datetime "
            "(trailing Z accepted)")

    if basis in BASIS_VALUES:
        minimum = MIN_EVIDENCE[basis]
        if count < minimum:
            errors.append(
                f"evidence: basis {basis!r} requires at least {minimum} "
                f"evidence item(s), got {count}")
        if basis == "induced" and count >= minimum:
            sources = {item["source"] for item in evidence}
            if len(sources) < MIN_INDUCED_SOURCES:
                errors.append(
                    "evidence: basis 'induced' requires at least "
                    f"{MIN_INDUCED_SOURCES} distinct non-empty source values")
        if basis != "stated":
            if raw_basis is not None and meta.get("generated_by") is None:
                errors.append(
                    f"generated_by: is required when basis is {basis!r}")
            if raw_basis is not None and meta.get("generated_at") is None:
                errors.append(
                    f"generated_at: is required when basis is {basis!r}")

    return ({
        "basis": basis,
        "evidence": evidence,
        "proof_count": count,
        "generated_by": generated_by,
        "generated_at": generated_at,
    }, errors)


class _Missing:
    pass


_MISSING = _Missing()


def _empty_fields() -> dict[str, Any]:
    return {"basis": "stated", "evidence": [], "proof_count": 0,
            "generated_by": None, "generated_at": None}


def validate_provenance(meta: Mapping[str, Any]) -> dict[str, Any]:
    """Strictly validate and normalise provenance metadata.

    Returns a fresh dict ``{basis, evidence, proof_count, generated_by,
    generated_at}`` without mutating ``meta``. Unknown top-level keys (the
    note's other frontmatter fields) are ignored. Raises :class:`EvidenceError`
    whose message names every failing field when the contract is violated.
    """
    if not isinstance(meta, Mapping):
        raise EvidenceError("meta: must be a mapping")
    fields, errors = _inspect(meta)
    if errors:
        raise EvidenceError("; ".join(errors))
    return fields


def read_provenance(meta: Mapping[str, Any]) -> dict[str, Any]:
    """Tolerant read of provenance metadata; never raises for any input.

    Returns ``{basis, evidence, proof_count, generated_by, generated_at,
    valid, errors}``. Absent metadata (``{}`` or ``None``) reads as
    ``basis="stated"`` with no evidence, ``valid=True`` and no errors.

    When strict validation fails, the non-error fields are returned in their
    best-effort sanitised form, ``valid`` is False and ``errors`` lists every
    problem with the field name. Only single-line strings within bounds are
    kept; evidence mappings are kept only when they still carry a valid
    ``source`` and at least one valid locator; ``proof_count`` is always the
    number of kept evidence items, never the raw stored value.
    """
    if meta is None:
        return {**_empty_fields(), "valid": True, "errors": []}
    try:
        fields, errors = _inspect(meta)
    except Exception as exc:  # defensive: tolerant reads must never fail a note
        fields, errors = _empty_fields(), [
            f"meta: could not be read ({type(exc).__name__})"]
    return {**fields, "valid": not errors, "errors": list(errors)}


def provenance_fields(meta: Mapping[str, Any] | None, *,
                      full: bool = True) -> dict[str, Any]:
    """Flat surface payload for a note's provenance; never raises.

    ``full=True`` returns ``basis``, ``evidence``, ``proof_count``,
    ``generated_by``, ``generated_at`` and ``provenance_valid`` (search hits,
    get-note/show). ``full=False`` returns the lightweight ``basis``,
    ``proof_count`` and ``provenance_valid`` (list entries). Validation error
    strings stay in :func:`read_provenance`.
    """
    data = read_provenance(meta)  # type: ignore[arg-type]
    out: dict[str, Any] = {key: data[key]
                           for key in (_FULL_FIELDS if full else _LIGHT_FIELDS)}
    out["provenance_valid"] = data["valid"]
    return out


def provenance_fields_from_text(text: str, *, full: bool = True) -> dict[str, Any]:
    """Flat surface payload from one note's complete Markdown text; never raises.

    Normally the header parses into metadata and :func:`provenance_fields`
    reads it. If the forgiving frontmatter parser degrades to ``{}`` while the
    header still declares a provenance key (for example a block list at the
    wrong indentation), the note is reported as malformed provenance
    (``provenance_valid`` False) instead of being mistaken for a legacy note
    with absent fields.
    """
    from . import frontmatter

    try:
        meta, _ = frontmatter.parse(text)
        header, _ = frontmatter.split_frontmatter(text)
    except (AttributeError, TypeError, ValueError):
        meta, header = {}, text
    if not meta and header and _PROVENANCE_KEY_RE.search(header):
        return provenance_fields(
            {"basis": "stated", "evidence": "unreadable provenance header"},
            full=full)
    return provenance_fields(meta, full=full)


def declared_provenance_fields(text: str, *, full: bool = True) -> dict[str, Any]:
    """Provenance payload for a search hit or list entry; ``{}`` when absent.

    Hits and entries are paid for in context tokens, so a note whose header
    declares no provenance key adds nothing. Single-note reads use
    :func:`provenance_fields_from_text`, which spells the defaults out.
    """
    from . import frontmatter

    header, _ = frontmatter.split_frontmatter(text)
    if not _PROVENANCE_KEY_RE.search(header):
        return {}
    return provenance_fields_from_text(text, full=full)


def _yaml_str(value: str) -> str:
    """Double-quoted scalar the repository's frontmatter parser round-trips."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def format_provenance(data: Mapping[str, Any]) -> str:
    """Render validated provenance as frontmatter field lines.

    Returns the lines WITHOUT the surrounding ``---`` fences, ending in a
    newline, so a future writer can insert them inside a note header. Invalid
    data raises :class:`EvidenceError` via :func:`validate_provenance`; this
    function performs no file I/O and mutates nothing.
    """
    fields = validate_provenance(data)
    lines = [f"basis: {fields['basis']}"]
    evidence = fields["evidence"]
    if evidence:
        lines.append("evidence:")
        for item in evidence:
            keys = [key for key in ("source", "quote", "selector", "quote_sha256")
                    if key in item]
            lines.append(f"  - {keys[0]}: {_yaml_str(item[keys[0]])}")
            for key in keys[1:]:
                lines.append(f"    {key}: {_yaml_str(item[key])}")
    else:
        lines.append("evidence: []")
    lines.append(f"proof_count: {fields['proof_count']}")
    if fields["generated_by"] is not None:
        lines.append(f"generated_by: {_yaml_str(fields['generated_by'])}")
    if fields["generated_at"] is not None:
        lines.append(f"generated_at: {_yaml_str(fields['generated_at'])}")
    return "\n".join(lines) + "\n"
