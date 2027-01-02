# Temporal arm micro-benchmark (opt-in, synthetic only)

This standalone script measures the deterministic temporal retrieval arm on a
generated vault. It does **not** change the default retrieval benchmark,
leaderboard, or any existing result file. Run it explicitly:

```bash
python benchmarks/temporal/run.py
python benchmarks/temporal/run.py --repeat 50 --json benchmarks/temporal/results.json
```

## Fixture and what is measured

- 240 generated Markdown notes dated 2026-08-01..2026-10-11 (every day has at
  least one note; the rest are seeded at random from a fixed seed).
- Bodies contain only ordinary words from a fixed vocabulary and never contain
  any temporal phrase, temporal keyword or ISO date. Titles are `Fixture NNN`.
- 17 queries cover every supported expression (`today`/`oggi`,
  `yesterday`/`ieri`, `this week`/`questa settimana`, `last week`/
  `settimana scorsa`, `last 3 days`/`ultimi 3 giorni`, `last 7 days`/
  `ultimi 7 giorni`, `this month`/`questo mese`, `last month`/`mese scorso`)
  and one embedded ISO date, all with anchor 2026-10-11.
- For each query the script runs the default lexical search and the opt-in
  `temporal=True` search with the same `now`, records hits and checks that
  returned temporal fields agree with the parser's expected inclusive window.
- Warm latency samples are taken for both arms after the index is built.

## Measured on this machine (result file in this directory)

The committed [results.json](results.json) was produced with
`--repeat 50 --json benchmarks/temporal/results.json` on Windows, Python 3.14.9
(see its `environment` field for the exact platform string):

| Measure | Default arm (off) | Opt-in temporal arm |
|---|---:|---:|
| Queries returning at least one hit | 0 / 17 | 17 / 17 |
| Total hits (limit 8 per query) | 0 | 132 |
| Hits that are new versus the default arm | — | 132 |
| Hits whose `temporal_window` equals the expected window | — | 132 / 132 |
| Hits whose `temporal_date` is inside the window | — | 132 / 132 |

Warm per-query latency, median (p95) in milliseconds: default arm 0.0566
(0.0677); temporal arm 1.2340 (1.4662). These are single-machine micro numbers
for a 240-note fixture, not a performance guarantee; the temporal arm scans
the active candidate set for each query.

## Honesty limits

- This demonstrates only that the opt-in mechanism retrieves date-window notes
  even when the query's words do not occur in their text, and that the
  default arm stays off. It says nothing about real personal vaults,
  multi-topic ranking quality, or user satisfaction.
- There is no natural-language understanding: only the documented English and
  Italian phrase list plus embedded `YYYY-MM-DD` dates are recognised.
  "a few days ago", "in March", "l'altro ieri" and similar wording do not
  produce a window.
- No vendor or hosted system was compared; vendor claims are not evidence.
  Do not cite this fixture as a universal temporal-retrieval result.
