"""Deterministic temporal query windows and structured date filters.

This module is deliberately small and stdlib-only. It is **not** natural
language understanding: only the exact English/Italian phrases documented in
the README are recognised, case-insensitively, with word boundaries, relative
to an explicit anchor date (default: the UTC calendar date of ``now``).

Recognised expressions (a query may contain an embedded ``YYYY-MM-DD`` date):

- ISO date ``YYYY-MM-DD`` -> that single day.
- ``today`` / ``oggi`` -> the anchor day.
- ``yesterday`` / ``ieri`` -> the day before the anchor.
- ``this week`` / ``questa settimana`` -> Monday..Sunday of the anchor week.
- ``last week`` / ``settimana scorsa`` -> Monday..Sunday of the previous week.
- ``last N days`` / ``ultimi N giorni``, N in 1..365 -> N calendar days
  ending on the anchor day (inclusive).
- ``this month`` / ``questo mese`` -> the anchor calendar month.
- ``last month`` / ``mese scorso`` -> the previous calendar month.

Weeks start on Monday; months are calendar months. If several expressions
appear, the earliest occurrence in the query wins; ties at the same position
go to the longer phrase and then to the fixed order above. An invalid ISO date
or an out-of-range N is ignored, never invented. With no recognised
expression there is no window and the temporal arm stays inactive. Composite
idioms outside the list are not understood: ``l'altro ieri`` / ``altro ieri``
("the day before yesterday") is deliberately ignored instead of being mapped
to ``yesterday``. A recognised expression whose calendar arithmetic would
leave the supported ``0001-01-01..9999-12-31`` range raises ``ValueError``
with a clear message; it is never wrapped or mapped to a wrong date.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Final

MIN_LAST_DAYS: Final = 1
MAX_LAST_DAYS: Final = 365

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# ISO date or ISO datetime (T or a single space; optional seconds/fraction;
# optional Z or numeric UTC offset). Naive datetimes are interpreted as UTC.
TIME_ANCHOR_PATTERN: Final = (
    r"^\d{4}-\d{2}-\d{2}"
    r"(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})?)?$"
)
_ANCHOR_RE = re.compile(TIME_ANCHOR_PATTERN)
DATE_FILTER_PATTERN: Final = r"^\d{4}-\d{2}-\d{2}$"
_BOUND_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True, slots=True)
class TemporalWindow:
    """Inclusive calendar-date window ``[start, end]``."""

    start: date
    end: date

    def as_dict(self) -> dict[str, str]:
        """JSON-safe explanation: inclusive ISO dates."""
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}


class TemporalWindowError(ValueError):
    """A recognised phrase's inclusive window leaves the supported date range."""


def _strict_date(raw: str) -> date | None:
    if not isinstance(raw, str) or not _DATE_ONLY_RE.fullmatch(raw):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _parse_datetime(raw: str) -> datetime | None:
    """Strict ISO datetime -> UTC-aware datetime, or None when malformed.

    An aware value whose UTC conversion would leave the supported year range
    (e.g. ``0001-01-01T00:00:00+09:00`` or ``9999-12-31T23:59:59-09:00``) is
    treated as unconvertible and returns ``None`` rather than raising
    ``OverflowError``; note dates then behave as missing/malformed."""
    if not isinstance(raw, str) or len(raw) <= 10 or not _ANCHOR_RE.fullmatch(raw):
        return None
    text = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        return dt.astimezone(timezone.utc)
    except OverflowError:
        return None


def note_utc_date(raw: Any) -> date | None:
    """UTC calendar date of a note's ``created``/``updated`` metadata.

    A plain ``YYYY-MM-DD`` keeps that calendar date. An ISO datetime is
    normalised to UTC first; a naive datetime is taken as UTC. Missing,
    empty or malformed values (anything else, including non-strings) return
    ``None`` and never match a date filter or a temporal window.
    """
    if not isinstance(raw, str) or not raw:
        return None
    plain = _strict_date(raw)
    if plain is not None:
        return plain
    dt = _parse_datetime(raw)
    return dt.date() if dt is not None else None


