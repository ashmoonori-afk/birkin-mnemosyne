"""First-class supersession state for stale notes (deterministic, stdlib only).

A note is *superseded* when its frontmatter carries a non-empty
``superseded_by`` string: the vault-relative POSIX path of its replacement
(``infrastructure/server-region-update.md``).  Paths are unambiguous even when
titles or slugs collide; the human-readable ``> Superseded by [[Title]]`` line
and the reciprocal ``## Related`` link stay in the body for grep/history, but
they are **not** state.  Legacy text markers written before this metadata
existed are therefore never silently treated as supersession.

``superseded_at`` is a UTC ISO-8601 timestamp (``YYYY-MM-DDTHH:MM:SS+00:00``).
The replacement may additively list the stale vault-relative paths in
``supersedes``.  Metadata is the only state: applying a supersede never moves,
archives or deletes either note.

Writes splice whole header lines before the closing ``---``: every byte outside
the added fields (BOM, line endings, comments, unknown fields, complete body)
is kept.  Notes without frontmatter get a minimal header; unclosed, duplicate
or structurally ambiguous headers are refused before anything is written.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from . import frontmatter, label_frontmatter

SUPERSEDED_BY = "superseded_by"
SUPERSEDED_AT = "superseded_at"
SUPERSEDES = "supersedes"
SUPERSEDED_KEYS = (SUPERSEDED_BY, SUPERSEDED_AT)
KEY_RE = re.compile(rb"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:")
LIST_ITEM_RE = re.compile(rb"^-[ \t]")
_HEADER_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:(.*)$", re.S)
_PATH_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
UNSAFE_PATH_MESSAGE = "unsafe note path: control characters or line breaks"


class SupersessionError(ValueError):
    """A supersede that must be refused without writing either note."""


def validate_reference_path(value: object) -> str:
    """Return a path safe to write as a frontmatter reference, or raise.

    The value written to ``superseded_by`` / ``supersedes`` must be one line:
    a raw CR, LF or other control/line-separator character would break the
    quoted YAML scalar (or the header itself), so it is refused before any
    file is touched.
    """
    if not isinstance(value, str) or not value:
        raise SupersessionError("unsafe note path: empty path")
    if _PATH_CONTROL_RE.search(value):
        raise SupersessionError(UNSAFE_PATH_MESSAGE)
    return value


def freeze_bindings(entries: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """Plan-start reference (slug/key) -> vault-relative POSIX path."""
    return {str(key): str(entry["rel"]) for key, entry in entries.items()}


def _scalar(value: str) -> str:
    """Double-quoted YAML scalar escaping only backslash and double quote."""
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _list(values: list[str]) -> str:
    return "[" + ", ".join(_scalar(value) for value in values) + "]"


def _clean_title(value: object) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).strip()


def utc_stamp(now: datetime | None = None) -> str:
    """UTC ISO-8601 seconds; naive datetimes are taken as UTC."""
    when = now or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


# -- reading state -----------------------------------------------------------

def state_from_meta(meta: Any) -> tuple[str | None, str | None]:
    """``(superseded_by, superseded_at)`` from parsed frontmatter.

    ``None`` means the key is absent.  A present ``superseded_by`` that is not
    a non-empty string yields ``""`` (malformed state: not superseded and not
    absent), so writers can refuse to overwrite it and doctor can report it.
    Only a truthy first value is valid supersession state for recall.
    """
    if not isinstance(meta, dict) or meta.get(SUPERSEDED_BY) is None:
        return None, None
    raw = meta.get(SUPERSEDED_BY)
    value = raw.strip() if isinstance(raw, str) else ""
    at_raw = meta.get(SUPERSEDED_AT)
    at = at_raw.strip() if isinstance(at_raw, str) and at_raw.strip() else None
    return value, at


def state_from_text(text: str) -> tuple[str | None, str | None]:
    try:
        meta, _ = frontmatter.parse(text)
    except (AttributeError, TypeError, ValueError):
        return None, None
    return state_from_meta(meta)


def state_fields_from_meta(meta: Any) -> dict[str, Any]:
    """Always-present single-note fields: status, superseded_by, superseded_at."""
    by, at = state_from_meta(meta)
    if by:
        return {"status": "superseded", "superseded_by": by, "superseded_at": at}
    return {"status": "active", "superseded_by": None, "superseded_at": None}


def state_fields_from_text(text: str) -> dict[str, Any]:
    try:
        meta, _ = frontmatter.parse(text)
    except (AttributeError, TypeError, ValueError):
        meta = {}
    return state_fields_from_meta(meta)


def declared_state_fields(entry: Any) -> dict[str, Any]:
    """Declared-only fields for search hits and list entries: ``{}`` if active."""
    if not isinstance(entry, dict):
        return {}
    by = entry.get(SUPERSEDED_BY)
    if isinstance(by, str) and by:
        return {
            "status": "superseded",
            "superseded_by": by,
            "superseded_at": entry.get(SUPERSEDED_AT) or None,
        }
    return {}


def is_superseded(entry: Any) -> bool:
    return bool(declared_state_fields(entry))


def superseded_by(entry: Any) -> str | None:
    fields = declared_state_fields(entry)
    return fields.get("superseded_by")


# -- header editing ----------------------------------------------------------

def _eol_of(line: bytes) -> bytes:
    if line.endswith(b"\r\n"):
        return b"\r\n"
    return b"\r" if line.endswith(b"\r") else b"\n"


def _dominant_eol(raw: bytes) -> bytes:
    lines = raw.splitlines(keepends=True)
    return _eol_of(lines[0]) if lines else b"\n"


def _validate(raw: bytes, text: str) -> label_frontmatter.HeaderScan:
    """Refuse headers whose rewrite would be a guess; never touch the file."""
    scan = label_frontmatter.inspect(raw)
    if scan.present:
        if not scan.closed:
            raise SupersessionError("malformed frontmatter: unterminated header")
        if scan.duplicate_keys:
            raise SupersessionError("ambiguous frontmatter: duplicate keys")
        if scan.anchor_ambiguous:
            raise SupersessionError("ambiguous frontmatter: YAML anchors/aliases")
        joined = b"".join(scan.lines[1:scan.close_index])
        if label_frontmatter.EXTRA_LINE_BREAK.search(joined):
            raise SupersessionError("malformed frontmatter: unusual line breaks")
        for line in scan.lines[1:scan.close_index]:
            stripped = line.strip()
            if not stripped or stripped.startswith(b"#"):
                continue
            if label_frontmatter.HEADER_KEY.match(line) is not None:
                continue
            if line[:1] in (b" ", b"\t"):
                continue   # nested value / continuation / indented list item
            if stripped.startswith(b"- ") or stripped == b"-":
                continue   # block list item at the key's indentation
            raise SupersessionError(
                "malformed frontmatter: unrecognized header line")
    try:
        frontmatter.parse(text, strict=True)
    except (AttributeError, TypeError, ValueError) as exc:
        raise SupersessionError(f"malformed frontmatter: {exc}") from exc
    return scan


def _insert_fields(raw: bytes, scan: label_frontmatter.HeaderScan,
                   payloads: list[bytes]) -> bytes:
    eol = _dominant_eol(raw)
    body = b"".join(payload + eol for payload in payloads)
    if not scan.present:
        header = b"---" + eol + body + b"---" + eol
        if raw.startswith(label_frontmatter.BOM):
            return label_frontmatter.BOM + header + raw[len(label_frontmatter.BOM):]
        return header + raw
    lines = list(scan.lines)
    return (b"".join(lines[:scan.close_index]) + body
            + b"".join(lines[scan.close_index:]))


def _split_trailing_comment(value: str) -> tuple[str, str]:
    """Split a single-line YAML value from a trailing `` # comment``."""
    quote = ""
    escaped = False
    for i, char in enumerate(value):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\" and quote == '"':
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in "\"'":
            quote = char
        elif char == "#" and (i == 0 or value[i - 1].isspace()):
            cut = i
            while cut > 0 and value[cut - 1] in " \t":
                cut -= 1
            return value[:cut], value[cut:]
    return value, ""


