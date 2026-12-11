"""Reproducible memory-retrieval leaderboard harness.

One command runs every default system on every track it can reach, writes
one JSON per (track, system) under ``results/`` and renders LEADERBOARD.md:

    python benchmarks/leaderboard/harness.py all

Single runs and the pieces of ``all``:

    python benchmarks/leaderboard/harness.py run --track ml6 --size 1000 --system bm25-plain
    python benchmarks/leaderboard/harness.py fetch          # LongMemEval_S into the cache
    python benchmarks/leaderboard/harness.py run --track longmemeval-s --system mnemosyne-core
    python benchmarks/leaderboard/harness.py run --track ml6 --system my_pkg.adapter:MySystem
    python benchmarks/leaderboard/harness.py render

Every system gets the same documents and queries and returns ranked ids;
this file alone decides what is gold and computes the metrics. Nothing here
calls a model or a paid API.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

import tracks as tr  # noqa: E402
from systems import BUILTIN, DEFAULT_SYSTEMS, load_system  # noqa: E402

SCHEMA = "mnemosyne-leaderboard/1"
K = 10
RESULTS = HERE / "results"
REPORTED = HERE / "reported.json"
BOARD = HERE / "LEADERBOARD.md"
ML6_SIZES = (1000, 10000)
LANGS = ("en", "ko", "ja", "zh", "es", "de")


# -- metrics ------------------------------------------------------------------------

def score(ranked: list[str], gold: frozenset[str], k: int = K) -> dict[str, float]:
    """Metrics for one query from its top-k ranking (exclusions already removed).

    r@n      any gold document in the top n (LongMemEval's recall_any)
    r_all@n  every gold document in the top n (LongMemEval's recall_all)
    mrr      1 / rank of the first gold document within the top k
    ndcg@10  binary gains; the ideal ranks min(|gold|, k) gold documents first
    """
    top = ranked[:k]
    pos = [i + 1 for i, d in enumerate(top) if d in gold]
    dcg = sum(1.0 / math.log2(p + 1) for p in pos)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(len(gold), k)))
    out = {f"r@{n}": float(any(p <= n for p in pos)) for n in (1, 5, 10)}
    out.update({f"r_all@{n}": float(sum(p <= n for p in pos) == len(gold)) for n in (5, 10)})
    out["mrr"] = 1.0 / pos[0] if pos else 0.0
    out["ndcg@10"] = dcg / idcg if idcg else 0.0
    return out


def mean(rows: list[dict[str, float]]) -> dict[str, float]:
    keys = rows[0].keys() if rows else ()
    out = {key: sum(r[key] for r in rows) / len(rows) for key in keys}
    out["n"] = float(len(rows))
    return out


# -- running --------------------------------------------------------------------------

def _git() -> dict[str, Any]:
    def g(*args: str) -> str:
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True,
                              text=True, check=True).stdout.strip()
    try:
        return {"commit": g("rev-parse", "HEAD"),
                "dirty": bool(g("status", "--porcelain", "--", "birkin_mnemosyne",
                                "benchmarks", ":(exclude)benchmarks/leaderboard/results",
                                ":(exclude)benchmarks/leaderboard/LEADERBOARD.md"))}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": "unknown", "dirty": None}


def run(track: tr.Track, system_spec: str) -> dict[str, Any]:
    system = load_system(system_spec)
    per_query: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    try:
        for case in track.cases():
            system.index(case.docs)
            for q in case.queries:
                hits = system.search(q.text, K + len(q.exclude))
                ranked = [h for h in hits if h not in q.exclude][:K]
                per_query.append({"id": q.id, "meta": q.meta,
                                  "gold_ranks": [i + 1 for i, d in enumerate(ranked)
                                                 if d in q.gold],
                                  "n_gold": len(q.gold), **score(ranked, q.gold)})
    finally:
        close = getattr(system, "close", None)
        if close:
            close()
    wall = time.perf_counter() - t0
    metric_keys = [key for key in per_query[0] if key not in ("id", "meta", "gold_ranks",
                                                              "n_gold")] if per_query else []
    rows = [{key: r[key] for key in metric_keys} for r in per_query]
    by: dict[str, dict[str, dict[str, float]]] = {}
    for g in track.group_by:
        groups: dict[str, list[dict[str, float]]] = {}
        for r, row in zip(per_query, rows):
            groups.setdefault(r["meta"][g], []).append(row)
        by[g] = {v: mean(rs) for v, rs in sorted(groups.items())}
    return {
        "schema": SCHEMA,
        "track": track.name, "track_config": track.config, "dataset": track.dataset,
        "system": system.name, "system_spec": system_spec,
        "system_config": system.describe(),
        "k": K, "skipped": dict(track.skipped),
        "overall": mean(rows), "by": by,
        "queries": [{"id": r["id"], "meta": r["meta"], "gold_ranks": r["gold_ranks"],
                     "n_gold": r["n_gold"]} for r in per_query],
        "env": {**_git(), "python": platform.python_version(),
                "platform": f"{platform.system()} {platform.machine()}",
                "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "wall_s": round(wall, 1)},
    }


def result_path(res: dict[str, Any]) -> Path:
    label = res["track"]
    if res["track"] == "ml6":
        label += f"-{res['track_config']['size']}"
    return RESULTS / f"{label}__{res['system']}.json"


def save(res: dict[str, Any], out: Path | None = None) -> Path:
    out = out or result_path(res)
    out.parent.mkdir(parents=True, exist_ok=True)
    head = {k: v for k, v in res.items() if k != "queries"}
    body = json.dumps(head, ensure_ascii=False, indent=1)[:-2]   # reopen the object
    rows = ",\n".join(json.dumps(q, ensure_ascii=False, separators=(",", ":"))
                       for q in res["queries"])
    out.write_text(f'{body},\n "queries": [\n{rows}\n ]\n}}\n', encoding="utf-8",
                   newline="\n")
    return out


def make_track(name: str, size: int, data: Path | None) -> tr.Track:
    if name == "ml6":
        return tr.ml6(size)
    path = data or tr.fetch_longmemeval()
    return tr.longmemeval_s(path)


def summary_line(res: dict[str, Any]) -> str:
    o = res["overall"]
    return (f"{res['track']} {res['track_config']} {res['system']}: n={o['n']:.0f} "
            f"R@5={o['r@5']:.3f} R_all@5={o['r_all@5']:.3f} MRR={o['mrr']:.3f} "
            f"nDCG@10={o['ndcg@10']:.3f} ({res['env']['wall_s']}s)")


# -- rendering --------------------------------------------------------------------------

def _load_results() -> list[dict[str, Any]]:
    out = []
    for p in sorted(RESULTS.glob("*.json")):
        res = json.loads(p.read_text(encoding="utf-8"))
        if res.get("schema") == SCHEMA:
            res["_file"] = p.name
            out.append(res)
    return out


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.1f}"


def render() -> str:
    results = _load_results()
    reported = json.loads(REPORTED.read_text(encoding="utf-8"))["entries"]
    lines = [
        "# Memory retrieval leaderboard",
        "",
        "Generated by `python benchmarks/leaderboard/harness.py render` from",
        "`results/*.json` and `reported.json`. Do not edit by hand.",
        "",
        "**Measured** rows were run by this harness; each links its result file,",
        "which records the commit, data hash, configuration and every query's",
        "gold ranks. **Reported, not reproduced** rows are numbers published",
        "elsewhere, with their source; this harness has not run those systems.",
        "Values are percentages; higher is better.",
        "",
        "## LongMemEval: session retrieval (English)",
        "",
        "Measured rows use LongMemEval_S and the protocol of the official",
        "`src/retrieval/run_retrieval.py`: one document per haystack session",
        "(user turns only), abstention questions not scored.",
        "R@k is `recall_any@k`, R_all@k is `recall_all@k`.",
        "",
        "| System | Status | R@5 | R_all@5 | R@10 | nDCG@10 | Scored questions | Model at query time | Source |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    lme = sorted((r for r in results if r["track"] == "longmemeval-s"),
                 key=lambda r: -r["overall"]["r@5"])
    rows = []
    for r in lme:
        o = r["overall"]
        rows.append((o["r@5"], f"| {r['system']} | Measured | {_pct(o['r@5'])} "
                     f"| {_pct(o['r_all@5'])} | {_pct(o['r@10'])} | {_pct(o['ndcg@10'])} "
                     f"| {o['n']:.0f} | no | [{r['_file']}](results/{r['_file']}) |"))
    for e in (e for e in reported if e["track"] == "longmemeval"):
        m = e["metrics"]
        rows.append((m.get("r@5", 0.0), f"| {e['system']} | Reported, not reproduced "
                     f"| {_pct(m.get('r@5'))} | {_pct(m.get('r_all@5'))} | {_pct(m.get('r@10'))} "
                     f"| {_pct(m.get('ndcg@10'))} | {e.get('questions', '—')} "
                     f"| {'yes' if e['model_at_query_time'] else 'no'} "
                     f"| [{e['source_name']}]({e['source']}) |"))
    lines += [row for _, row in sorted(rows, key=lambda t: -t[0])]
    if not lme:
        lines += ["", "No measured LongMemEval_S run is committed yet "
                  "(`harness.py fetch`, then `harness.py all`), so mnemosyne has "
                  "no row in this table."]
    notes = [e for e in reported if e["track"] == "longmemeval"]
    if notes:
        lines += ["", "Notes on reported rows:", ""]
        lines += [f"- {e['system']}: {e['note']}" for e in notes]

    lines += [
        "",
        "## ML6: six-language personal memory",
        "",
        "The repository's synthetic corpus (`benchmarks/retrieval`): 160 gold notes",
        "in English, Korean, Japanese, Chinese, Spanish and German, padded with",
        "deterministic distractors; test split only; exact, paraphrase and",
        "code-switched questions from three independent query authors. The",
        "mnemosyne authors wrote this corpus and tuned the library on its dev",
        "split, so treat mnemosyne's rows as home-ground numbers. Cells are MRR;",
        "the last two columns pool all languages.",
    ]
    ml6 = [r for r in results if r["track"] == "ml6"]
    for size in sorted({r["track_config"]["size"] for r in ml6}):
        lines += ["", f"### {size:,} notes", "",
                  "| System | " + " | ".join(LANGS) + " | MRR | R@5 | Result |",
                  "|---|" + "---|" * (len(LANGS) + 3)]
        for r in sorted((r for r in ml6 if r["track_config"]["size"] == size),
                        key=lambda r: -r["overall"]["mrr"]):
            cells = " | ".join(_pct(r["by"]["lang"][lang]["mrr"]) for lang in LANGS)
            lines.append(f"| {r['system']} | {cells} | {_pct(r['overall']['mrr'])} "
                         f"| {_pct(r['overall']['r@5'])} "
                         f"| [{r['_file']}](results/{r['_file']}) |")
    if not ml6:
        lines += ["", "No measured ML6 run is committed yet."]
    lines += ["", "## Not run here", ""]
    lines += [f"- {e['system']}: {e['reason']}"
              for e in json.loads(REPORTED.read_text(encoding="utf-8")).get("not_run", [])]
    return "\n".join(lines) + "\n"


# -- CLI ------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="one track x one system")
    r.add_argument("--track", required=True, choices=["ml6", "longmemeval-s"])
    r.add_argument("--system", required=True,
                   help=f"{', '.join(BUILTIN)} or module:Class")
    r.add_argument("--size", type=int, default=1000, help="ml6 corpus size")
    r.add_argument("--data", type=Path, help="local longmemeval_s_cleaned.json")
    r.add_argument("--out", type=Path)
    a = sub.add_parser("all", help="every default system on every reachable track, then render")
    a.add_argument("--systems", nargs="+", default=list(DEFAULT_SYSTEMS))
    a.add_argument("--data", type=Path, help="local longmemeval_s_cleaned.json")
    a.add_argument("--skip-longmemeval", action="store_true")
    sub.add_parser("fetch", help="download LongMemEval_S into the cache")
    sub.add_parser("render", help="rewrite LEADERBOARD.md")
    args = ap.parse_args(argv)

    if args.cmd == "fetch":
        path = tr.fetch_longmemeval()
        print(f"{path}\nsha256 {tr.file_sha256(path)}")
    elif args.cmd == "run":
        res = run(make_track(args.track, args.size, args.data), args.system)
        print(summary_line(res))
        print(save(res, args.out))
    elif args.cmd == "render":
        BOARD.write_text(render(), encoding="utf-8", newline="\n")
        print(BOARD)
    else:
        tracks = [tr.ml6(size) for size in ML6_SIZES]
        if not args.skip_longmemeval:
            try:
                tracks.append(tr.longmemeval_s(args.data or tr.fetch_longmemeval()))
            except OSError as exc:
                print(f"LongMemEval_S skipped: could not read or download it ({exc}). "
                      "Pass --data PATH or run `harness.py fetch` where the host is reachable.",
                      file=sys.stderr)
        for track in tracks:
            for spec in args.systems:
                res = run(track, spec)
                print(summary_line(res))
                save(res)
        BOARD.write_text(render(), encoding="utf-8", newline="\n")
        print(BOARD)


if __name__ == "__main__":
    main()