def parse_date_filter(value: Any, name: str) -> date | None:
    """Validate one optional search date filter (strict ``YYYY-MM-DD``).

    ``None`` means no filter. Any non-``str`` value or any malformed/not-real
    date raises ``ValueError`` naming the parameter; the input is never
    coerced or silently broadened.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a YYYY-MM-DD date string or None")
    parsed = _strict_date(value)
    if parsed is None:
        raise ValueError(f"{name} must be a valid YYYY-MM-DD date string")
    return parsed


def parse_time_anchor(value: Any) -> date | None:
    """Validate an optional explicit temporal anchor.

    Accepts ``None``, a :class:`datetime.date` (not a ``bool``), a
    :class:`datetime.datetime`, or an ISO date/datetime string. Date-only
    values keep their calendar date. Aware datetimes are converted to UTC
    before taking the date; naive datetimes (and the ``now`` fallback in
    :func:`anchor_date`) are taken as UTC. Invalid types or strings raise
    ``ValueError``.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        try:
            dt = value if value.tzinfo is not None else value.replace(
                tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).date()
        except OverflowError as exc:
            raise ValueError(
                "time_anchor datetime is outside the supported calendar range"
            ) from exc
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        plain = _strict_date(value)
        if plain is not None:
            return plain
        dt = _parse_datetime(value)
        if dt is not None:
            return dt.date()
        raise ValueError(
            "time_anchor must be an ISO date (YYYY-MM-DD) or ISO datetime "
            "string within the supported calendar range 0001-01-01..9999-12-31")
    raise ValueError(
        "time_anchor must be a date, datetime, ISO date/datetime string or None")


def anchor_date(parsed_anchor: date | None, now: datetime) -> date:
    """Reference date for query-expression parsing: explicit anchor wins,
    otherwise the UTC calendar date of ``now`` (naive ``now`` is taken as UTC)."""
    if parsed_anchor is not None:
        return parsed_anchor
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        return now.astimezone(timezone.utc).date()
    except OverflowError as exc:
        raise ValueError(
            "now datetime is outside the supported calendar range "
            "0001-01-01..9999-12-31") from exc


def validate_temporal_flag(value: Any) -> bool:
    """Strict boolean for the opt-in temporal arm (``bool`` only)."""
    if type(value) is not bool:
        raise ValueError("temporal must be a boolean")
    return value


def validate_filters(
    created_after: Any = None, created_before: Any = None,
    updated_after: Any = None, updated_before: Any = None,
) -> tuple[date | None, date | None, date | None, date | None]:
    """Validate all four structured date filters in a fixed order."""
    return (
        parse_date_filter(created_after, "created_after"),
        parse_date_filter(created_before, "created_before"),
        parse_date_filter(updated_after, "updated_after"),
        parse_date_filter(updated_before, "updated_before"),
    )


def _week_bounds(anchor: date) -> tuple[date, date]:
    monday = anchor - timedelta(days=anchor.weekday())
    return monday, monday + timedelta(days=6)


def _previous_week_bounds(anchor: date) -> tuple[date, date]:
    monday, _ = _week_bounds(anchor)
    start = monday - timedelta(days=7)
    return start, monday - timedelta(days=1)


def _month_bounds(anchor: date) -> tuple[date, date]:
    first = anchor.replace(day=1)
    next_first = (first + timedelta(days=32)).replace(day=1)
    return first, next_first - timedelta(days=1)


def _previous_month_bounds(anchor: date) -> tuple[date, date]:
    first = anchor.replace(day=1)
    last = first - timedelta(days=1)
    return last.replace(day=1), last


# Word boundaries are Unicode-aware (``\w``); the text is NFKC-normalised and
# case-folded before matching, so the patterns are lowercase.
_ISO_RE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")
_TODAY_RE = re.compile(r"(?<!\w)(?:today|oggi)(?!\w)")
_YESTERDAY_RE = re.compile(r"(?<!\w)(?:yesterday|ieri)(?!\w)")
_THIS_WEEK_RE = re.compile(r"(?<!\w)(?:this\s+week|questa\s+settimana)(?!\w)")
_LAST_WEEK_RE = re.compile(r"(?<!\w)(?:last\s+week|settimana\s+scorsa)(?!\w)")
_LAST_DAYS_RE = re.compile(
    r"(?<!\w)(?:last\s+([0-9]+)\s+days|ultimi\s+([0-9]+)\s+giorni)(?!\w)")
