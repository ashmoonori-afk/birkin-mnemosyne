"""Opt-in micro-benchmark for the deterministic temporal arm (synthetic only).

This is a mechanism check on a generated vault, not a quality claim about real
notes and not a comparison with any vendor or hosted system. The default
off-mode search is measured beside the opt-in temporal arm; no existing
benchmark corpus, harness or result file is changed.

    python benchmarks/temporal/run.py
    python benchmarks/temporal/run.py --repeat 50 --json /tmp/temporal.json

Every generated note has a date inside 2026-08-01..2026-10-11 and a body of
ordinary English words that never contains a temporal phrase or ISO date.
Every day has at least one note, so each supported expression has candidates.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from birkin_mnemosyne.mnemosyne import Mnemosyne  # noqa: E402
from birkin_mnemosyne.temporal import (  # noqa: E402
    TemporalWindow,
    detect_temporal_window,
)

ANCHOR = date(2026, 10, 11)
NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
START = date(2026, 8, 1)
LIMIT = 8
WORDS = (
    "amber", "birch", "cedar", "dune", "elm", "fern", "grove", "harbor",
    "ivory", "juniper", "kelp", "lantern", "meadow", "north", "oak", "pine",
    "quartz", "ridge", "sequoia", "timber", "umber", "valley", "willow",
    "yarrow", "zephyr", "atlas", "bramble", "canyon", "delta", "ember",
)
QUERIES = (
    ("today", date(2026, 10, 11)),
    ("oggi", date(2026, 10, 11)),
    ("yesterday", date(2026, 10, 11)),
    ("ieri", date(2026, 10, 11)),
    ("this week", date(2026, 10, 11)),
    ("questa settimana", date(2026, 10, 11)),
    ("last week", date(2026, 10, 11)),
    ("settimana scorsa", date(2026, 10, 11)),
    ("last 3 days", date(2026, 10, 11)),
    ("ultimi 3 giorni", date(2026, 10, 11)),
    ("last 7 days", date(2026, 10, 11)),
    ("ultimi 7 giorni", date(2026, 10, 11)),
    ("this month", date(2026, 10, 11)),
    ("questo mese", date(2026, 10, 11)),
    ("last month", date(2026, 10, 11)),
    ("mese scorso", date(2026, 10, 11)),
    ("2026-09-15", date(2026, 10, 11)),
)


def build_fixture(vault: Path, count: int, seed: int) -> int:
    rng = random.Random(seed)
    days = (ANCHOR - START).days + 1
    count = max(count, days)
    records: list[tuple[date, date]] = []
    for offset in range(days):
        day = START + timedelta(days=offset)
        records.append((day, day))
    for _ in range(count - days):
        created = START + timedelta(days=rng.randrange(days))
        updated = created + timedelta(days=rng.randrange((ANCHOR - created).days + 1))
        records.append((created, updated))
    rng.shuffle(records)
    for index, (created, updated) in enumerate(records):
        body = " ".join(rng.choice(WORDS) for _ in range(9))
        (vault / f"fixture-{index:03d}.md").write_text(
            "---\n"
            f"title: Fixture {index:03d}\n"
            f"created: {created.isoformat()}\n"
            f"updated: {updated.isoformat()}\n"
            "---\n\n"
            f"{body}.\n",
            encoding="utf-8",
        )
    return count


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


def run(count: int, seed: int, repeat: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="mnemosyne-temporal-bench-") as tmp:
        vault = Path(tmp) / "vault"
        vault.mkdir()
        notes = build_fixture(vault, count, seed)
        dex = Mnemosyne(vault, semantic=False)
        dex.search("warmup", now=NOW)       # build/load the index once

        per_query: list[dict[str, object]] = []
        default_hits = 0
        temporal_hits = 0
        temporal_new = 0
        default_with_hits = 0
        temporal_with_hits = 0
        windows_ok = 0
        dates_ok = 0
        default_no_fields = True
        default_samples: list[float] = []
        temporal_samples: list[float] = []
        expected_windows: list[tuple[str, date, TemporalWindow]] = []
        for query, anchor in QUERIES:
            window = detect_temporal_window(query, anchor)
            assert window is not None, query
            expected_windows.append((query, anchor, window))
            baseline = dex.search(query, limit=LIMIT, now=NOW)
            temporal = dex.search(
                query, limit=LIMIT, now=NOW, temporal=True, time_anchor=anchor)
            baseline_slugs = {hit["slug"] for hit in baseline}
            default_hits += len(baseline)
            temporal_hits += len(temporal)
            temporal_new += sum(1 for hit in temporal
                                if hit["slug"] not in baseline_slugs)
            default_with_hits += bool(baseline)
            temporal_with_hits += bool(temporal)
            default_no_fields = default_no_fields and all(
                not any(key.startswith("temporal_") for key in hit)
                for hit in baseline)
            windows_ok += sum(
                1 for hit in temporal
                if hit.get("temporal_window") == window.as_dict())
            dates_ok += sum(
                1 for hit in temporal
                if isinstance(hit.get("temporal_date"), str)
                and window.start.isoformat() <= hit["temporal_date"]
                <= window.end.isoformat())
            per_query.append({
                "query": query,
                "anchor": anchor.isoformat(),
                "window": window.as_dict(),
                "default_hits": len(baseline),
                "temporal_hits": len(temporal),
                "temporal_only_new_hits": sum(
                    1 for hit in temporal if hit["slug"] not in baseline_slugs),
            })

        # Warm timing samples: default (off) and opt-in temporal, per query.
        for _ in range(repeat):
            for query, anchor, _window in expected_windows:
                started = time.perf_counter_ns()
                dex.search(query, limit=LIMIT, now=NOW)
                default_samples.append((time.perf_counter_ns() - started) / 1e6)
                started = time.perf_counter_ns()
                dex.search(query, limit=LIMIT, now=NOW, temporal=True,
                           time_anchor=anchor)
                temporal_samples.append((time.perf_counter_ns() - started) / 1e6)

        return {
            "fixture": {
                "notes": notes,
                "date_range": [START.isoformat(), ANCHOR.isoformat()],
                "body_words": "fixed vocabulary, no temporal phrase or ISO date",
                "seed": seed,
                "limit": LIMIT,
            },
            "queries": len(QUERIES),
            "default_arm": {
                "queries_with_hits": default_with_hits,
                "hits": default_hits,
                "all_hits_omit_temporal_fields": default_no_fields,
            },
            "temporal_arm": {
                "queries_with_hits": temporal_with_hits,
                "hits": temporal_hits,
                "temporal_only_new_hits": temporal_new,
                "hits_with_expected_window": windows_ok,
                "hits_with_temporal_date_inside_window": dates_ok,
            },
            "latency_ms_warm": {
                "samples_per_arm": len(default_samples),
                "default": {
                    "median": round(statistics.median(default_samples), 4),
                    "p95": round(percentile(default_samples, 0.95), 4),
                },
                "temporal": {
                    "median": round(statistics.median(temporal_samples), 4),
                    "p95": round(percentile(temporal_samples, 0.95), 4),
                },
            },
            "per_query": per_query,
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
            "scope": (
                "synthetic mechanism measurement only; not a real-vault quality "
                "claim, not a vendor comparison, and no natural-language "
                "understanding beyond the documented phrase list"
            ),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notes", type=int, default=240)
    parser.add_argument("--seed", type=int, default=20261229)
    parser.add_argument("--repeat", type=int, default=25)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.notes < 1:
        parser.error("--notes must be at least 1")
    result = run(args.notes, args.seed, args.repeat)
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.json is not None:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
