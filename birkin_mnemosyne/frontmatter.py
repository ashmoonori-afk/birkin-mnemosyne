"""A small YAML-subset parser for ``SKILL.md`` frontmatter.

We intentionally avoid a PyYAML dependency. This parser handles the subset
used by skill frontmatter:

- ``key: value`` scalars (strings, ints, floats, booleans, null)
- quoted strings (``"..."`` / ``'...'``)
- inline lists ``[a, b, c]``
- nested mappings via indentation (e.g. ``metadata.hermes.tags``)
- block lists (``- item``)

It is forgiving: anything it cannot parse degrades to a raw string rather than
raising.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any


def split_frontmatter(text: str) -> tuple[str, str]:
    """Return (frontmatter_text, body). No frontmatter -> ('', text).

    Only a first line of exactly ``---`` opens a header: ``-----`` or
    ``--- 3 May ---`` is the note's own text. A leading BOM is dropped."""
    text = text.removeprefix("\ufeff")
    if not text.startswith("---"):
        return "", text
    lines = text.splitlines()
    if lines[0].rstrip() != "---":
        return "", text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1:])
    return "", text


def parse(text: str, *, strict: bool = False) -> tuple[dict[str, Any], str]:
    """Parse a full SKILL.md string into (meta, body).

    A header that mixes a list and keys at one level, or is indented past the
    recursion limit, has no reading: it gives no metadata, or a ValueError when ``strict`` (before a rewrite)."""
    fm, body = split_frontmatter(text)
    if not fm:
        return {}, body
    try:
        meta = _parse_block(fm.splitlines(), 0, 0)[0] or {}
    except (AttributeError, TypeError, RecursionError) as exc:
        if strict:
            raise ValueError("the note's header mixes a list and keys or is "
                             "nested too deeply; repair it by hand first") from exc
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return meta, body


# -- internals -------------------------------------------------------------

def _indent(s: str) -> int:
    return len(s) - len(s.lstrip(" "))


def _has_closing_single_quote(s: str, start_idx: int, *, flow: bool) -> bool:
    """Return True if a single quote at ``start_idx`` closes at a token boundary."""
    j = start_idx + 1
    n = len(s)
    while j < n:
        if s[j] == "'":
            if j + 1 < n and s[j + 1] == "'":
                j += 2
                continue
            after = s[j + 1] if j + 1 < n else ""
            if not after or after in " \t" or (not flow and after == ":") or (flow and after in ",]"):
                return True
            return False
        j += 1
    return False


def _unquoted(s: str, *, flow: bool) -> Iterator[tuple[int, str]]:
    """Yield characters outside quoted values. An apostrophe in plain text
    or an unclosed leading apostrophe (e.g. ``'90s``) doesn't start a string."""
    quote, esc, start = "", False, True
    for i, ch in enumerate(s):
        if quote:
            if esc:
                esc = False
            elif (quote == '"' and ch == "\\") or (quote == "'" and s.startswith("''", i)):
                esc = True
            elif ch == quote:
                quote = ""
        elif start and ch == '"':
            quote, start = ch, False
        elif start and ch == "'" and _has_closing_single_quote(s, i, flow=flow):
            quote, start = ch, False
        else:
            if ch not in " \t":
                start = flow and ch in "[,"
            yield i, ch


def _split_commas(s: str, quotes: bool = True) -> list[str]:
    out, depth, start = [], 0, 0
    chars = _unquoted(s, flow=True) if quotes else enumerate(s)
    for i, ch in chars:
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(s[start:i])
            start = i + 1
    out.append(s[start:])
    return [x.strip() for x in out if x.strip()]


_UNESCAPE_RE = re.compile(r'\\([\\"])')
_QUOTED_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
_INT_RE = re.compile(r"-?(?:0|[1-9]\d*)")
_FLOAT_RE = re.compile(r"-?(?:0|[1-9]\d*)\.\d+")
_MAX_LIST_DEPTH = 32   # deeper than any real header; the rest stays text


