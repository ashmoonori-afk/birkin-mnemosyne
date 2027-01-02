"""Deterministic opt-in temporal retrieval arm and structured date filters.

The temporal parser recognises only the documented English/Italian phrases
relative to an explicit anchor (or the UTC date of ``now``); these tests pin
its windows, timezone handling and conservative boundaries. Search tests show
the arm stays off by default, finds temporal-only notes only when requested,
honors labels/zone/archive/expiry/date filters and preserves the exact
full-lexical-cover pin. Surface tests cover MCP, Hermes and CLI validation and
unchanged payloads when the feature is off.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from birkin_mnemosyne import mnemosyne
from birkin_mnemosyne.memory import VaultMemory
from birkin_mnemosyne.temporal import (
    MAX_LAST_DAYS,
    TemporalWindow,
    anchor_date,
    detect_temporal_window,
    note_utc_date,
    parse_date_filter,
    parse_time_anchor,
    validate_filters,
)

ANCHOR = date(2026, 10, 11)          # Sunday: week 2026-10-05..2026-10-11
NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
LAST_WEEK = TemporalWindow(date(2026, 9, 28), date(2026, 10, 4))
TODAY = TemporalWindow(ANCHOR, ANCHOR)


# -- helpers ----------------------------------------------------------------


def write_note(vault: Path, slug: str, body: str, *,
               created: str | None = None,
               updated: str | None = None,
               zone: str | None = None,
               labels: list[str] | None = None,
               expires_at: str | None = None,
               title: str | None = None,
               source: str | None = None,
               superseded_by: str | None = None,
               superseded_at: str | None = None) -> Path:
    header = [f"title: {title or slug}"]
    if created is not None:
        header.append(f"created: {created}")
    if updated is not None:
        header.append(f"updated: {updated}")
    if labels is not None:
        header.append(f"labels: {json.dumps(labels)}")
    if expires_at is not None:
        header.append(f"expires_at: {expires_at}")
    if source is not None:
        header.append(f'sources: ["{source}"]')
    if superseded_by is not None:
        header.append(f"superseded_by: {superseded_by}")
    if superseded_at is not None:
        header.append(f"superseded_at: {superseded_at}")
    parent = vault / zone if zone else vault
    parent.mkdir(parents=True, exist_ok=True)
    path = parent / f"{slug}.md"
    path.write_text("---\n" + "\n".join(header) + "\n---\n\n" + body + "\n",
                    encoding="utf-8")
    return path


def slugs(hits: list[dict[str, Any]]) -> list[str]:
    return [hit["slug"] for hit in hits]


def temporal_window(start: date, end: date) -> TemporalWindow:
    return TemporalWindow(start, end)


def digests(vault: Path) -> dict[str, str]:
    return {path.relative_to(vault).as_posix():
            hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(vault.rglob("*"))
            if path.is_file()
            and (path.suffix == ".md" or path.name == ".mnemosyne-dynamics.json")}


# -- deterministic query-expression parser -----------------------------------


@pytest.mark.parametrize("query, expected", [
    ("today", TODAY),
    ("TODAY", TODAY),
    ("oggi", TODAY),
    ("OGGI", TODAY),
    ("yesterday", temporal_window(date(2026, 10, 10), date(2026, 10, 10))),
    ("IERI", temporal_window(date(2026, 10, 10), date(2026, 10, 10))),
    ("this week", temporal_window(date(2026, 10, 5), date(2026, 10, 11))),
    ("Questa Settimana", temporal_window(date(2026, 10, 5), date(2026, 10, 11))),
    ("last week", LAST_WEEK),
    ("LA SETTIMANA SCORSA", LAST_WEEK),
    ("settimana scorsa", LAST_WEEK),
    ("last 1 days", TODAY),
    ("last 7 days", temporal_window(date(2026, 10, 5), date(2026, 10, 11))),
    ("ultimi 10 giorni", temporal_window(date(2026, 10, 2), date(2026, 10, 11))),
    ("last %d days" % MAX_LAST_DAYS,
     temporal_window(ANCHOR - timedelta(days=MAX_LAST_DAYS - 1), ANCHOR)),
    ("this month", temporal_window(date(2026, 10, 1), date(2026, 10, 31))),
    ("questo mese", temporal_window(date(2026, 10, 1), date(2026, 10, 31))),
    ("last month", temporal_window(date(2026, 9, 1), date(2026, 9, 30))),
    ("mese scorso", temporal_window(date(2026, 9, 1), date(2026, 9, 30))),
    ("notes from 2026-10-03", temporal_window(date(2026, 10, 3), date(2026, 10, 3))),
    ("prefix2026-10-05suffix", temporal_window(date(2026, 10, 5), date(2026, 10, 5))),
])
def test_supported_phrases_and_iso_dates_with_fixed_anchor(query, expected):
    assert detect_temporal_window(query, ANCHOR) == expected


@pytest.mark.parametrize("anchor, query, expected", [
    # Monday start, including a week that crosses a month and a year boundary.
    (date(2026, 3, 23), "this week", temporal_window(date(2026, 3, 23), date(2026, 3, 29))),
    (date(2026, 3, 23), "last week", temporal_window(date(2026, 3, 16), date(2026, 3, 22))),
    (date(2026, 3, 29), "this week", temporal_window(date(2026, 3, 23), date(2026, 3, 29))),
    (date(2026, 3, 29), "questa settimana", temporal_window(date(2026, 3, 23), date(2026, 3, 29))),
    (date(2026, 3, 29), "settimana scorsa", temporal_window(date(2026, 3, 16), date(2026, 3, 22))),
    (date(2026, 1, 1), "this week", temporal_window(date(2025, 12, 29), date(2026, 1, 4))),
    (date(2026, 1, 1), "last week", temporal_window(date(2025, 12, 22), date(2025, 12, 28))),
    (date(2024, 1, 3), "this week", temporal_window(date(2024, 1, 1), date(2024, 1, 7))),
])
def test_calendar_weeks_start_monday_across_edges(anchor, query, expected):
    assert detect_temporal_window(query, anchor) == expected


@pytest.mark.parametrize("anchor, query, expected", [
    # Leap February and a 31-day anchor: calendar months, not fixed offsets.
    (date(2024, 3, 15), "last month", temporal_window(date(2024, 2, 1), date(2024, 2, 29))),
    (date(2024, 3, 31), "mese scorso", temporal_window(date(2024, 2, 1), date(2024, 2, 29))),
    (date(2024, 2, 10), "this month", temporal_window(date(2024, 2, 1), date(2024, 2, 29))),
    (date(2026, 3, 15), "last month", temporal_window(date(2026, 2, 1), date(2026, 2, 28))),
    (date(2026, 3, 31), "last month", temporal_window(date(2026, 2, 1), date(2026, 2, 28))),
    (date(2026, 1, 31), "this month", temporal_window(date(2026, 1, 1), date(2026, 1, 31))),
    (date(2026, 1, 31), "last month", temporal_window(date(2025, 12, 1), date(2025, 12, 31))),
    (date(2024, 1, 15), "last month", temporal_window(date(2023, 12, 1), date(2023, 12, 31))),
    (date(2026, 4, 30), "questo mese", temporal_window(date(2026, 4, 1), date(2026, 4, 30))),
])
def test_calendar_months_handle_leap_years_and_31_day_anchors(anchor, query, expected):
    assert detect_temporal_window(query, anchor) == expected


@pytest.mark.parametrize("query", [
    "last 0 days",
    "ultimi 0 giorni",
    "last 366 days",
    "ultimi 366 giorni",
    "last 999999999999999999999999 days",
    "last -1 days",
    "last 3 day",
    "ultimi 3 giorno",
    "last days",
])
def test_unbounded_or_malformed_day_counts_are_ignored(query):
    assert detect_temporal_window(query, ANCHOR) is None


def test_an_invalid_candidate_does_not_hide_a_later_valid_phrase():
    assert detect_temporal_window("last 0 days today", ANCHOR) == TODAY
    assert detect_temporal_window(
        "bad 2026-02-30 then ieri", ANCHOR
    ) == temporal_window(date(2026, 10, 10), date(2026, 10, 10))


@pytest.mark.parametrize("query", [
    "2026-02-30",
    "2026-13-01",
    "2026-00-10",
    "0000-01-01",
    "todayish",
    "notoday",
    "yesterdayish",
    "last weekly",
    "last weeks",
    "last 7 daysx",
    "ultimi 7 giornix",
    "doggi",
    "oggi_x",
    "resettimana scorsa",
    "questo meseish",
    "last 12 months",
    "in March",
    "a few days ago",
    "l'altro ieri",
])
def test_invalid_dates_and_unknown_wording_never_invent_a_window(query):
    assert detect_temporal_window(query, ANCHOR) is None


def test_earliest_expression_wins_deterministically_at_same_anchor():
    assert detect_temporal_window("last week 2026-10-05", ANCHOR) == LAST_WEEK
    assert detect_temporal_window(
        "2026-10-05 last week", ANCHOR
    ) == temporal_window(date(2026, 10, 5), date(2026, 10, 5))
    assert detect_temporal_window("today yesterday", ANCHOR) == TODAY
    assert detect_temporal_window("yesterday today", ANCHOR) == temporal_window(
        date(2026, 10, 10), date(2026, 10, 10))


def test_anchor_timezone_resolution_is_deterministic_utc():
    # Default anchor: UTC date of now. An aware offset that crosses midnight
    # changes the calendar day; naive values are interpreted as UTC.
    assert anchor_date(None, datetime(
        2025, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-5)))) == date(2026, 1, 1)
    assert anchor_date(None, datetime(
        2026, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))) == date(2025, 12, 31)
    assert anchor_date(None, datetime(2026, 1, 1, 0, 30)) == date(2026, 1, 1)
    assert anchor_date(ANCHOR, NOW) == ANCHOR      # explicit anchor wins over now

    assert parse_time_anchor(None) is None
    assert parse_time_anchor(ANCHOR) == ANCHOR
    assert parse_time_anchor("2026-10-11") == ANCHOR
    assert parse_time_anchor(datetime(
        2025, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-5)))) == date(2026, 1, 1)
    assert parse_time_anchor(datetime(
        2026, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))) == date(2025, 12, 31)
    assert parse_time_anchor(datetime(2026, 1, 1, 0, 30)) == date(2026, 1, 1)
    assert parse_time_anchor("2025-12-31T23:30:00-05:00") == date(2026, 1, 1)
    assert parse_time_anchor("2026-01-01T00:30:00+02:00") == date(2025, 12, 31)
    assert parse_time_anchor("2025-12-31T23:30:00Z") == date(2025, 12, 31)
    assert parse_time_anchor("2025-12-31T23:30:00") == date(2025, 12, 31)
    assert parse_time_anchor("2025-12-31 23:30:00") == date(2025, 12, 31)
    assert detect_temporal_window(
        "today", parse_time_anchor("2025-12-31T23:30:00-05:00") or ANCHOR
    ) == temporal_window(date(2026, 1, 1), date(2026, 1, 1))


@pytest.mark.parametrize("bad", [
    123, True, False, ["2026-10-11"], date,
    "2026-02-30", "2026-13-01", "2026-10-11T25:00:00", "2026-10-11Z",
    "today", "", " 2026-10-11 ", "2026-1-05", "2026-10-11T12:00:00+2:00",
])
def test_invalid_time_anchor_types_and_strings_raise_value_error(bad):
    with pytest.raises(ValueError, match="time_anchor"):
        parse_time_anchor(bad)


def test_note_metadata_utc_date_parsing_and_malformed_values():
    assert note_utc_date("2026-10-11") == date(2026, 10, 11)
    assert note_utc_date("2026-10-11T12:00:00Z") == date(2026, 10, 11)
    assert note_utc_date("2026-10-11T23:30:00-02:00") == date(2026, 10, 12)
    assert note_utc_date("2026-10-11T00:30:00+02:00") == date(2026, 10, 10)
    assert note_utc_date("2026-10-11T23:30:00") == date(2026, 10, 11)
    assert note_utc_date("2026-10-11 23:30:00-05:00") == date(2026, 10, 12)
    for bad in (None, "", 20261011, ["2026-10-11"], "2026-02-30", "2026-13-01",
                "not-a-date", "2026-1-5", "2026-10-11T25:00:00"):
        assert note_utc_date(bad) is None


EXTREME_ANCHOR_STRINGS = (
    "0001-01-01T00:00:00+09:00",
    "9999-12-31T23:59:59-09:00",
)


@pytest.mark.parametrize("raw", EXTREME_ANCHOR_STRINGS)
def test_offset_datetime_at_year_boundary_is_unconvertible_not_overflow(raw):
    # UTC conversion would leave date.min/date.max: note metadata is treated
    # as missing/malformed (None), never an OverflowError.
    assert note_utc_date(raw) is None
    with pytest.raises(ValueError, match="time_anchor") as caught:
        parse_time_anchor(raw)
    assert not isinstance(caught.value, OverflowError)
    # The string itself is structurally valid ISO; only its UTC conversion is
    # outside the supported range.
    assert "supported calendar range" in str(caught.value)


@pytest.mark.parametrize("aware", [
    datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=9))),
    datetime(9999, 12, 31, 23, 59, 59,
             tzinfo=timezone(timedelta(hours=-9))),
])
def test_extreme_aware_datetime_anchor_and_now_raise_value_error(aware):
    with pytest.raises(ValueError, match="time_anchor"):
        parse_time_anchor(aware)
    with pytest.raises(ValueError, match="now datetime"):
        anchor_date(None, aware)


def test_normal_offset_and_naive_datetime_conversions_still_work():
    assert note_utc_date("2026-10-11T23:30:00-02:00") == date(2026, 10, 12)
    assert note_utc_date("2026-10-11T00:30:00+02:00") == date(2026, 10, 10)
    assert note_utc_date("2026-10-11T23:30:00") == date(2026, 10, 11)
    assert parse_time_anchor("2026-10-11T23:30:00-02:00") == date(2026, 10, 12)
    assert parse_time_anchor("2026-10-11T00:30:00+02:00") == date(2026, 10, 10)
    assert anchor_date(
        None, datetime(2026, 10, 11, 23, 30, tzinfo=timezone(timedelta(hours=-2)))
    ) == date(2026, 10, 12)


# -- structured date filters -------------------------------------------------


@pytest.mark.parametrize("name", [
    "created_after", "created_before", "updated_after", "updated_before"])
@pytest.mark.parametrize("bad", [
    True, False, 0, 20261011, 1.5, date(2026, 10, 11), datetime(2026, 10, 11),
    [], {}, "2026-1-01", "2026-01-1", "2026-01-01T00:00:00", "2026-02-30",
    "2026-13-01", "2026-00-10", "", " 2026-01-01", "2026-01-01 ", "2026/01/01",
    "not-a-date", "20261011",
])
def test_date_filters_reject_non_strings_and_malformed_dates(name, bad):
    with pytest.raises(ValueError, match=name):
        parse_date_filter(bad, name)
    kwargs = {name: bad}
    with pytest.raises(ValueError, match=name):
        validate_filters(**kwargs)


def test_date_filters_accept_none_and_inclusive_iso_dates():
    assert parse_date_filter(None, "created_after") is None
    assert validate_filters(None, None, None, None) == (None, None, None, None)
    assert validate_filters("2026-01-01", "2026-01-31", "2024-02-29", "2026-12-31") == (
        date(2026, 1, 1), date(2026, 1, 31), date(2024, 2, 29), date(2026, 12, 31))


def test_invalid_search_options_raise_before_any_refresh_or_lookup(tmp_path, monkeypatch):
    write_note(tmp_path, "note", "alpha body", created="2026-01-01",
               updated="2026-01-01")
    refreshed: list[bool] = []
    original_refresh = mnemosyne.Mnemosyne.refresh

    def recording_refresh(self):
        refreshed.append(True)
        original_refresh(self)

    monkeypatch.setattr(mnemosyne.Mnemosyne, "refresh",
                        recording_refresh)
    dex = mnemosyne.Mnemosyne(tmp_path)
    invalid_calls = [
        {"temporal": "true"}, {"temporal": 1}, {"temporal": None},
        {"time_anchor": "not-a-date"}, {"time_anchor": "2026-02-30"},
        {"time_anchor": True}, {"time_anchor": 20261011},
        {"created_after": "2026-02-30"}, {"created_before": "2026-1-1"},
        {"updated_after": 20260101}, {"updated_before": "2026-01-01T00:00:00"},
        {"created_after": True}, {"updated_before": date(2026, 1, 1)},
        {"temporal": False, "created_after": "bad"},
        {"temporal": True, "time_anchor": "2026-02-30"},
    ]
    for kwargs in invalid_calls:
        with pytest.raises(ValueError):
            dex.search("alpha", **kwargs)
        assert refreshed == [], kwargs
    # Valid options still work after the refusals and trigger the one refresh.
    hits = dex.search("alpha", temporal=True, time_anchor="2026-01-01",
                      created_after="2026-01-01", created_before=None)
    assert refreshed == [True]
    assert slugs(hits) == ["note"]


def test_filters_are_inclusive_and_missing_or_malformed_dates_never_match(tmp_path):
    write_note(tmp_path, "first", "quartz first", created="2026-01-01",
               updated="2026-01-05")
    write_note(tmp_path, "second", "quartz second", created="2026-01-10",
               updated="2026-01-15")
    write_note(tmp_path, "third", "quartz third", created="2026-01-20",
               updated="2026-01-25")
    write_note(tmp_path, "nodates", "quartz nodates")
    write_note(tmp_path, "malformed", "quartz malformed", created="maybe-01",
               updated="2026-02-30")
    write_note(tmp_path, "createdonly", "quartz createdonly",
               created="2026-01-10")
    dex = mnemosyne.Mnemosyne(tmp_path)

    def run(**kwargs):
        return set(slugs(dex.search("quartz", limit=20, now=NOW, **kwargs)))

    assert run() == {"first", "second", "third", "nodates", "malformed", "createdonly"}
    # Inclusive bounds: notes exactly on the bound day are included.
    assert run(created_after="2026-01-10") == {"second", "third", "createdonly"}
    assert run(created_before="2026-01-10") == {"first", "second", "createdonly"}
    assert run(created_after="2026-01-10", created_before="2026-01-10") == {
        "second", "createdonly"}
    assert run(updated_after="2026-01-15") == {"second", "third"}
    assert run(updated_before="2026-01-15") == {"first", "second"}
    assert run(updated_after="2026-01-15", updated_before="2026-01-15") == {"second"}
    # Missing/malformed field never satisfies a requested filter, even when
    # it would pass the other bound; without a filter all notes still return.
    assert run(created_after="2026-01-01", updated_before="2026-01-31") == {
        "first", "second", "third"}
    assert run(created_after="2026-02-01") == set()
    assert run(created_before="2025-12-31") == set()


def test_filters_combine_with_labels_zone_archive_and_expiry(tmp_path):
    write_note(tmp_path, "root-a", "quartz root", created="2026-01-10",
               updated="2026-01-10", labels=["project:alpha"])
    write_note(tmp_path, "root-b", "quartz root", created="2026-01-10",
               updated="2026-01-10", labels=["project:beta"])
    write_note(tmp_path, "work-a", "quartz work", created="2026-01-10",
               updated="2026-01-10", zone="work", labels=["project:alpha"])
    write_note(tmp_path, "archived-a", "quartz archive", created="2026-01-10",
               updated="2026-01-10", zone="_archive", labels=["project:alpha"])
    write_note(tmp_path, "expired-a", "quartz expired", created="2026-01-10",
               updated="2026-01-10", expires_at="2000-01-01",
               labels=["project:alpha"])
    dex = mnemosyne.Mnemosyne(tmp_path)

    def run(**kwargs):
        return set(slugs(dex.search("quartz", limit=20, now=NOW, **kwargs)))

    base = {"created_after": "2026-01-10", "updated_before": "2026-01-10"}
    assert run(**base) == {"root-a", "root-b", "work-a"}
    assert run(**base, labels=["project:alpha"]) == {"root-a", "work-a"}
    assert run(**base, zone="work") == {"work-a"}
    assert run(**base, zone="inbox") == {"root-a", "root-b"}
    assert run(**base, include_archive=True) == {
        "root-a", "root-b", "work-a", "archived-a"}
    assert run(**base, zone="_archive") == {"archived-a"}
    assert run(created_after="2026-02-01", include_archive=True, zone="_archive") == set()
    # Filters alone never bypass expiry.
    assert "expired-a" not in run(include_archive=True)


def test_updated_before_keeps_existing_lexical_scores_ties_and_order(tmp_path):
    for slug, updated in (("m1", "2026-01-10"), ("m2", "2026-01-20"),
                          ("m3", "2026-01-30"), ("m4", "2026-01-05")):
        write_note(tmp_path, slug, "quartz quartz shared", created="2026-01-01",
                   updated=updated)
    dex = mnemosyne.Mnemosyne(tmp_path)
    baseline = dex.search("quartz", limit=10, now=NOW)
    assert slugs(baseline) == ["m3", "m2", "m1", "m4"]
    assert len({hit["score"] for hit in baseline}) == 1       # lexical ties

    filtered = dex.search("quartz", limit=10, now=NOW,
                          updated_before="2026-01-20")
    assert [hit["slug"] for hit in filtered] == ["m2", "m1", "m4"]
    # Deterministic order among eligible notes is the baseline order minus
    # the excluded newer notes, with identical scores/fields (no date boost).
    assert filtered == [hit for hit in baseline if hit["slug"] != "m3"]
    assert all("temporal_rank" not in hit for hit in filtered)


# -- temporal retrieval arm --------------------------------------------------


def test_temporal_arm_finds_a_note_with_no_query_term_only_when_requested(tmp_path):
    write_note(tmp_path, "weekly-archive", "binary routine without query words",
               created="2026-09-30", updated="2026-10-01",
               title="Archive routine")
    dex = mnemosyne.Mnemosyne(tmp_path)
    assert dex.search("last week", now=NOW) == []
    assert dex.search("last week", now=NOW, time_anchor=ANCHOR) == []
    assert dex.search("last week", now=NOW, temporal=False, time_anchor=ANCHOR) == []

    hits = dex.search("last week", now=NOW, temporal=True, time_anchor=ANCHOR)
    assert len(hits) == 1
    hit = hits[0]
    assert hit["slug"] == "weekly-archive"
    assert hit["temporal_rank"] == 1
    assert hit["temporal_date"] == "2026-10-01"       # newest in-window date
    assert hit["temporal_window"] == {"start": "2026-09-28", "end": "2026-10-04"}
    assert hit["score"] == pytest.approx(1.0 / (mnemosyne.RRF_K + 1))
    # The same expression in Italian, anchor as ISO string, gives the same arm.
    italian = dex.search("settimana scorsa", now=NOW, temporal=True,
                         time_anchor="2026-10-11")
    assert slugs(italian) == ["weekly-archive"]
    assert italian[0]["temporal_window"] == hit["temporal_window"]


def test_temporal_anchor_overrides_now_for_phrase_parsing(tmp_path):
    write_note(tmp_path, "september-note", "binary september content",
               created="2026-09-30", updated="2026-09-30")
    dex = mnemosyne.Mnemosyne(tmp_path)
    # now is October 11: "today" is October 11 unless an explicit anchor says
    # September 30. The ranking clock (now) is separate from the anchor.
    assert dex.search("today", now=NOW, temporal=True) == []
    hits = dex.search("today", now=NOW, temporal=True, time_anchor="2026-09-30")
    assert slugs(hits) == ["september-note"]
    assert hits[0]["temporal_window"] == {"start": "2026-09-30", "end": "2026-09-30"}
    assert hits[0]["temporal_date"] == "2026-09-30"
    # Default anchor without an override is now's UTC date.
    same_day = dex.search("today", now=datetime(2026, 9, 30, 23, 30, tzinfo=timezone.utc),
                          temporal=True)
    assert slugs(same_day) == ["september-note"]


def test_temporal_ranking_newest_in_window_date_then_key(tmp_path):
    write_note(tmp_path, "alpha-one", "binary content", created="2026-09-28",
               updated="2026-09-29")
    write_note(tmp_path, "bravo-two", "binary content", created="2026-09-29",
               updated="2026-10-03")
    write_note(tmp_path, "charlie-three", "binary content", created="2026-10-02",
               updated="2026-10-02")
    write_note(tmp_path, "delta-four", "binary content", created="2026-10-02",
               updated="2026-10-02", title="delta-four")
    write_note(tmp_path, "echo-five", "binary content", created="2026-10-01",
               updated="2026-10-20")
    write_note(tmp_path, "foxtrot-out", "binary content", created="2026-10-05",
               updated="2026-10-06")
    dex = mnemosyne.Mnemosyne(tmp_path)
    assert dex.search("last week", now=NOW, time_anchor=ANCHOR) == []
    hits = dex.search("last week", now=NOW, temporal=True,
                      time_anchor=ANCHOR, limit=10)
    assert slugs(hits) == [
        "bravo-two", "charlie-three", "delta-four", "echo-five", "alpha-one"]
    assert [hit["temporal_rank"] for hit in hits] == [1, 2, 3, 4, 5]
    assert [hit["temporal_date"] for hit in hits] == [
        "2026-10-03", "2026-10-02", "2026-10-02", "2026-10-01", "2026-09-29"]
    assert [hit["score"] for hit in hits] == sorted(
        (hit["score"] for hit in hits), reverse=True)
    assert all(hit["temporal_window"] == LAST_WEEK.as_dict() for hit in hits)
    # The note outside the window is never part of the temporal-only result.
    assert "foxtrot-out" not in slugs(hits)


def test_temporal_arm_honors_labels_zone_archive_expiry_and_date_filters(tmp_path):
    common = dict(created="2026-09-30", updated="2026-09-30")
    write_note(tmp_path, "active-plain", "binary plain", labels=["project:alpha"],
               **common)
    write_note(tmp_path, "active-wrong-label", "binary other",
               labels=["project:beta"], **common)
    write_note(tmp_path, "work-note", "binary work", zone="work",
               labels=["project:alpha"], **common)
    write_note(tmp_path, "archived-note", "binary archived", zone="_archive",
               labels=["project:alpha"], **common)
    write_note(tmp_path, "expired-note", "binary expired", expires_at="2000-01-01",
               labels=["project:alpha"], **common)
    write_note(tmp_path, "old-note", "binary old", labels=["project:alpha"],
               created="2026-08-01", updated="2026-08-01")
    dex = mnemosyne.Mnemosyne(tmp_path)

    def run(**kwargs):
        return dex.search("last week", now=NOW, temporal=True,
                          time_anchor=ANCHOR, limit=20, **kwargs)

    baseline = run()
    assert slugs(baseline) == ["active-plain", "active-wrong-label", "work-note"]
    assert [hit["temporal_rank"] for hit in baseline] == [1, 2, 3]

    labeled = run(labels=["project:alpha"])
    assert slugs(labeled) == ["active-plain", "work-note"]
    assert [hit["temporal_rank"] for hit in labeled] == [1, 2]
    assert slugs(run(zone="work")) == ["work-note"]
    assert slugs(run(zone="inbox")) == ["active-plain", "active-wrong-label"]
    with_archive = run(include_archive=True)
    assert slugs(with_archive) == [
        "active-plain", "active-wrong-label", "archived-note", "work-note"]
    assert {hit["slug"]: hit["temporal_rank"] for hit in with_archive}[
        "archived-note"] == 3
    assert slugs(run(zone="_archive")) == ["archived-note"]
    assert all("expired-note" != hit["slug"] for hit in with_archive)
    assert slugs(run(created_after="2026-09-29")) == [
        "active-plain", "active-wrong-label", "work-note"]
    assert run(created_before="2026-09-29") == []
    assert slugs(run(zone="work", labels=["project:alpha"])) == ["work-note"]
    # The temporal arm never becomes a way around zone or label eligibility.
    assert "work-note" not in slugs(run(zone="inbox"))
    assert "active-wrong-label" not in slugs(run(labels=["project:alpha"]))


def test_temporal_arm_fuses_with_semantic_and_keeps_full_cover_pinned(
        tmp_path, monkeypatch):
    # Covering note holds every original query unit (including the phrase
    # word "today") and lies outside the window; the temporal-only note has
    # no query term; the semantic-only note is outside the window too.
    write_note(tmp_path, "covering-doc", "alpha beta today", created="2026-09-01",
               updated="2026-09-01")
    write_note(tmp_path, "temporal-doc", "gamma only", created="2026-10-11",
               updated="2026-10-11")
    write_note(tmp_path, "semantic-doc", "delta only", created="2026-09-02",
               updated="2026-09-02")
    dex = mnemosyne.Mnemosyne(tmp_path, semantic=False)
    # Without any semantic leg the exact cover still stays pinned ahead of a
    # newer temporal-only note.
    bare = dex.search("alpha beta today", now=NOW, temporal=True,
                      time_anchor=ANCHOR, limit=10)
    assert slugs(bare) == ["covering-doc", "temporal-doc"]
    assert bare[0]["score"] > bare[1]["score"]
    monkeypatch.setattr(dex, "_semantic_ranking",
                        lambda query: [("semantic-doc", 0.9)])
    query = "alpha beta today"

    baseline = dex.search(query, now=NOW, temporal=False, time_anchor=ANCHOR,
                          limit=10)
    assert slugs(baseline) == ["covering-doc", "semantic-doc"]
    assert all("temporal_rank" not in hit for hit in baseline)
    # temporal=True with no recognised phrase is the unchanged baseline.
    no_phrase = dex.search("alpha beta", now=NOW, temporal=True,
                           time_anchor=ANCHOR, limit=10)
    assert no_phrase == dex.search("alpha beta", now=NOW, limit=10)

    hits = dex.search(query, now=NOW, temporal=True, time_anchor=ANCHOR, limit=10)
    assert slugs(hits) == ["covering-doc", "temporal-doc", "semantic-doc"]
    covering, temporal, semantic = hits
    assert covering["temporal_rank"] is None and covering["temporal_date"] is None
    assert covering["temporal_window"] == {"start": "2026-10-11", "end": "2026-10-11"}
    assert temporal["temporal_rank"] == 1
    assert temporal["temporal_date"] == "2026-10-11"
    assert semantic["temporal_rank"] is None
    # Covering stays pinned ahead; temporal-only gets an equal-arm RRF vote,
    # semantic-only gets the weighted semantic vote.
    assert covering["score"] > temporal["score"] > semantic["score"]
    assert temporal["score"] == pytest.approx(1.0 / (mnemosyne.RRF_K + 1))
    assert semantic["score"] == pytest.approx(
        mnemosyne.SEM_WEIGHT / (mnemosyne.RRF_K + 1))


def test_temporal_graph_and_semantic_arms_fuse_with_explainability(
        tmp_path, monkeypatch):
    write_note(tmp_path, "covering-doc", "needle today", created="2026-09-01",
               updated="2026-09-01")
    write_note(tmp_path, "seed-doc",
               "needle manual link body [[neighbor-note]] [[graph-only]]",
               created="2026-09-02", updated="2026-09-02")
    write_note(tmp_path, "neighbor-note", "plain neighbor", created="2026-10-11",
               updated="2026-10-11", title="Neighbor note")
    write_note(tmp_path, "graph-only", "plain graph neighbor",
               created="2026-09-03", updated="2026-09-03")
    write_note(tmp_path, "semantic-doc", "plain semantic neighbor",
               created="2026-09-04", updated="2026-09-04")
    dex = mnemosyne.Mnemosyne(tmp_path, semantic=False)
    monkeypatch.setattr(dex, "_semantic_ranking",
                        lambda query: [("semantic-doc", 0.9)])
    hits = dex.search("needle today", now=NOW, limit=20, temporal=True,
                      time_anchor=ANCHOR, graph=True)
    by_slug = {hit["slug"]: hit for hit in hits}
    # Full lexical cover stays pinned first even with graph, semantic and
    # temporal legs all active.
    assert hits[0]["slug"] == "covering-doc"
    assert {"seed-doc", "neighbor-note", "graph-only", "semantic-doc"} <= set(
        by_slug)
    for hit in hits:
        assert "retrieval" in hit
        assert "temporal_window" in hit
        assert hit["temporal_window"] == TODAY.as_dict()
    neighbor = by_slug["neighbor-note"]
    assert neighbor["temporal_rank"] == 1
    assert neighbor["retrieval"]["graph_rank"] is not None
    assert neighbor["retrieval"]["graph_from"] == "seed-doc"
    graph_only = by_slug["graph-only"]
    assert graph_only["temporal_rank"] is None
    assert graph_only["temporal_date"] is None
    assert graph_only["retrieval"]["graph_rank"] is not None
    assert graph_only["retrieval"]["graph_from"] == "seed-doc"
    assert by_slug["seed-doc"]["retrieval"]["lexical_rank"] is not None
    assert by_slug["covering-doc"]["temporal_rank"] is None
    assert by_slug["covering-doc"]["retrieval"]["graph_rank"] is None
    assert by_slug["semantic-doc"]["temporal_rank"] is None
    assert by_slug["semantic-doc"]["retrieval"]["graph_rank"] is None
    # Turning both optional arms off leaves the plain lexical payload only.
    plain = dex.search("needle today", now=NOW, limit=20)
    assert all("retrieval" not in hit and "temporal_rank" not in hit
               for hit in plain)


def test_temporal_arm_does_not_track_access_and_off_payload_is_unchanged(tmp_path):
    vault = tmp_path / "vault"
    write_note(vault, "recent-note", "binary recent terminal body",
               created="2026-09-30", updated="2026-09-30", title="Recent note")
    write_note(vault, "older-note", "binary older terminal body",
               created="2026-08-01", updated="2026-08-01", title="Older note")
    memory = VaultMemory({"vault_path": str(vault)})
    memory.dex.record_access("recent-note", NOW)
    memory.dex.flush()
    before = digests(vault)
    assert ".mnemosyne-dynamics.json" in before

    dex = memory.dex
    baseline = dex.search("binary terminal", now=NOW, limit=10)
    assert {hit["slug"] for hit in baseline} == {"recent-note", "older-note"}
    assert all("temporal_rank" not in hit for hit in baseline)
    explicit_off = dex.search(
        "binary terminal", now=NOW, limit=10, temporal=False,
        time_anchor="2026-10-11", created_after=None, created_before=None,
        updated_after=None, updated_before=None)
    assert explicit_off == baseline
    no_phrase = dex.search("binary terminal", now=NOW, limit=10, temporal=True,
                           time_anchor="2026-10-11")
    assert no_phrase == baseline                        # no window, no arm
    assert all("temporal_rank" not in hit for hit in no_phrase)
    filtered_none = dex.search(
        "binary terminal", now=NOW, limit=10, temporal=False,
        time_anchor=None, created_after=None, created_before=None,
        updated_after=None, updated_before=None)
    assert filtered_none == baseline

    temporal_hits = dex.search("last week", now=NOW, temporal=True,
                               time_anchor=ANCHOR, limit=10)
    assert slugs(temporal_hits) == ["recent-note"]
    assert temporal_hits[0]["temporal_window"] == LAST_WEEK.as_dict()

    vault_baseline = memory.search("binary terminal", limit=10)
    explicit_vault_off = memory.search(
        "binary terminal", limit=10, temporal=False, time_anchor="2026-10-11",
        created_after=None, created_before=None, updated_after=None,
        updated_before=None)
    assert explicit_vault_off == vault_baseline
    assert all("temporal_rank" not in hit for hit in vault_baseline)
    vault_temporal = memory.search("last week", limit=10, temporal=True,
                                   time_anchor="2026-10-11")
    assert [hit["title"] for hit in vault_temporal] == ["recent-note"]
    assert vault_temporal[0]["temporal_rank"] == 1
    assert vault_temporal[0]["temporal_window"] == LAST_WEEK.as_dict()

    # Searches (including the temporal arm and refuses) never record a use or
    # modify a note; the rebuildable index cache is not part of digests().
    assert digests(vault) == before


def test_file_and_sqlite_store_recall_forward_temporal_and_filters(tmp_path):
    from birkin_mnemosyne import (
        FileStore, ReadOnlySqliteStore, Source, SqliteStore, migrate)

    vault = tmp_path / "vault"
    write_note(vault, "recent-note", "binary terminal body", created="2026-09-30",
               updated="2026-09-30", source="https://example.org/recent")
    write_note(vault, "newer-note", "binary terminal newer", created="2026-10-09",
               updated="2026-10-09", source="https://example.org/newer")
    files = FileStore(vault)
    hits = files.recall("last week", temporal=True, time_anchor="2026-10-11")
    assert slugs(hits) == ["recent-note"]
    assert hits[0]["temporal_rank"] == 1
    assert hits[0]["temporal_date"] == "2026-09-30"
    filtered = files.recall("binary terminal", created_after="2026-10-01")
    assert slugs(filtered) == ["newer-note"]
    assert "temporal_rank" not in filtered[0]
    graph_hits = files.recall("binary terminal", graph=True)
    assert slugs(graph_hits) == slugs(files.recall("binary terminal"))
    assert graph_hits and all("retrieval" in hit for hit in graph_hits)

    database = tmp_path / "memory.db"
    report = migrate(
        vault, database, default_source=Source("run-test", "person:test", "scope-test"))
    assert report.refused == ()
    with SqliteStore(database) as store:
        sql_hits = store.recall("last week", temporal=True,
                                time_anchor="2026-10-11")
        assert sql_hits == hits
        assert store.recall("binary terminal", graph=True) == graph_hits
        assert slugs(store.recall("binary terminal", created_after="2026-10-01")) == [
            "newer-note"]
        with pytest.raises(ValueError, match="created_after"):
            store.recall("binary terminal", created_after="2026-02-30")
    with ReadOnlySqliteStore(database) as reader:
        assert reader.recall("last week", temporal=True,
                             time_anchor="2026-10-11") == hits
        assert reader.recall("binary terminal", graph=True) == graph_hits
        assert slugs(reader.recall(
            "binary terminal", updated_after="2026-10-01")) == ["newer-note"]


# -- MCP surface -------------------------------------------------------------


from birkin_mnemosyne.token_budget import (  # noqa: E402
    MAX_RECALL_TOKENS, canonical_json_tokens)


def _mcp_modules():
    pytest.importorskip("mcp")
    from mcp import Client
    from birkin_mnemosyne._mcp_app import create_server
    return Client, create_server


def _mcp_session(vault: Path, steps):
    Client, create_server = _mcp_modules()

    async def run():
        async with Client(create_server(vault)) as client:
            return await steps(client)
    return asyncio.run(run())


def mcp_call(vault: Path, arguments: dict[str, Any]):
    async def steps(client):
        return await client.call_tool("memory_search", arguments)
    return _mcp_session(vault, steps)


def mcp_ok(vault: Path, arguments: dict[str, Any]) -> dict[str, Any]:
    result = mcp_call(vault, arguments)
    assert not result.is_error, result.content
    return result.structured_content


def mcp_search_schema(vault: Path) -> dict[str, Any]:
    async def steps(client):
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        return tools["memory_search"].input_schema
    return _mcp_session(vault, steps)


def test_mcp_search_exposes_temporal_and_filters_with_unchanged_default(tmp_path):
    vault = tmp_path / "vault"
    write_note(vault, "recent-note", "binary terminal mcp body",
               created="2026-09-30", updated="2026-09-30", zone="knowledge")
    schema = mcp_search_schema(vault)
    assert schema["required"] == ["query"]
    temporal_schema = schema["properties"]["temporal"]
    assert temporal_schema["default"] is False
    assert temporal_schema["type"] == "boolean"
    assert isinstance(temporal_schema["description"], str)
    # Pydantic versions may add an optional "title" key to generated schemas.
    assert set(temporal_schema) <= {"default", "description", "type", "title"}
    for name in ("created_after", "created_before", "updated_after", "updated_before"):
        parts = schema["properties"][name]["anyOf"]
        strings = [part for part in parts if part.get("type") == "string"]
        assert len(strings) == 1
        assert strings[0]["pattern"] == r"^\d{4}-\d{2}-\d{2}$"
        assert {"type": "null"} in parts
    anchor_parts = schema["properties"]["time_anchor"]["anyOf"]
    assert any(part.get("type") == "string" and "pattern" in part
               for part in anchor_parts)
    assert {"type": "null"} in anchor_parts

    baseline = mcp_ok(vault, {"query": "binary terminal", "limit": 10})
    assert set(baseline) == {"results"}
    assert slugs(baseline["results"]) == ["recent-note"]
    assert "temporal_rank" not in baseline["results"][0]
    explicit_off = mcp_ok(vault, {
        "query": "binary terminal", "limit": 10, "temporal": False,
        "time_anchor": None, "created_after": None, "created_before": None,
        "updated_after": None, "updated_before": None})
    assert explicit_off == baseline
    no_phrase = mcp_ok(vault, {
        "query": "binary terminal", "limit": 10, "temporal": True,
        "time_anchor": "2026-10-11"})
    assert no_phrase == baseline
    assert all("temporal_rank" not in hit for hit in no_phrase["results"])

    temporal = mcp_ok(vault, {
        "query": "last week", "limit": 10, "temporal": True,
        "time_anchor": "2026-10-11"})
    hit, = temporal["results"]
    assert hit["slug"] == "recent-note"
    assert hit["temporal_rank"] == 1
    assert hit["temporal_date"] == "2026-09-30"
    assert hit["temporal_window"] == {"start": "2026-09-28", "end": "2026-10-04"}
    combined = mcp_ok(vault, {
        "query": "last week", "limit": 10, "temporal": True,
        "time_anchor": "2026-10-11", "graph": True})
    combined_hit, = combined["results"]
    assert combined_hit["temporal_rank"] == 1
    assert "retrieval" in combined_hit
    filtered = mcp_ok(vault, {
        "query": "binary terminal", "limit": 10,
        "created_after": "2026-10-01"})
    assert filtered["results"] == []
    included = mcp_ok(vault, {
        "query": "binary terminal", "limit": 10,
        "created_before": "2026-09-30"})
    assert slugs(included["results"]) == ["recent-note"]
    assert "temporal_rank" not in included["results"][0]

    # P2 token budgets automatically count the complete temporal hit,
    # explainability fields included.
    budgeted = mcp_ok(vault, {
        "query": "last week", "limit": 10, "temporal": True,
        "time_anchor": "2026-10-11", "max_tokens": MAX_RECALL_TOKENS})
    assert budgeted["results"] == temporal["results"]
    assert budgeted["budget"]["used_tokens"] == canonical_json_tokens(hit)
    bare = {key: value for key, value in hit.items()
            if not key.startswith("temporal_")}
    assert canonical_json_tokens(hit) > canonical_json_tokens(bare)
    exact = mcp_ok(vault, {
        "query": "last week", "limit": 10, "temporal": True,
        "time_anchor": "2026-10-11", "max_tokens": canonical_json_tokens(hit)})
    assert exact["results"] == temporal["results"]
    assert exact["budget"]["omitted"] == 0 and exact["budget"]["truncated"] is False


@pytest.mark.parametrize("arguments, field", [
    ({"temporal": "true"}, "temporal"),
    ({"temporal": 1}, "temporal"),
    ({"temporal": None}, "temporal"),
    ({"time_anchor": 20261011}, "time_anchor"),
    ({"time_anchor": True}, "time_anchor"),
    ({"time_anchor": "not-a-date"}, "time_anchor"),
    ({"time_anchor": "2026-02-30"}, "time_anchor"),
    ({"time_anchor": "2026-10-11T25:00:00"}, "time_anchor"),
    ({"created_after": "2026-1-01"}, "created_after"),
    ({"created_before": "2026-02-30"}, "created_before"),
    ({"updated_after": "2026-10-01T00:00:00"}, "updated_after"),
    ({"updated_before": "not-a-date"}, "updated_before"),
    ({"created_after": 20261001}, "created_after"),
    ({"updated_before": True}, "updated_before"),
])
def test_mcp_search_invalid_temporal_and_filter_arguments_are_tool_errors(
        tmp_path, arguments, field):
    vault = tmp_path / "vault"
    write_note(vault, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    result = mcp_call(vault, {"query": "binary", **arguments})
    assert result.is_error
    text = " ".join(content.text for content in result.content
                    if hasattr(content, "text"))
    assert field in text
    # The refused call never broke the vault or broadened later recall.
    assert slugs(mcp_ok(vault, {"query": "binary"})["results"]) == ["note"]


# -- Hermes provider surface -------------------------------------------------


SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "hermes" / "provider.py"
_spec = importlib.util.spec_from_file_location("mnemosyne_hermes_temporal", SOURCE)
assert _spec is not None and _spec.loader is not None
hermes_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hermes_module)


@pytest.fixture
def hermes_provider(tmp_path):
    instance = hermes_module.VaultProvider()
    instance.initialize("temporal-test-session", hermes_home=str(tmp_path))
    yield instance
    instance.shutdown()


def hermes_call(provider, **arguments):
    return json.loads(provider.handle_tool_call("birkin_memory_search", arguments))


def hermes_vault(tmp_path: Path) -> Path:
    return tmp_path / "birkin-mnemosyne" / "vault"


def test_hermes_schema_and_temporal_search_default_payload(tmp_path, hermes_provider):
    vault = hermes_vault(tmp_path)
    write_note(vault, "hermes-recent-note", "binary hermes body",
               created="2026-09-30", updated="2026-09-30",
               zone="knowledge", title="Hermes recent note")
    schemas = {schema["name"]: schema["parameters"]
               for schema in hermes_provider.get_tool_schemas()}
    search = schemas["birkin_memory_search"]
    assert search["additionalProperties"] is False
    assert search["required"] == ["query"]
    assert search["properties"]["temporal"]["type"] == "boolean"
    assert search["properties"]["temporal"]["default"] is False
    for name in ("created_after", "created_before", "updated_after", "updated_before"):
        bound = search["properties"][name]
        assert bound["type"] == ["string", "null"]
        assert bound["pattern"] == r"^\d{4}-\d{2}-\d{2}$"
    anchor = search["properties"]["time_anchor"]
    assert anchor["type"] == ["string", "null"] and "pattern" in anchor

    baseline = hermes_call(hermes_provider, query="binary hermes")
    assert baseline["success"] and len(baseline["results"]) == 1
    assert baseline["results"][0]["title"] == "hermes-recent-note"
    assert "temporal_rank" not in baseline["results"][0]
    explicit_off = hermes_call(
        hermes_provider, query="binary hermes", temporal=False,
        time_anchor=None, created_after=None, created_before=None,
        updated_after=None, updated_before=None)
    assert explicit_off == baseline
    no_phrase = hermes_call(hermes_provider, query="binary hermes",
                            temporal=True, time_anchor="2026-10-11")
    assert no_phrase == baseline
    assert all("temporal_rank" not in hit for hit in no_phrase["results"])

    temporal = hermes_call(
        hermes_provider, query="last week", temporal=True,
        time_anchor="2026-10-11")
    assert temporal["success"]
    hit, = temporal["results"]
    assert hit["title"] == "hermes-recent-note"
    assert hit["temporal_rank"] == 1
    assert hit["temporal_date"] == "2026-09-30"
    assert hit["temporal_window"] == {"start": "2026-09-28", "end": "2026-10-04"}
    assert hermes_call(
        hermes_provider, query="binary hermes", created_after="2026-10-01"
    )["results"] == []
    assert [hit["title"] for hit in hermes_call(
        hermes_provider, query="binary hermes", created_before="2026-09-30"
    )["results"]] == ["hermes-recent-note"]


@pytest.mark.parametrize("arguments, field", [
    ({"temporal": "yes"}, "temporal"),
    ({"temporal": 1}, "temporal"),
    ({"temporal": None}, "temporal"),
    ({"time_anchor": 20261011}, "time_anchor"),
    ({"time_anchor": True}, "time_anchor"),
    ({"time_anchor": "not-a-date"}, "time_anchor"),
    ({"time_anchor": "2026-02-30"}, "time_anchor"),
    ({"time_anchor": "2026-10-11T25:00:00"}, "time_anchor"),
    ({"created_after": "2026-1-01"}, "created_after"),
    ({"created_before": "2026-02-30"}, "created_before"),
    ({"updated_after": "2026-10-01T00:00:00"}, "updated_after"),
    ({"updated_before": "not-a-date"}, "updated_before"),
    ({"created_after": 20261001}, "created_after"),
    ({"updated_before": True}, "updated_before"),
])
def test_hermes_invalid_temporal_and_filter_arguments_error_before_search(
        tmp_path, hermes_provider, arguments, field):
    vault = hermes_vault(tmp_path)
    write_note(vault, "hermes-note", "binary hermes body", created="2026-01-01",
               updated="2026-01-01", zone="knowledge", title="Hermes note")
    result = hermes_call(hermes_provider, query="binary hermes", **arguments)
    assert not result["success"]
    assert str(result["error"]).startswith(f"{field}:")
    assert hermes_call(hermes_provider, query="binary hermes")["results"]


# -- CLI surface -------------------------------------------------------------

from test_cli_vault_resolution import run_cli  # noqa: E402


def test_cli_search_temporal_flags_filters_and_read_only_payload(tmp_path):
    vault = tmp_path / "vault"
    write_note(vault, "note-old", "binary terminal old", created="2026-08-01",
               updated="2026-08-01")
    write_note(vault, "note-recent", "binary terminal recent",
               created="2026-09-30", updated="2026-09-30")
    write_note(vault, "note-new", "binary terminal new", created="2026-10-09",
               updated="2026-10-09")
    memory = VaultMemory({"vault_path": str(vault)})
    memory.dex.record_access("note-recent", NOW)
    memory.dex.flush()
    before = digests(vault)

    baseline = run_cli("search", "binary terminal", "--vault", str(vault),
                       cwd=tmp_path)
    assert baseline.returncode == 0, baseline.stderr
    baseline_payload = json.loads(baseline.stdout)
    assert set(baseline_payload) == {"results"}
    assert {hit["slug"] for hit in baseline_payload["results"]} == {
        "note-old", "note-recent", "note-new"}
    assert all("temporal_rank" not in hit for hit in baseline_payload["results"])
    explicit_off = run_cli(
        "search", "binary terminal", "--temporal", "--anchor", "2026-10-11",
        "--vault", str(vault), cwd=tmp_path)
    assert explicit_off.returncode == 0, explicit_off.stderr
    assert json.loads(explicit_off.stdout) == baseline_payload   # no phrase

    temporal = run_cli(
        "search", "last week", "--temporal", "--anchor", "2026-10-11",
        "--vault", str(vault), cwd=tmp_path)
    assert temporal.returncode == 0, temporal.stderr
    payload = json.loads(temporal.stdout)
    assert set(payload) == {"results"}
    hit, = payload["results"]
    assert hit["slug"] == "note-recent"
    assert hit["temporal_rank"] == 1
    assert hit["temporal_date"] == "2026-09-30"
    assert hit["temporal_window"] == {"start": "2026-09-28", "end": "2026-10-04"}
    alias = run_cli(
        "search", "last week", "--temporal", "--time-anchor", "2026-10-11",
        "--vault", str(vault), cwd=tmp_path)
    assert alias.returncode == 0, alias.stderr
    assert json.loads(alias.stdout) == payload
    with_graph = run_cli(
        "search", "last week", "--temporal", "--anchor", "2026-10-11",
        "--graph", "--vault", str(vault), cwd=tmp_path)
    assert with_graph.returncode == 0, with_graph.stderr
    graph_payload = json.loads(with_graph.stdout)
    assert graph_payload["results"][0]["temporal_rank"] == 1
    assert "retrieval" in graph_payload["results"][0]
    assert json.loads(run_cli(
        "search", "last week", "--anchor", "2026-10-11",
        "--vault", str(vault), cwd=tmp_path).stdout)["results"] == []

    def search(*extra):
        result = run_cli("search", "binary terminal", *extra,
                         "--vault", str(vault), cwd=tmp_path)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)["results"]

    after = search("--created-after", "2026-10-01")
    assert slugs(after) == ["note-new"]
    assert "temporal_rank" not in after[0]
    assert {hit["slug"] for hit in search("--created-before", "2026-09-30")} == {
        "note-old", "note-recent"}
    assert {hit["slug"] for hit in search("--updated-before", "2026-09-30")} == {
        "note-old", "note-recent"}
    assert set(slugs(search("--created-after", "2026-01-01",
                            "--created-before", "2026-09-30",
                            "--updated-after", "2026-09-01"))) == {"note-recent"}
    # Combined with temporal=True and an in-window note.
    combined = run_cli(
        "search", "last week", "--temporal", "--anchor", "2026-10-11",
        "--created-after", "2026-09-30", "--updated-before", "2026-09-30",
        "--vault", str(vault), cwd=tmp_path)
    assert combined.returncode == 0, combined.stderr
    assert slugs(json.loads(combined.stdout)["results"]) == ["note-recent"]
    excluded = run_cli(
        "search", "last week", "--temporal", "--anchor", "2026-10-11",
        "--created-before", "2026-09-29", "--vault", str(vault), cwd=tmp_path)
    assert json.loads(excluded.stdout)["results"] == []
    # CLI reads never change notes or usage state.
    assert digests(vault) == before


@pytest.mark.parametrize("extra", [
    ("--created-after", "2026-02-30"),
    ("--created-before", "2026-1-1"),
    ("--updated-after", "not-a-date"),
    ("--updated-before", "2026-01-01T00:00:00"),
    ("--anchor", "2026-02-30"),
    ("--anchor", "not-a-date"),
    ("--anchor", "2026-10-11T25:00:00"),
    ("--time-anchor", "nope"),
])
def test_cli_invalid_temporal_and_filter_flags_exit_two(tmp_path, extra):
    vault = tmp_path / "vault"
    write_note(vault, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    memory = VaultMemory({"vault_path": str(vault)})
    memory.dex.flush()
    before = digests(vault)
    result = run_cli("search", "binary", *extra, "--vault", str(vault),
                     cwd=tmp_path)
    assert result.returncode == 2
    assert result.stderr
    assert digests(vault) == before


# -- review regressions: cuts happen after eligibility and visibility --------


def test_temporal_only_active_note_is_not_hidden_by_archived_lexical_candidates(
        tmp_path):
    # The maintainer's fixture: one active note dated today (with no query
    # word in its title or body) and 35 archived notes that do contain the
    # word "today". The archived lexical candidates must not take the CAND
    # cut and hide the active note the temporal leg found.
    write_note(tmp_path, "active-note", "binary active note only",
               created="2026-10-11", updated="2026-10-11", title="Active note")
    for i in range(35):
        write_note(tmp_path, f"archived-{i:02d}", "today today today",
                   created="2026-01-01", updated="2026-01-01", zone="_archive")
    dex = mnemosyne.Mnemosyne(tmp_path)

    assert dex.search("today", now=NOW, time_anchor=ANCHOR) == []
    assert dex.search("today", now=NOW, time_anchor=ANCHOR,
                      temporal=False) == []
    hits = dex.search("today", now=NOW, temporal=True, time_anchor=ANCHOR)
    assert slugs(hits) == ["active-note"]
    assert hits[0]["temporal_rank"] == 1
    assert hits[0]["temporal_date"] == "2026-10-11"
    assert hits[0]["temporal_window"] == TODAY.as_dict()
    # The same default temporal request with selected options still finds it.
    assert slugs(dex.search("today", now=NOW, temporal=True,
                            time_anchor=ANCHOR, labels=["project:any"])) == []
    write_note(tmp_path, "active-labelled", "binary labelled note",
               created="2026-10-11", updated="2026-10-11",
               labels=["project:alpha"], title="Active labelled")
    dex.refresh()
    selected = dex.search("today", now=NOW, temporal=True, time_anchor=ANCHOR,
                          labels=["project:alpha"], zone="inbox")
    assert slugs(selected) == ["active-labelled"]
    assert selected[0]["temporal_rank"] == 1


def test_default_search_keeps_active_note_with_query_word_ahead_of_archived_noise(
        tmp_path):
    # Owner's default-search fixture: the active note also contains the query
    # word, while 40 archived high-term-frequency notes outrank it in raw BM25.
    # No temporal/date flags are used, so the plain fast path cuts first and
    # widens after the cut until the visible active note is reached.
    write_note(tmp_path, "active-note", "today active report body",
               created="2026-10-11", updated="2026-10-11", title="Active note")
    for i in range(40):
        write_note(tmp_path, f"archived-{i:02d}", "today today today",
                   created="2026-01-01", updated="2026-01-01", zone="_archive")
    dex = mnemosyne.Mnemosyne(tmp_path)
    hits = dex.search("today", now=NOW, limit=8)
    assert slugs(hits) == ["active-note"]
    assert all("temporal_rank" not in hit and "retrieval" not in hit
               for hit in hits)
    # The same held when the active note is low-scoring but still visible.
    assert [hit["slug"] for hit in dex.search(
        "today", now=NOW, limit=20, zone="inbox")] == ["active-note"]
    # When the active note lacks the query word, default lexical search cannot
    # invent it from its date alone; only the opt-in temporal arm finds it.
    write_note(tmp_path, "active-date-only", "binary body",
               created="2026-10-11", updated="2026-10-11",
               title="Active date only")
    dex.refresh()
    assert {hit["slug"] for hit in dex.search(
        "today", now=NOW, limit=8, zone="inbox")} == {"active-note"}
    date_hits = dex.search("today", now=NOW, temporal=True,
                           time_anchor=ANCHOR, zone="inbox", limit=10)
    assert "active-date-only" in slugs(date_hits)


@pytest.mark.parametrize("hidden, search_kwargs", [
    ("archive", {}),
    ("expired", {}),
    ("zone", {"zone": "work"}),
    ("superseded", {}),
])
def test_hidden_notes_do_not_consume_lexical_candidate_slots(
        tmp_path, hidden, search_kwargs):
    write_note(tmp_path, "target", "today active target", created="2026-10-11",
               updated="2026-10-11", zone="work",
               title="Active target")
    for i in range(40):
        kwargs: dict[str, str] = {}
        if hidden == "archive":
            kwargs["zone"] = "_archive"
        elif hidden == "expired":
            kwargs["expires_at"] = "2000-01-01"
        elif hidden == "zone":
            kwargs["zone"] = "other"
        else:
            kwargs["superseded_by"] = "knowledge/replacement.md"
            kwargs["superseded_at"] = "2026-01-02T00:00:00+00:00"
        write_note(tmp_path, f"hidden-{i:02d}", "today today today",
                   created="2026-01-01", updated="2026-01-01", **kwargs)
    dex = mnemosyne.Mnemosyne(tmp_path)
    # The 40 hidden high-term-frequency notes would fill all CAND=32 slots
    # before visibility is checked. Filtering first restores the visible note.
    assert slugs(dex.search("today", now=NOW, limit=10, **search_kwargs)) == [
        "target"]
    temporal_hits = dex.search(
        "today", now=NOW, limit=10, temporal=True, time_anchor=ANCHOR,
        **search_kwargs)
    assert slugs(temporal_hits) == ["target"]
    assert temporal_hits[0]["temporal_rank"] == 1


def test_superseded_notes_do_not_consume_temporal_or_lexical_candidate_slots(
        tmp_path):
    write_note(tmp_path, "current-note", "binary active only",
               created="2026-10-11", updated="2026-10-11", title="Current note")
    for i in range(35):
        write_note(tmp_path, f"stale-{i:02d}", "today today today",
                   created="2026-10-11", updated="2026-10-11",
                   title=f"Stale {i}",
                   superseded_by="knowledge/current-note.md",
                   superseded_at="2026-10-11T12:00:00+00:00")
    dex = mnemosyne.Mnemosyne(tmp_path)
    # Default recall excludes superseded notes before lexical, semantic and
    # temporal cuts; the active temporal-only note must still be returned.
    assert dex.search("today", now=NOW, limit=10) == []
    temporal = dex.search("today", now=NOW, temporal=True,
                          time_anchor=ANCHOR, limit=10)
    assert slugs(temporal) == ["current-note"]
    assert temporal[0]["temporal_rank"] == 1
    assert "status" not in temporal[0]
    # include_superseded returns the history tagged with declared state fields.
    history = dex.search("today", now=NOW, temporal=True, time_anchor=ANCHOR,
                         include_superseded=True, limit=40)
    stale_hits = [hit for hit in history if hit["slug"].startswith("stale-")]
    # The stale notes are now eligible full-lexical-cover hits and stay pinned
    # within the CAND window; every returned one is tagged as superseded.
    assert stale_hits and len(stale_hits) == len(history)
    assert all(hit["status"] == "superseded"
               and hit["superseded_by"] == "knowledge/current-note.md"
               and hit["superseded_at"] == "2026-10-11T12:00:00+00:00"
               for hit in stale_hits)
    assert all("temporal_window" in hit for hit in history)


# -- review regressions: semantic ranking filters before its top cut ---------


class _SliceSemantic:
    """Deterministic seam that faithfully slices to limit like the real
    semantic engine. It ranks old-000..old-149 above recent-match."""

    def __init__(self) -> None:
        self.synced: dict[str, dict[str, object]] = {}
        self.requested_limits: list[int] = []

    def sync(self, entries: dict[str, dict[str, object]]) -> None:
        self.synced = dict(entries)

    def search(self, query: str, limit: int) -> list[tuple[str, float]]:
        self.requested_limits.append(limit)
        ordered = sorted(self.synced)
        ranked = [(s, float(len(ordered) - i)) for i, s in enumerate(ordered)]
        return ranked[:limit]


def test_semantic_ranking_applies_date_bounds_before_its_top_cut(tmp_path):
    for i in range(150):
        write_note(tmp_path, f"old-{i:03d}", "opaque old body",
                   created="2025-01-01", updated="2025-01-01")
    write_note(tmp_path, "recent-match", "opaque recent body",
               created="2026-10-09", updated="2026-10-09")
    dex = mnemosyne.Mnemosyne(tmp_path, semantic=False)
    fake = _SliceSemantic()
    dex._semantic_index = lambda: fake

    unfiltered = dex.search("semanticonly", now=NOW, limit=5)
    assert len(unfiltered) == 5
    assert all(hit["slug"].startswith("old-") for hit in unfiltered)
    assert "recent-match" not in slugs(unfiltered)
    total = len(dex.entries())
    assert total == 151
    # The semantic engine had to rank all candidates so filtering can happen
    # before the 100-slot semantic cut, not after it.
    assert fake.requested_limits[-1] == total

    recent_filters = (
        {"updated_after": "2026-10-01"},
        {"created_after": "2026-10-01"},
        {"updated_after": "2026-10-01", "updated_before": "2026-10-09"},
        {"created_after": "2026-10-01", "created_before": "2026-10-09"},
    )
    for kwargs in recent_filters:
        hits = dex.search("semanticonly", now=NOW, limit=5, **kwargs)
        assert slugs(hits) == ["recent-match"], kwargs
        assert fake.requested_limits[-1] == total

    old_filters = (
        {"updated_before": "2025-12-31"},
        {"created_before": "2025-12-31"},
        {"updated_after": "2025-01-01", "updated_before": "2025-01-01"},
        {"created_after": "2025-01-01", "created_before": "2025-01-01"},
    )
    for kwargs in old_filters:
        hits = dex.search("semanticonly", now=NOW, limit=5, **kwargs)
        assert len(hits) == 5 and all(hit["slug"].startswith("old-")
                                      for hit in hits), kwargs
        assert "recent-match" not in slugs(hits)


@pytest.mark.parametrize("hidden, search_kwargs", [
    ("archive", {}),
    ("expired", {}),
    ("zone", {"zone": "work"}),
    ("label", {"labels": ["project:recent"]}),
    ("superseded", {}),
])
def test_semantic_ranking_applies_visibility_zone_and_labels_before_its_top_cut(
        tmp_path, hidden, search_kwargs):
    for i in range(150):
        kwargs: dict[str, object] = {}
        if hidden == "archive":
            kwargs["zone"] = "_archive"
        elif hidden == "expired":
            kwargs["expires_at"] = "2000-01-01"
        elif hidden == "zone":
            kwargs["zone"] = "other"
        elif hidden == "label":
            kwargs["labels"] = ["project:old"]
        elif hidden == "superseded":
            kwargs["superseded_by"] = "knowledge/replacement.md"
            kwargs["superseded_at"] = "2026-01-02T00:00:00+00:00"
        write_note(tmp_path, f"old-{i:03d}", "opaque old body",
                   created="2025-01-01", updated="2025-01-01", **kwargs)
    target_kwargs: dict[str, object] = {}
    if hidden == "zone":
        target_kwargs["zone"] = "work"
    elif hidden == "label":
        target_kwargs["labels"] = ["project:recent"]
    write_note(tmp_path, "recent-match", "opaque recent body",
               created="2026-10-09", updated="2026-10-09", **target_kwargs)
    dex = mnemosyne.Mnemosyne(tmp_path, semantic=False)
    fake = _SliceSemantic()
    dex._semantic_index = lambda: fake
    if hidden in {"archive", "expired", "superseded"}:
        # These notes are hidden in the default scope, so filtering them
        # before the semantic cut leaves the recent target in the top list.
        assert slugs(dex.search("semanticonly", now=NOW, limit=5)) == [
            "recent-match"]
        if hidden == "superseded":
            included = dex.search("semanticonly", now=NOW, limit=5,
                                  include_superseded=True)
            assert len(included) == 5
            assert all(hit["slug"].startswith("old-")
                       and hit["status"] == "superseded" for hit in included)
    elif hidden in {"zone", "label"}:
        # These old notes are visible in an unfiltered search and, without
        # the explicit filter, fill the semantic top-100 list before the
        # recent target. The filter must be applied before that cut.
        unfiltered = dex.search("semanticonly", now=NOW, limit=5)
        assert "recent-match" not in slugs(unfiltered)
    hits = dex.search("semanticonly", now=NOW, limit=5, **search_kwargs)
    assert slugs(hits) == ["recent-match"], hidden
    assert fake.requested_limits[-1] == len(dex.entries()) == 151


def test_actual_semantic_engine_filters_dates_before_its_top_cut(
        tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    from birkin_mnemosyne import semantic

    class Encoder:
        def encode(self, texts):
            out = np.full((len(texts), semantic.DIM), -0.01, dtype=np.float32)
            for i, text in enumerate(texts):
                lowered = text.lower()
                if "needle" in lowered:
                    out[i, 0] = 1.0
                if "recenttoken" in lowered:
                    out[i, 1] = 1.0
            return out

    monkeypatch.setattr(semantic, "available", lambda: True)
    monkeypatch.setattr(semantic.SemanticIndex, "_encoder", lambda self: Encoder())
    for i in range(150):
        write_note(tmp_path, f"old-{i:03d}", "needle old document",
                   created="2025-01-01", updated="2025-01-01")
    write_note(tmp_path, "recent-match", "recenttoken recent document",
               created="2026-10-09", updated="2026-10-09")
    dex = mnemosyne.Mnemosyne(tmp_path, semantic=True)
    unfiltered = dex.search("needle", now=NOW, limit=10)
    assert "recent-match" not in slugs(unfiltered)
    hits = dex.search("needle", now=NOW, limit=10,
                      updated_after="2026-10-01")
    assert slugs(hits) == ["recent-match"]
    assert "temporal_rank" not in hits[0]


# -- review regressions: extreme anchor windows -------------------------------


@pytest.mark.parametrize("anchor, query", [
    (date.min, "yesterday"),
    (date.min, "ieri"),
    (date.min, "last week"),
    (date.min, "settimana scorsa"),
    (date.min, "last 2 days"),
    (date.min, "ultimi 2 giorni"),
    (date.min, "last month"),
    (date.min, "mese scorso"),
    (date(9999, 12, 1), "this month"),
    (date(9999, 12, 1), "questo mese"),
    (date.max, "this month"),
    (date.max, "this week"),
    (date.max, "questa settimana"),
    (date(9999, 12, 31), "this month"),
])
def test_temporal_window_overflow_raises_clear_value_error(anchor, query):
    with pytest.raises(ValueError, match="outside the supported calendar range"):
        detect_temporal_window(query, anchor)


@pytest.mark.parametrize("anchor, query, expected", [
    (date.min, "today", TemporalWindow(date.min, date.min)),
    (date.min, "this week", TemporalWindow(date(1, 1, 1), date(1, 1, 7))),
    (date.min, "this month", TemporalWindow(date(1, 1, 1), date(1, 1, 31))),
    (date.min, "last 1 days", TemporalWindow(date.min, date.min)),
    (date.min, "2026-10-11", TemporalWindow(date(2026, 10, 11), date(2026, 10, 11))),
    (date.max, "today", TemporalWindow(date.max, date.max)),
    (date.max, "yesterday", TemporalWindow(date(9999, 12, 30), date(9999, 12, 30))),
    (date(9999, 12, 1), "last month",
     TemporalWindow(date(9999, 11, 1), date(9999, 11, 30))),
    (date(9999, 12, 31), "last month",
     TemporalWindow(date(9999, 11, 1), date(9999, 11, 30))),
    (date.max, "last 1 days", TemporalWindow(date.max, date.max)),
    (date(9999, 12, 30), "last 2 days",
     TemporalWindow(date(9999, 12, 29), date(9999, 12, 30))),
    (date(9999, 12, 31), "last 2 days",
     TemporalWindow(date(9999, 12, 30), date(9999, 12, 31))),
    (date(9999, 12, 1), "last 365 days",
     TemporalWindow(date(9998, 12, 2), date(9999, 12, 1))),
])
def test_normal_boundary_dates_still_produce_their_windows(anchor, query, expected):
    assert detect_temporal_window(query, anchor) == expected


def test_extreme_anchor_window_overflow_in_core_search_happens_before_refresh(
        tmp_path, monkeypatch):
    write_note(tmp_path, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    refreshed: list[bool] = []
    original_refresh = mnemosyne.Mnemosyne.refresh

    def recording_refresh(self):
        refreshed.append(True)
        original_refresh(self)

    monkeypatch.setattr(mnemosyne.Mnemosyne, "refresh", recording_refresh)
    dex = mnemosyne.Mnemosyne(tmp_path)
    for query, anchor in (("yesterday", "0001-01-01"),
                          ("last week", "0001-01-01"),
                          ("this month", "9999-12-01")):
        with pytest.raises(ValueError, match="outside the supported calendar range"):
            dex.search(query, now=NOW, temporal=True, time_anchor=anchor)
        assert refreshed == [], (query, anchor)
    # Without temporal=True the same valid anchor is only validated, never
    # used to parse words, so ordinary lexical search still works.
    assert slugs(dex.search("binary", now=NOW, temporal=False,
                            time_anchor="0001-01-01")) == ["note"]
    assert refreshed == [True]


def test_core_search_finds_notes_dated_at_extreme_representable_days(tmp_path):
    write_note(tmp_path, "min-day", "binary minimum", created="0001-01-01",
               updated="0001-01-01")
    write_note(tmp_path, "max-day", "binary maximum", created="9999-12-31",
               updated="9999-12-31")
    dex = mnemosyne.Mnemosyne(tmp_path)
    minimum = dex.search("today", now=NOW, temporal=True,
                         time_anchor="0001-01-01")
    assert slugs(minimum) == ["min-day"]
    assert minimum[0]["temporal_date"] == "0001-01-01"
    assert minimum[0]["temporal_window"] == {
        "start": "0001-01-01", "end": "0001-01-01"}
    maximum = dex.search("today", now=NOW, temporal=True,
                         time_anchor="9999-12-31")
    assert slugs(maximum) == ["max-day"]
    assert maximum[0]["temporal_date"] == "9999-12-31"


def test_mcp_search_temporal_window_overflow_is_a_tool_error(tmp_path):
    vault = tmp_path / "vault"
    write_note(vault, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    for query, anchor in (("yesterday", "0001-01-01"),
                          ("last week", "0001-01-01"),
                          ("this month", "9999-12-01")):
        result = mcp_call(vault, {"query": query, "temporal": True,
                                  "time_anchor": anchor})
        assert result.is_error
        text = " ".join(content.text for content in result.content
                        if hasattr(content, "text"))
        assert "outside the supported calendar range" in text, (query, anchor)
    assert slugs(mcp_ok(vault, {"query": "binary"})["results"]) == ["note"]


def test_hermes_search_temporal_window_overflow_is_an_invalid_argument(
        tmp_path, hermes_provider):
    vault = hermes_vault(tmp_path)
    write_note(vault, "hermes-note", "binary hermes body", created="2026-01-01",
               updated="2026-01-01", zone="knowledge", title="Hermes note")
    for query, anchor in (("yesterday", "0001-01-01"),
                          ("last week", "0001-01-01"),
                          ("this month", "9999-12-01")):
        result = hermes_call(hermes_provider, query=query, temporal=True,
                             time_anchor=anchor)
        assert result["success"] is False
        assert str(result["error"]).startswith("temporal_window:")
        assert "outside the supported calendar range" in result["error"]
    assert hermes_call(hermes_provider, query="binary hermes")["results"]


@pytest.mark.parametrize("query, anchor", [
    ("yesterday", "0001-01-01"),
    ("last week", "0001-01-01"),
    ("this month", "9999-12-01"),
])
def test_cli_temporal_window_overflow_exits_two(tmp_path, query, anchor):
    vault = tmp_path / "vault"
    write_note(vault, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    memory = VaultMemory({"vault_path": str(vault)})
    memory.dex.flush()
    before = digests(vault)
    result = run_cli("search", query, "--temporal", "--anchor", anchor,
                     "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 2
    assert b"outside the supported calendar range" in result.stderr
    assert digests(vault) == before


@pytest.mark.parametrize("extreme", EXTREME_ANCHOR_STRINGS)
def test_extreme_offset_note_dates_never_match_or_crash_any_search(tmp_path, extreme):
    write_note(tmp_path, "normal-note", "binary reachable normal",
               created="2026-10-11", updated="2026-10-11")
    write_note(tmp_path, "extreme-note", "binary reachable extreme",
               created=extreme, updated=extreme)
    dex = mnemosyne.Mnemosyne(tmp_path)
    # Plain lexical search is unaffected by the unconvertible metadata.
    plain = dex.search("binary reachable", now=NOW, limit=10)
    assert set(slugs(plain)) == {"normal-note", "extreme-note"}
    assert all("temporal_rank" not in hit for hit in plain)
    # Temporal search visits the extreme note's dates and simply excludes it.
    temporal = dex.search("today", now=NOW, temporal=True, time_anchor=ANCHOR)
    assert slugs(temporal) == ["normal-note"]
    assert temporal[0]["temporal_rank"] == 1
    assert temporal[0]["temporal_date"] == "2026-10-11"
    # No date filter can match the missing/unconvertible metadata, and reaching
    # the note never raises OverflowError.
    filter_cases = (
        {"created_after": "0001-01-01"},
        {"created_before": "9999-12-31"},
        {"updated_after": "0001-01-01"},
        {"updated_before": "9999-12-31"},
        {"created_after": "0001-01-01", "created_before": "9999-12-31"},
        {"updated_after": "0001-01-01", "updated_before": "9999-12-31"},
        {"created_after": "0001-01-01", "updated_before": "9999-12-31"},
    )
    for kwargs in filter_cases:
        hits = dex.search("binary reachable", now=NOW, limit=10, **kwargs)
        assert slugs(hits) == ["normal-note"], kwargs


@pytest.mark.parametrize("anchor", EXTREME_ANCHOR_STRINGS)
@pytest.mark.parametrize("temporal_flag", [False, True])
def test_core_extreme_offset_anchor_string_raises_value_error_before_refresh(
        tmp_path, monkeypatch, anchor, temporal_flag):
    write_note(tmp_path, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    refreshed: list[bool] = []
    original_refresh = mnemosyne.Mnemosyne.refresh

    def recording_refresh(self):
        refreshed.append(True)
        original_refresh(self)

    monkeypatch.setattr(mnemosyne.Mnemosyne, "refresh", recording_refresh)
    dex = mnemosyne.Mnemosyne(tmp_path)
    with pytest.raises(ValueError, match="time_anchor") as caught:
        dex.search("kimchi today", now=NOW, temporal=temporal_flag,
                   time_anchor=anchor)
    assert "OverflowError" not in str(caught.value)
    assert "supported calendar range" in str(caught.value)
    assert refreshed == []
    # The refused anchor does not poison later ordinary searches.
    assert slugs(dex.search("binary", now=NOW)) == ["note"]
    assert refreshed == [True]


@pytest.mark.parametrize("anchor", EXTREME_ANCHOR_STRINGS)
@pytest.mark.parametrize("temporal_flag", [False, True])
def test_mcp_extreme_offset_anchor_string_is_a_tool_error(
        tmp_path, anchor, temporal_flag):
    vault = tmp_path / "vault"
    write_note(vault, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    result = mcp_call(vault, {"query": "kimchi today",
                              "temporal": temporal_flag, "time_anchor": anchor})
    assert result.is_error
    text = " ".join(content.text for content in result.content
                    if hasattr(content, "text"))
    assert "time_anchor" in text and "supported calendar range" in text
    assert "Traceback" not in text
    assert slugs(mcp_ok(vault, {"query": "binary"})["results"]) == ["note"]


@pytest.mark.parametrize("anchor", EXTREME_ANCHOR_STRINGS)
@pytest.mark.parametrize("temporal_flag", [False, True])
def test_hermes_extreme_offset_anchor_string_is_invalid_argument(
        tmp_path, hermes_provider, anchor, temporal_flag):
    vault = hermes_vault(tmp_path)
    write_note(vault, "hermes-note", "binary hermes body", created="2026-01-01",
               updated="2026-01-01", zone="knowledge", title="Hermes note")
    result = hermes_call(hermes_provider, query="kimchi today",
                         temporal=temporal_flag, time_anchor=anchor)
    assert result["success"] is False
    assert str(result["error"]).startswith("time_anchor:")
    assert "Traceback" not in str(result["error"])
    assert hermes_call(hermes_provider, query="binary hermes")["results"]


@pytest.mark.parametrize("anchor", EXTREME_ANCHOR_STRINGS)
@pytest.mark.parametrize("extra", [(), ("--temporal",)])
def test_cli_extreme_offset_anchor_exits_two_without_traceback(
        tmp_path, anchor, extra):
    vault = tmp_path / "vault"
    write_note(vault, "note", "binary body", created="2026-01-01",
               updated="2026-01-01")
    before = digests(vault)
    result = run_cli("search", "kimchi today", "--anchor", anchor, *extra,
                     "--vault", str(vault), cwd=tmp_path)
    assert result.returncode == 2
    assert b"time_anchor" in result.stderr
    assert b"Traceback" not in result.stderr
    assert b"OverflowError" not in result.stderr
    assert digests(vault) == before


def test_hermes_temporal_search_coexists_with_prefetch_dedup_and_budget(tmp_path):
    """Merge regression: #126 prefetch dedup plus P2 prefetch budget and P3b
    temporal search options all live on the same provider without interfering."""
    instance = hermes_module.VaultProvider(
        prefetch_max_tokens=200000, prefetch_skip_repeats=True)
    instance.initialize("merge-temporal-prefetch", hermes_home=str(tmp_path))
    try:
        vault = hermes_vault(tmp_path)
        write_note(vault, "hermes-recent-note", "binary hermes body",
                   created="2026-09-30", updated="2026-09-30",
                   zone="knowledge", title="Hermes recent note")
        temporal = hermes_call(instance, query="last week", temporal=True,
                               time_anchor="2026-10-11")
        assert temporal["success"]
        assert temporal["results"][0]["title"] == "hermes-recent-note"
        assert temporal["results"][0]["temporal_rank"] == 1
        # Budgeted legacy prefetch still works and delivers the note once;
        # the next identical prefetch skips the already-sent revision/snippet.
        first = instance.prefetch("binary hermes")
        assert "hermes-recent-note" in first
        assert "budget" not in first
        assert instance.prefetch("binary hermes") == ""
        # Prefetch dedup state does not alter temporal search or its filters.
        assert hermes_call(instance, query="last week", temporal=True,
                           time_anchor="2026-10-11") == temporal
        combined = hermes_call(
            instance, query="last week", temporal=True,
            time_anchor="2026-10-11", graph=True)
        assert combined["success"]
        assert combined["results"][0]["temporal_rank"] == 1
        assert "retrieval" in combined["results"][0]
        filtered = hermes_call(
            instance, query="last week", temporal=True,
            time_anchor="2026-10-11", updated_after="2026-10-01")
        assert filtered["success"] and filtered["results"] == []
    finally:
        instance.shutdown()
