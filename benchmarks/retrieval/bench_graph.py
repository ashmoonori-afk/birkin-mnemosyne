"""Opt-in graph-arm comparison over the frozen retrieval benchmark.

``bench_retrieval.py`` and ``retrieval_corpus.py`` are frozen round-4 inputs, so
this wrapper leaves them byte-identical and reuses their scoring and driver.
With ``--graph`` it runs ``bm25`` (graph off) beside ``bm25-graph`` (graph on)
on the same vaults and reports the same MRR / R@5 tables plus an overall test
summary. Without ``--graph`` it behaves like the default ``bm25`` benchmark.

    python benchmarks/retrieval/bench_graph.py --graph --sizes 160

The default corpus writes plain notes without ``[[wikilinks]]``; graph on and
off are therefore expected to measure the same recall there (no delta).
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import bench_retrieval as br
from engines import GraphEngine as GraphEngine

__all__ = ["GraphEngine", "main"]


def summary(results: list[dict], split: str = "test") -> str:
    """Overall MRR and R@5 over every query of one split, per engine run."""
    lines = [
        f"### Overall graph comparison ({split} split, k={br.K})",
        "",
        "| engine | notes | n | R@5 | MRR |",
        "|---|---|---|---|---|",
    ]
    for result in results:
        ranks = [row[4] for row in result["ranks"] if row[0] == split]
        metrics = br.rank_metrics(ranks)
        lines.append(
            f"| {result['engine']} | {result['size']} | {metrics['n']:.0f} "
            f"| {metrics['r@5']:.3f} | {metrics['mrr']:.3f} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Graph-arm comparison on the frozen retrieval benchmark")
    parser.add_argument("--sizes", type=int, nargs="+", default=[160, 1000])
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--split", default="test", choices=["dev", "test"])
    parser.add_argument("--graph", action="store_true",
                        help="also run bm25-graph beside bm25 for the off/on "
                             "comparison; default only runs bm25")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)

    engines = ["bm25"] + (["bm25-graph"] if args.graph else [])
    results = br.run(args.sizes, engines, seed=args.seed)
    print(f"git {br._git_sha()} · python {platform.python_version()} · "
          f"{platform.system()} {platform.machine()}")
    print(br.render(results, args.split))
    print()
    print(summary(results, args.split))
    if args.json:
        args.json.write_text(json.dumps({
            "results": br._jsonable(results),
            "graph": [name for name in engines if name == "bm25-graph"],
        }, indent=1))


if __name__ == "__main__":
    main()