def _key_name(line: bytes) -> str | None:
    matched = KEY_RE.match(line)
    return matched[1].decode("ascii") if matched is not None else None


def _add_supersedes(raw: bytes, scan: label_frontmatter.HeaderScan,
                    stale_rel: str) -> bytes:
    """Add ``stale_rel`` to the replacement's ``supersedes`` list, additively.

    A missing key is inserted.  An existing single-line scalar/inline list is
    merged and rewritten, keeping its trailing comment; multiline or exotic
    forms are left byte-for-byte untouched (the field is optional).
    """
    lines = list(scan.lines)
    key_index: int | None = None
    if scan.present and scan.closed:
        for index in range(1, scan.close_index):
            if _key_name(lines[index]) == SUPERSEDES:
                key_index = index
                break
    payload_key = b"supersedes: " + _list([stale_rel]).encode("utf-8")
    if key_index is None:
        return _insert_fields(raw, scan, [payload_key])

    # Decide whether the field is one line.  Indented lines and margin block
    # list items belong to it; a blank/comment line does not end it by itself.
    multiline = False
    for index in range(key_index + 1, scan.close_index):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith(b"#"):
            continue
        if line[:1] in (b" ", b"\t") or LIST_ITEM_RE.match(line) is not None:
            multiline = True
            break
        break
    if multiline:
        return raw

    text_line = lines[key_index].decode("utf-8")
    bare = text_line.rstrip("\r\n")
    eol = text_line[len(bare):]
    matched = _HEADER_LINE_RE.match(bare)
    if matched is None:
        return raw
    value_part, comment = _split_trailing_comment(matched.group(2))
    value_raw = value_part.strip()
    try:
        existing = (frontmatter._parse_value(value_raw)
                    if value_raw else None)
    except (AttributeError, TypeError, ValueError):
        return raw
    if existing is None or existing == "":
        items: list[str] = []
    elif isinstance(existing, str):
        items = [existing]
    elif isinstance(existing, list) and all(isinstance(item, str) for item in existing):
        items = list(existing)
    else:
        return raw   # exotic supersedes form: leave it untouched
    merged = list(dict.fromkeys([*items, stale_rel]))
    new_line = f"supersedes: {_list(merged)}{comment}".encode("utf-8")
    lines[key_index] = new_line + eol.encode("utf-8")
    return b"".join(lines)


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SupersessionError("note is not valid UTF-8") from exc