_THIS_MONTH_RE = re.compile(r"(?<!\w)(?:this\s+month|questo\s+mese)(?!\w)")
_LAST_MONTH_RE = re.compile(r"(?<!\w)(?:last\s+month|mese\s+scorso)(?!\w)")

_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("iso", _ISO_RE),
    ("today", _TODAY_RE),
    ("yesterday", _YESTERDAY_RE),
    ("this_week", _THIS_WEEK_RE),
    ("last_week", _LAST_WEEK_RE),
    ("last_days", _LAST_DAYS_RE),
    ("this_month", _THIS_MONTH_RE),
    ("last_month", _LAST_MONTH_RE),
)


def _window_for(kind: str, match: re.Match[str], anchor: date) -> TemporalWindow | None:
    if kind == "iso":
        day = _strict_date(match.group(1))
        return TemporalWindow(day, day) if day is not None else None
    if kind == "today":
        return TemporalWindow(anchor, anchor)
    if kind == "yesterday":
        day = anchor - timedelta(days=1)
        return TemporalWindow(day, day)
    if kind == "this_week":
        start, end = _week_bounds(anchor)
        return TemporalWindow(start, end)
    if kind == "last_week":
        start, end = _previous_week_bounds(anchor)
        return TemporalWindow(start, end)
    if kind == "last_days":
        count = int(match.group(1) or match.group(2))
        if not MIN_LAST_DAYS <= count <= MAX_LAST_DAYS:
            return None
        return TemporalWindow(anchor - timedelta(days=count - 1), anchor)
    if kind == "this_month":
        start, end = _month_bounds(anchor)
        return TemporalWindow(start, end)
    if kind == "last_month":
        start, end = _previous_month_bounds(anchor)
        return TemporalWindow(start, end)
    return None


def detect_temporal_window(query: str, anchor: date) -> TemporalWindow | None:
    """Deterministically detect the first supported query expression.

    ``anchor`` is the reference calendar date (already resolved to UTC by the
    caller when it came from a datetime). Returns ``None`` when no supported
    expression is present or every candidate is invalid (e.g. a non-existent
    ISO date or an out-of-range day count).
    """
    if not isinstance(query, str) or not query:
        return None
    text = unicodedata.normalize("NFKC", query).casefold()
    candidates: list[tuple[int, int, int, TemporalWindow]] = []
    for order, (kind, pattern) in enumerate(_PATTERNS):
        for match in pattern.finditer(text):
            if kind == "yesterday" and text[:match.start()].rstrip().endswith(
                    ("l'altro", "l\u2019altro", "altro")):
                # Italian "l'altro ieri"/"altro ieri" is the day BEFORE
                # yesterday: do not map its embedded "ieri" to yesterday.
                continue
            try:
                window = _window_for(kind, match, anchor)
            except OverflowError as exc:
                raise TemporalWindowError(
                    f"temporal window for {match.group(0)!r} anchored at "
                    f"{anchor.isoformat()} is outside the supported calendar "
                    f"range {date.min.isoformat()}..{date.max.isoformat()}") from exc
            if window is None:
                continue
            candidates.append(
                (match.start(), -(match.end() - match.start()), order, window))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return candidates[0][3]


__all__ = [
    "DATE_FILTER_PATTERN",
    "MAX_LAST_DAYS",
    "MIN_LAST_DAYS",
    "TIME_ANCHOR_PATTERN",
    "TemporalWindow",
    "TemporalWindowError",
    "anchor_date",
    "detect_temporal_window",
    "note_utc_date",
    "parse_date_filter",
    "parse_time_anchor",
    "validate_filters",
    "validate_temporal_flag",
]