def _without_comment(s: str, *, flow: bool = False) -> str:
    """Drop a separated YAML comment, keeping quoted hashes and URL fragments."""
    if "#" not in s:
        return s
    flow = flow or s.startswith("[")
    for i, ch in _unquoted(s, flow=flow):
        if ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s


def _flow_depth(s: str, initial: int = 0) -> int:
    if "[" not in s and "]" not in s:
        return initial
    depth = initial
    for _, ch in _unquoted(s, flow=True):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
    return depth


def _flow_depth_state(s: str) -> tuple[int, bool, int]:
    """Return ``(unquoted_delta, ended_in_dquote, fallback_delta)`` for one line."""
    if "[" not in s and "]" not in s and '"' not in s:
        return 0, False, 0
    quote, esc, start = "", False, True
    delta = 0
    unclosed_start = -1
    for i, ch in enumerate(s):
        if quote:
            if esc:
                esc = False
            elif (quote == '"' and ch == "\\") or (quote == "'" and s.startswith("''", i)):
                esc = True
            elif ch == quote:
                quote = ""
                unclosed_start = -1
        elif start and ch == '"':
            quote, start, unclosed_start = ch, False, i
        elif start and ch == "'" and _has_closing_single_quote(s, i, flow=True):
            quote, start = ch, False
        else:
            if ch not in " \t":
                start = ch in "[,"
            if ch == "[":
                delta += 1
            elif ch == "]":
                delta -= 1
    if quote == '"':
        tail = s[unclosed_start:]
        return delta, True, delta + tail.count("[") - tail.count("]")
    return delta, False, delta


def _first_unquoted_colon(s: str) -> int:
    """Index of the first unquoted ``:`` before any inline comment, or -1."""
    if ":" not in s:
        return -1
    for i, ch in _unquoted(s, flow=False):
        if ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return -1
        if ch == ":":
            return i if s[:i].strip() else -1
    return -1


def _find_mapping_colon(s: str) -> int:
    """Index of the first unquoted ``:`` starting a block-list item mapping, or -1."""
    colon = _first_unquoted_colon(s)
    if colon < 0:
        return -1
    after = s[colon + 1:colon + 2]
    return colon if (not after or after in " \t") else -1


def _is_sibling_field(stripped: str) -> bool:
    """True when an indented line is a sibling mapping entry or block list item."""
    if not stripped or stripped.startswith(("#", "]", "[", ",")):
        return False
    if stripped.startswith("- ") or stripped == "-":
        return True
    colon = _first_unquoted_colon(stripped)
    if colon < 0:
        return False
    val = stripped[colon + 1:]
    if val.startswith("//"):
        return False
    val_clean = _without_comment(val.strip(), flow=True)
    if _flow_depth(val_clean) < 0:
        return False
    if val and val[0] not in " \t" and val_clean.endswith(","):
        return False
    return True


def _line_continues_flow(line: str) -> bool:
    """True when a non-blank, non-comment line continues an open flow list."""
    stripped = line.strip()
    if stripped.startswith("]"):
        return True
    if not line[:1].isspace():
        return False
    return not _is_sibling_field(stripped)


def _close_legacy_quoted_list(s: str) -> str | None:
    """Return a legacy backslash-quoted list (without any trailing comment
    after ``]``), or ``None`` if ``s`` is not one."""
    out = s.rstrip()
    pos = out.find("]")
    while pos > 0:
        tail = out[pos + 1:]
        if tail and tail[0] in " \t" and tail.lstrip(" \t").startswith("#"):
            candidate = out[:pos + 1]
            if '\\"' in candidate and _is_legacy_quoted_list(candidate):
                return candidate
        pos = out.find("]", pos + 1)
    if out.endswith("]") and _is_legacy_quoted_list(out):
        return out
    return None