def _with_supersede_marker(text: str, replacement_title: str) -> str:
    title = _clean_title(replacement_title)
    line = f"> Superseded by [[{title}]]"
    if line in text:
        return text
    return text.rstrip() + f"\n\n{line}\n"


def _with_related(text: str, stale_title: str) -> str:
    """The same reciprocal Related insertion the curation executor always did."""
    from .identity_reader import parse_sections

    title = _clean_title(stale_title)
    if f"[[{title}]]" in text:
        return text
    related = next((section for section in parse_sections(text)
                    if section.level == 2 and section.heading == "Related"), None)
    if related is not None:
        lines = text.splitlines(keepends=True)
        before = "".join(lines[:related.line_end])
        after = "".join(lines[related.line_end:])
        separator = "" if before.endswith("\n") else "\n"
        return before + separator + f"- [[{title}]]\n\n" + after
    return text.rstrip() + f"\n\n## Related\n- [[{title}]]\n"


def compose_supersede(
    stale_raw: bytes, replacement_raw: bytes, *,
    stale_title: str, replacement_title: str,
    stale_rel: str, replacement_rel: str,
    now: datetime | None = None,
) -> tuple[bytes, bytes]:
    """Return ``(new_stale_bytes, new_replacement_bytes)`` or raise.

    Every check and every byte transformation happen before any file is
    touched.  The caller journals both original images in one transaction.
    """
    stale_rel = validate_reference_path(stale_rel)
    replacement_rel = validate_reference_path(replacement_rel)
    if stale_rel == replacement_rel:
        raise SupersessionError("a note cannot supersede itself")
    stale_text = _decode(stale_raw)
    replacement_text = _decode(replacement_raw)
    stale_scan = _validate(stale_raw, stale_text)
    replacement_scan = _validate(replacement_raw, replacement_text)

    stale_keys = set(stale_scan.header_keys) if stale_scan.present else set()
    if SUPERSEDED_BY in stale_keys:
        raise SupersessionError("note already has superseded_by metadata")
    if SUPERSEDED_AT in stale_keys:
        raise SupersessionError("note already has superseded_at metadata")
    replacement_keys = (set(replacement_scan.header_keys)
                        if replacement_scan.present else set())
    if SUPERSEDED_BY in replacement_keys:
        # Not fatal for the replacement to be stale (chains are allowed), but
        # never overwrite its existing ``superseded_at`` when chaining.  Its
        # own supersede was written earlier, so adding supersedes is fine.
        pass

    stamp = utc_stamp(now)
    stale_fields = [
        f"{SUPERSEDED_BY}: {_scalar(replacement_rel)}".encode("utf-8"),
        f"{SUPERSEDED_AT}: {_scalar(stamp)}".encode("utf-8"),
    ]
    stale_with_fm = _insert_fields(stale_raw, stale_scan, stale_fields)
    new_stale = _with_supersede_marker(
        _decode(stale_with_fm), replacement_title).encode("utf-8")

    replacement_with_fm = _add_supersedes(
        replacement_raw, replacement_scan, stale_rel)
    new_replacement = _with_related(
        _decode(replacement_with_fm), stale_title).encode("utf-8")
    return new_stale, new_replacement


# -- graph / doctor helpers --------------------------------------------------

def cycle_from(start: str, edges: dict[str, str | None]) -> list[str] | None:
    """Follow ``start``'s superseded_by chain; return the cycle it closes.

    Used to validate a proposed ``source -> target`` edge: call with
    ``start=target`` and ``edges`` already containing (or not) the new edge.
    Returns the chain of paths from ``start`` back to ``start`` or None.
    """
    path: list[str] = []
    seen: dict[str, int] = {}
    current: str | None = start
    while current:
        if current in seen:
            return path[seen[current]:] + [current]
        seen[current] = len(path)
        path.append(current)
        current = edges.get(current)
    return None
