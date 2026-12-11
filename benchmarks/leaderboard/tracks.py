"""Benchmark tracks: what is indexed, what is asked, and what counts as gold.

ml6           the repository's own six-language corpus (en, ko, ja, zh, es,
              de; benchmarks/retrieval), test split, three query kinds and
              three independent query authors. Gold notes' cross-language
              siblings are removed before scoring, as in bench_retrieval.py.

longmemeval-s LongMemEval_S (Wu et al., 2024), session-level retrieval
              following the official src/retrieval/run_retrieval.py: one
              document per haystack session made of its user turns joined
              by a space; gold = sessions whose id contains "answer" and
              that hold a user turn marked has_answer; abstention questions
              ("_abs") and questions with no such turn are not scored.
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from systems import Doc

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "retrieval"))

LME_URL = ("https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/"
           "resolve/main/longmemeval_s_cleaned.json")
CACHE = Path.home() / ".cache" / "birkin-mnemosyne" / "leaderboard"


@dataclass(frozen=True)
class Query:
    id: str
    text: str
    gold: frozenset[str]
    meta: dict[str, str] = field(default_factory=dict)
    exclude: frozenset[str] = frozenset()   # dropped from the ranking before scoring


@dataclass
class Case:
    """One index build and the queries asked against it."""
    docs: list[Doc]
    queries: list[Query]


@dataclass
class Track:
    name: str
    config: dict[str, Any]
    dataset: dict[str, Any]          # identity of the exact data used
    group_by: tuple[str, ...]
    cases: Any                       # callable -> Iterator[Case]
    skipped: dict[str, int] = field(default_factory=dict)


def _sha256_json(obj: Any) -> str:
    blob = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


# -- ml6 ---------------------------------------------------------------------------

def ml6(size: int = 1000, split: str = "test", seed: int = 0) -> Track:
    import retrieval_corpus as rc

    notes = rc.corpus(size, seed=seed)
    qs = [q for q in rc.queries() if q.split == split]
    docs = [Doc(id=n.slug, title=n.title, text=n.body) for n in notes]
    queries = [Query(id=f"{q.author}/{q.gold}/{q.kind}", text=q.text,
                     gold=frozenset([q.gold]), exclude=q.siblings,
                     meta={"lang": q.lang, "kind": q.kind, "author": q.author})
               for q in qs]
    digest = _sha256_json({"docs": [[d.id, d.title, d.text] for d in docs],
                           "queries": [[q.id, q.text, sorted(q.gold), sorted(q.exclude)]
                                       for q in queries]})
    return Track(name="ml6", config={"size": size, "split": split, "seed": seed},
                 dataset={"source": "benchmarks/retrieval/retrieval_corpus.py",
                          "sha256": digest, "docs": len(docs), "queries": len(queries)},
                 group_by=("lang", "kind", "author"),
                 cases=lambda: iter([Case(docs, queries)]))


# -- longmemeval-s ------------------------------------------------------------------

def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_longmemeval(dest: Path | None = None, url: str = LME_URL) -> Path:
    """Download LongMemEval_S once into the cache (atomic rename)."""
    dest = dest or CACHE / "longmemeval_s_cleaned.json"
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    part.replace(dest)
    return dest


def session_doc(sess_id: str, turns: list[dict[str, Any]]) -> tuple[Doc, bool]:
    """(document, is_gold) for one haystack session, per the official rules."""
    user = [t for t in turns if t.get("role") == "user"]
    text = " ".join(t.get("content", "") for t in user)
    gold = "answer" in sess_id and any(t.get("has_answer") for t in user)
    return Doc(id=sess_id, text=text), gold


def longmemeval_cases(items: list[dict[str, Any]], skipped: dict[str, int]
                      ) -> Iterator[Case]:
    for it in items:
        qid = str(it["question_id"])
        if "_abs" in qid:
            skipped["abstention"] = skipped.get("abstention", 0) + 1
            continue
        docs, gold = [], set()
        for sid, sess in zip(it["haystack_session_ids"], it["haystack_sessions"]):
            doc, is_gold = session_doc(str(sid), sess)
            docs.append(doc)
            if is_gold:
                gold.add(doc.id)
        if not gold:
            skipped["no_target"] = skipped.get("no_target", 0) + 1
            continue
        yield Case(docs, [Query(id=qid, text=str(it["question"]), gold=frozenset(gold),
                                meta={"type": str(it.get("question_type", "unknown"))})])


def longmemeval_s(path: Path) -> Track:
    items = json.loads(path.read_text(encoding="utf-8"))
    skipped: dict[str, int] = {}
    track = Track(name="longmemeval-s",
                  config={"granularity": "session", "document": "user turns joined by a space"},
                  dataset={"source": LME_URL, "file": path.name,
                           "sha256": file_sha256(path), "items": len(items)},
                  group_by=("type",), cases=None, skipped=skipped)
    def cases() -> Iterator[Case]:
        skipped.clear()          # counted afresh for every system run
        yield from longmemeval_cases(items, skipped)

    track.cases = cases
    return track