def _close_balanced_flow(s: str, initial_depth: int = 0) -> str | None:
    """Keep a balanced flow list closing on this line, stripping only a
    trailing comment after the closing ``]``."""
    depth = initial_depth
    saw_close = False
    for i, ch in _unquoted(s, flow=True):
        if ch == "#" and (i == 0 or s[i - 1] in " \t"):
            if depth == 0:
                out = s[:i].rstrip()
                return out if saw_close and out.endswith("]") else None
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            saw_close = True
            if depth < 0:
                return None
    out = s.rstrip()
    if depth == 0 and saw_close and out.endswith("]"):
        return out
    if initial_depth == 0 and '"' in s:
        return _close_legacy_quoted_list(s)
    return None


def _strip_inline_comment(raw: str, *, flow: bool = False) -> str:
    """Strip a trailing inline comment while keeping hand-typed scalar hashtags."""
    value = _without_comment(raw, flow=flow)
    if value == raw or re.match(r"#[^\s#]", raw):
        return raw
    return value


def _raw_brackets_closed(s: str) -> bool:
    depth = 0
    for ch in s:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _is_legacy_quoted_list_pass(
    s: str, *, quotes: bool, depth: int = 0
) -> tuple[bool, bool]:
    """Return (is_legacy_quoted, saw_unclosed_nested_list)."""
    if depth >= _MAX_LIST_DEPTH or not (s.startswith("[") and s.endswith("]")):
        return False, False
    inner = s[1:-1].strip()
    if not inner:
        return False, False
    broken_nested = False
    for x in _split_commas(inner, quotes=quotes):
        if x.startswith('"') and not _QUOTED_RE.fullmatch(x):
            return True, broken_nested
        if x.startswith("["):
            if not x.endswith("]"):
                broken_nested = True
            else:
                legacy, sub_broken = _is_legacy_quoted_list_pass(
                    x, quotes=quotes, depth=depth + 1
                )
                if legacy:
                    return True, True
                broken_nested = broken_nested or sub_broken
    return False, broken_nested


def _is_legacy_quoted_list(s: str) -> bool:
    if '"' not in s or not (s.startswith("[") and s.endswith("]")):
        return False
    legacy, broken_nested = _is_legacy_quoted_list_pass(s, quotes=True)
    if legacy:
        return True
    if not broken_nested or '\\"' not in s or not _raw_brackets_closed(s):
        return False
    return _is_legacy_quoted_list_pass(s, quotes=False)[0]


def _read_value(lines: list[str], i: int, value: str) -> tuple[str, int]:
    """Read the value before deciding whether an empty field opens a block."""
    raw = value.strip()
    next_content = -1
    next_is_cont = False

    def has_continuation(from_idx: int) -> bool:
        nonlocal next_content, next_is_cont
        if next_content < from_idx:
            j = from_idx
            while j < len(lines):
                stripped = lines[j].strip()
                if stripped and not stripped.startswith("#"):
                    next_content = j
                    next_is_cont = _line_continues_flow(lines[j])
                    return next_is_cont
                j += 1
            next_content = len(lines)
            next_is_cont = False
        return next_is_cont

    if raw.startswith("["):
        strict = _without_comment(raw, flow=True)
        if strict == raw:
            if '\\"' in raw and "#" in raw:
                legacy = _close_legacy_quoted_list(raw)
                value = legacy if legacy is not None else raw
            else:
                value = raw
        elif _flow_depth(strict) <= 0 or _is_legacy_quoted_list(strict):
            value = strict
        elif not has_continuation(i + 1):
            closed = _close_balanced_flow(raw)
            if closed is not None:
                value = closed
            elif raw.endswith("]"):
                value = raw
            else:
                value = strict
        else:
            value = strict
    else:
        value = _strip_inline_comment(raw)
    i += 1
    if not value.startswith("[") or _is_legacy_quoted_list(value):
        return value, i

    depth, saw_unclosed_dquote, fallback_depth = _flow_depth_state(value)
    if depth <= 0:
        return value, i

    parts = [value]
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if not line[:1].isspace():
            if line.startswith("#"):
                i += 1
                continue
            if not line.startswith("]"):
                break
        elif stripped.startswith("#"):
            if "]" not in stripped:
                i += 1
                continue
        elif _is_sibling_field(stripped):
            break

        clean = _without_comment(stripped, flow=True)
        if clean != stripped and not has_continuation(i + 1):
            closed = _close_balanced_flow(stripped, depth)
            if closed is not None:
                clean = closed
        if clean:
            parts.append(clean)
            d_delta, ended_dq, fb_delta = _flow_depth_state(clean)
            depth += d_delta
            fallback_depth += fb_delta
            if ended_dq:
                saw_unclosed_dquote = True
            if depth <= 0:
                i += 1
                break
            if saw_unclosed_dquote and fallback_depth <= 0 and clean.endswith("]"):
                joined = " ".join(parts).rstrip()
                if _is_legacy_quoted_list(joined):
                    return joined, i + 1
        i += 1
    return " ".join(parts).rstrip(), i


