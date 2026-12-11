"""Memory systems under the leaderboard harness.

Every system sees the same thing: a list of documents (id, title, text) and
then one query at a time. It returns document ids, best first. The harness,
not the system, decides what is gold and computes every metric, so a new
system cannot change how it is scored.

Built-in systems need nothing beyond the standard library, except
``mnemosyne-semantic`` (the ``[semantic]`` extra and its model files).
Any other system plugs in as ``--system some.module:ClassName``: a class with
``name``, ``index(docs)``, ``search(query, k)`` and ``describe()``, built with
no arguments.
"""

from __future__ import annotations

import importlib
import math
import re
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

# Every note gets the same timestamps and every search the same clock, so the
# library's time-based boosts are identical for all notes and runs repeat.
CREATED = "2026-01-01T00:00:00+00:00"
FIXED_NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)
TIE_DEPTH = 32   # mnemosyne.CAND: the most hits one search can return


@dataclass(frozen=True)
class Doc:
    id: str
    text: str
    title: str = ""


class System(Protocol):
    name: str

    def index(self, docs: list[Doc]) -> None: ...

    def search(self, query: str, k: int) -> list[str]: ...

    def describe(self) -> dict[str, Any]: ...


class MnemosyneSystem:
    """birkin-mnemosyne's own search path on a real vault on disk.

    Documents are written as ``dNNNNN.md`` files, never under their ids, so an
    id such as LongMemEval's ``answer_...`` can never leak into the index."""

    name = "mnemosyne-core"
    semantic = False

    def __init__(self) -> None:
        self._tmp: str | None = None
        self._dex: Any = None
        self._ids: dict[str, str] = {}

    def index(self, docs: list[Doc]) -> None:
        from birkin_mnemosyne.mnemosyne import Mnemosyne

        self.close()
        self._tmp = tempfile.mkdtemp(prefix="mnemo-lb-")
        vault = Path(self._tmp) / "vault"
        vault.mkdir()
        self._ids = {}
        for i, d in enumerate(docs):
            stem = f"d{i:06d}"
            self._ids[stem] = d.id
            head = f"title: {d.title}\n" if d.title else ""
            (vault / f"{stem}.md").write_text(
                f"---\n{head}created: {CREATED}\nupdated: {CREATED}\n---\n\n{d.text}\n",
                encoding="utf-8")
        self._dex = Mnemosyne(vault, semantic=self.semantic)
        self._dex.rebuild()
        if self.semantic:
            sem = self._dex._semantic_index()
            if sem is None:
                raise RuntimeError(
                    "mnemosyne-semantic needs the [semantic] extra and its prepared model")
            sem.sync(self._dex.entries())

    def search(self, query: str, k: int) -> list[str]:
        # The library breaks exact score ties by index insertion order, which
        # follows the directory listing and so differs between file systems.
        # Fetch the whole candidate list and order each run of equal scores
        # by document position instead, so every platform ranks alike.
        hits = self._dex.search(query, limit=max(k, TIE_DEPTH), now=FIXED_NOW)
        ordered: list[str] = []
        run: list[str] = []
        last: float | None = None
        for h in hits:
            if run and h["score"] != last:
                ordered += sorted(run)
                run = []
            run.append(h["slug"])
            last = h["score"]
        ordered += sorted(run)
        return [self._ids[s] for s in ordered[:k]]

    def describe(self) -> dict[str, Any]:
        import birkin_mnemosyne

        return {"package": "birkin-mnemosyne",
                "version": getattr(birkin_mnemosyne, "__version__", "unknown"),
                "semantic": self.semantic, "llm_at_query_time": False}

    def close(self) -> None:
        if self._dex is not None:
            try:
                self._dex.flush()
            except Exception:   # sidecars are a best-effort cache
                pass
            self._dex = None
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None


class MnemosyneSemanticSystem(MnemosyneSystem):
    name = "mnemosyne-semantic"
    semantic = True


_WORD = re.compile(r"\w+")


class PlainBM25System:
    """A neutral reference: Okapi BM25 with rank_bm25's ``BM25Okapi``
    defaults (k1=1.5, b=0.75, negative idf floored at 0.25 x mean idf) over
    lower-cased ``\\w+`` tokens. No stemming, no CJK segmentation: a run of
    Han, kana or Hangul is one token. Ties keep document order."""

    name = "bm25-plain"
    k1, b, epsilon = 1.5, 0.75, 0.25

    def __init__(self) -> None:
        self._ids: list[str] = []
        self._tfs: list[Counter[str]] = []
        self._lens: list[int] = []
        self._idf: dict[str, float] = {}
        self._avgdl = 0.0
        self._posting: dict[str, list[int]] = {}

    @staticmethod
    def tokenize(text: str) -> list[str]:
        return _WORD.findall(text.lower())

    def index(self, docs: list[Doc]) -> None:
        self._ids = [d.id for d in docs]
        self._tfs = [Counter(self.tokenize(f"{d.title} {d.text}")) for d in docs]
        self._lens = [sum(tf.values()) for tf in self._tfs]
        n = len(docs)
        self._avgdl = (sum(self._lens) / n) if n else 0.0
        df: Counter[str] = Counter()
        self._posting = {}
        for i, tf in enumerate(self._tfs):
            for t in tf:
                df[t] += 1
                self._posting.setdefault(t, []).append(i)
        idf = {t: math.log(n - f + 0.5) - math.log(f + 0.5) for t, f in df.items()}
        floor = self.epsilon * (sum(idf.values()) / len(idf)) if idf else 0.0
        self._idf = {t: (v if v >= 0 else floor) for t, v in idf.items()}

    def search(self, query: str, k: int) -> list[str]:
        scores: dict[int, float] = {}
        for t in self.tokenize(query):
            idf = self._idf.get(t)
            if idf is None:
                continue
            for i in self._posting[t]:
                f = self._tfs[i][t]
                norm = 1 - self.b + self.b * self._lens[i] / self._avgdl
                scores[i] = scores.get(i, 0.0) + idf * f * (self.k1 + 1) / (f + self.k1 * norm)
        ranked = sorted(scores, key=lambda i: (-scores[i], i))[:k]
        return [self._ids[i] for i in ranked]

    def describe(self) -> dict[str, Any]:
        return {"k1": self.k1, "b": self.b, "epsilon": self.epsilon,
                "tokenizer": "lowercase \\w+", "llm_at_query_time": False}


BUILTIN: dict[str, type] = {
    "mnemosyne-core": MnemosyneSystem,
    "mnemosyne-semantic": MnemosyneSemanticSystem,
    "bm25-plain": PlainBM25System,
}
DEFAULT_SYSTEMS = ("mnemosyne-core", "bm25-plain")


def load_system(spec: str) -> System:
    """A built-in name, or ``module:Class`` for an outside adapter."""
    if spec in BUILTIN:
        return BUILTIN[spec]()
    if ":" not in spec:
        raise SystemExit(f"unknown system {spec!r}; built-in: {', '.join(BUILTIN)}"
                         " or module:Class")
    mod, cls = spec.split(":", 1)
    return getattr(importlib.import_module(mod), cls)()
