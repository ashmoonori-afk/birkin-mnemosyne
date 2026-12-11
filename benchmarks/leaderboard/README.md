# Leaderboard harness

Runs memory systems through the same retrieval benchmarks and publishes the
results in [LEADERBOARD.md](LEADERBOARD.md). Standard library only; no model
or paid API is called.

```bash
python benchmarks/leaderboard/harness.py all
```

`all` runs every default system (`mnemosyne-core`, `bm25-plain`) on ML6 at
1,000 and 10,000 notes and on LongMemEval_S when the data can be read or
downloaded, writes `results/<track>__<system>.json`, and regenerates
LEADERBOARD.md. Runs are deterministic: the same commit gives the same
rankings. Each result file records the commit, the SHA-256 of the exact
data, the system configuration and every query's gold ranks.

## Tracks

| Track | Data | Scored unit |
|---|---|---|
| `ml6` | `benchmarks/retrieval/retrieval_corpus.py`: 160 gold notes in en, ko, ja, zh, es, de, padded to `--size` notes (seed 0); test split; 3 query kinds x 3 query authors | one gold note per query; its cross-language siblings are removed before scoring |
| `longmemeval-s` | `longmemeval_s_cleaned.json` from Hugging Face (`xiaowu0162/longmemeval-cleaned`) | one document per haystack session (its user turns joined by a space); gold = sessions whose id contains `answer` and that hold a user turn marked `has_answer`; abstention and no-target questions are not scored, as in the official `src/retrieval/run_retrieval.py` |

LongMemEval_S is large and is downloaded once into `~/.cache/birkin-mnemosyne/leaderboard`:

```bash
python benchmarks/leaderboard/harness.py fetch          # prints the cached path and its SHA-256
python benchmarks/leaderboard/harness.py run --track longmemeval-s --system mnemosyne-core
python benchmarks/leaderboard/harness.py run --track longmemeval-s --system bm25-plain --data /path/to/longmemeval_s_cleaned.json
```

## Metrics

All at k = 10, computed by the harness from each system's ranked ids.

- `r@n`: any gold document in the top n (LongMemEval's `recall_any@n`)
- `r_all@n`: every gold document in the top n (`recall_all@n`)
- `mrr`: 1 / rank of the first gold document
- `ndcg@10`: binary gains; the ideal ranking puts min(|gold|, 10) gold
  documents first

On ML6 every query has one gold note, so `r@n` equals `r_all@n`. The
mnemosyne row can differ from `benchmarks/retrieval/bench_retrieval.py` by
a query or two per language: notes are written under neutral file names in
corpus order, and the harness orders exact score ties by document position (the
library itself follows the directory listing, which differs between file
systems), so results match on every platform.

## Systems

| Name | What it is |
|---|---|
| `mnemosyne-core` | this library's default search over a real vault on disk |
| `mnemosyne-semantic` | the optional semantic mode; needs `pip install "birkin-mnemosyne[semantic]"` and `python -m birkin_mnemosyne.semantic` |
| `bm25-plain` | Okapi BM25 with `rank_bm25`'s `BM25Okapi` defaults over lower-cased `\w+` tokens, no CJK segmentation: a neutral lexical reference |

Documents reach mnemosyne as `dNNNNNN.md` files, never under their ids, so an
id such as `answer_...` cannot be matched by a query.

### Adding a system

Write a class built with no arguments:

```python
from systems import Doc   # Doc(id, text, title="")

class MySystem:
    name = "my-system"

    def index(self, docs: list[Doc]) -> None: ...      # replaces any earlier index
    def search(self, query: str, k: int) -> list[str]: ...   # doc ids, best first
    def describe(self) -> dict: ...                    # version and settings, stored in the result
    def close(self) -> None: ...                       # optional
```

Then run it by import path, with the module on `PYTHONPATH`:

```bash
python benchmarks/leaderboard/harness.py run --track ml6 --size 1000 --system my_module:MySystem
```

The system never sees gold labels or query metadata, and `index` is called
again for every LongMemEval question.

## Reported numbers

[reported.json](reported.json) lists numbers that other projects publish and
this harness has not reproduced. Each entry needs a source that states the
metric; LEADERBOARD.md marks those rows "Reported, not reproduced". A
reported number moves to a measured row only when an adapter for that system
is committed and its result file is in `results/`.