def _parse_value(s: str, depth: int = 0) -> Any:
    s = s.strip()
    if len(s) >= 2 and s[0] in "\"'" and s[-1] == s[0]:
        if s[0] == '"':   # only \\ and \" are escapes; old data has neither
            return _UNESCAPE_RE.sub(r"\1", s[1:-1])
        return s[1:-1].replace("''", "'")
    if depth < _MAX_LIST_DEPTH and s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        items = _split_commas(inner)
        if any(x.startswith('"') and not _QUOTED_RE.fullmatch(x) for x in items):
            # The writer only emits well-formed quoted tokens, so this list
            # predates quoting (e.g. ["D:\dir\", "x"]): split on commas and
            # keep the inner text raw, exactly as before.
            return [x[1:-1] if len(x) >= 2 and x[0] == x[-1] == '"'
                    else _parse_value(x, depth + 1)
                    for x in _split_commas(inner, quotes=False)]
        return [_parse_value(x, depth + 1) for x in items]
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "~", ""):
        return None
    # Strict numerics only: never nan/inf/exponent forms or leading-zero ids.
    if _INT_RE.fullmatch(s):
        try:
            return int(s)
        except ValueError:   # more digits than int() reads
            return s
    if _FLOAT_RE.fullmatch(s):
        return float(s)
    return s


def _parse_block(lines: list[str], i: int, base: int):
    """Parse lines[i:] at indentation >= base into a dict or list.

    Returns (obj, next_index).
    """
    result: Any = None
    while i < len(lines):
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):   # blank or comment
            i += 1
            continue
        ind = _indent(raw)
        if ind < base:
            break
        content = raw.strip()

        if content.startswith("- "):  # block list item
            if result is None:
                result = []
            raw_item = content[2:].strip()
            if not raw_item.startswith("[") and _find_mapping_colon(raw_item) >= 0:
                # Parse "- key: value" as a mapping at the item's actual column.
                col = ind + 2 + len(content[2:]) - len(content[2:].lstrip(" "))
                lines[i] = " " * col + raw_item
                entry, i = _parse_block(lines, i, col)
            else:
                item, i = _read_value(lines, i, raw_item)
                if item:
                    entry = _parse_value(item)
                else:
                    entry, i = _parse_block(lines, i, ind + 1)
                    if entry is None and raw_item.startswith("#"):
                        entry = raw_item
            result.append(entry)
            continue

        # mapping entry
        if result is None:
            result = {}
        colon = _first_unquoted_colon(content)
        if colon >= 0:
            key, val = content[:colon].strip(), content[colon + 1:]
        else:
            key, _, val = content.partition(":")
            key = key.strip()
        val, i = _read_value(lines, i, val)
        if val:
            result[key] = _parse_value(val)
        else:
            end = i
            while end < len(lines) and (
                    not lines[end].strip() or lines[end].lstrip().startswith("#")
                    or _indent(lines[end]) > ind
                    or _indent(lines[end]) == ind and lines[end].lstrip().startswith("- ")):
                end += 1   # a list may sit at the indentation of its key
            sub, _ = _parse_block(lines[i:end], 0, ind)
            result[key] = {} if sub is None else sub
            i = end
    return result, i
