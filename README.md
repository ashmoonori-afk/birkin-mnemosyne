![birkin-mnemosyne - tiny multilingual memory for agents: three note cards linked by glowing threads to a search lens](https://raw.githubusercontent.com/ashmoonori-afk/birkin-mnemosyne/main/docs/assets/hero.png)

# birkin-mnemosyne

[Landing page](https://birkin-mnemosyne.vercel.app)
[![ashmoonori-afk/birkin-mnemosyne MCP server](https://glama.ai/mcp/servers/ashmoonori-afk/birkin-mnemosyne/badges/score.svg)](https://glama.ai/mcp/servers/ashmoonori-afk/birkin-mnemosyne)

birkin-mnemosyne is local Markdown memory for personal agents: multilingual
BM25 retrieval, usage-driven decay and zone priorities, plus provider-portable
curation whose file operations are bounded by a deterministic executor. The
core has zero runtime dependencies and needs no model or API key to store or
search notes. Notes stay readable, greppable and diffable; an optional MCP
server connects the vault to agent clients, and an opt-in semantic mode adds
meaning-based retrieval.

## 0.9.1: safer updates, and Hermes can correct a note

An update no longer cuts the text of a hand-written note, and it keeps header fields such as `aliases` or `status` that you added yourself. Creating a note through Hermes can no longer overwrite one you have. Hermes can now append to and replace a note, widen a search and register a note in the INDEX. `mnemosyne doctor` reports the health of a vault, and an optional SQLite store keeps the same notes in one file. See the [release notes](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/releases/0.9.1.md), including who should check their notes.

## 0.9.0: reversible note cleanup in Hermes

The Hermes provider adds `birkin_memory_forget` and `birkin_memory_restore`: both preview by default, move a note to or from `_archive` only with `confirm=true`, and never delete files. Recall and ranking are unchanged, and the Hermes provider still needs no API key or network call.

## 0.8.0: opt-in cross-language recall.

Set `MNEMOSYNE_RERANK_API_KEY` and `recall()` (and the MCP tool `memory_kibitzer_candidates`) reorders candidates with a hosted judge; translated query views also need `MNEMOSYNE_RERANK_TRANSLATOR`. In the research setup, which used translated views, Hit@5 on 1,432 unseen questions in six languages rose from 298 to 1,028 (3.45x, October 25, 2026, PR #91); the key-only setup was not measured. It costs an estimated $0.0081 and about 4 s per query; without a key, or with `MNEMOSYNE_RERANK=off`, recall stays local as before.

## 0.7.1: nested folders and terminal reads

Visible Markdown notes are discovered recursively, including nested imports
and folders with spaces or Unicode names. Hidden files, cache folders and
links remain excluded. Zones use the complete relative parent; archive moves
keep the original subpath, and checked undo restores exact paths and bytes.
In 0.7.1, duplicate filename stems selected only the newest file; 0.7.2 retains
the other files under path keys.

The published package also includes read-only `search`, `list` and `show`,
repeatable CLI label filters, `--version`, and journaled `undo`. Terminal and
MCP commands share the documented vault defaults. These changes do not add
a model requirement or turn labels into ranking terms.

## Install

Requires Python >= 3.10. Install from PyPI:

```bash
pip install "birkin-mnemosyne==0.9.1"
```

From a checkout, the existing development and benchmark commands are:

```bash
pip install -e .                 # standard-library-only core
pip install -e ".[dev]"          # pytest, ruff
pip install -e ".[bench]"        # fastembed, numpy: embedding baselines only
pip install -e ".[mcp]"          # official MCP SDK and server
pip install -e ".[semantic]"     # optional meaning-based retrieval
```

The extras are optional. `[bench]` reproduces embedding baselines; it does
not enable semantic retrieval. See below for explicit semantic preparation.

## Quick start for agent users

The commands below ship in 0.9.1. Install the published MCP extra to connect
your agent; a source checkout is not required.
Give your coding agent a memory, then check from a terminal what it stored:

```bash
pip install "birkin-mnemosyne[mcp]==0.9.1"
claude mcp add --scope user mnemosyne -- mnemosyne-mcp --vault ~/mnemosyne

# Start a new agent session and ask it to remember a note titled
# "Release checklist" before inspecting that note below.
mnemosyne --version
mnemosyne --vault ~/mnemosyne search "release checklist"
mnemosyne --vault ~/mnemosyne list
mnemosyne --vault ~/mnemosyne show release-checklist
```

Other clients (Claude Desktop, Cursor, Codex CLI, IDEs) are in the
[MCP server section](#mcp-server-claude-code-claude-desktop-codex-cli-cursor).
`search`, `list` and `show` print JSON with the same fields as the MCP tools
`memory_search`, `memory_list` and `memory_get_note`. They are read-only:
they never count as a use, so they do not change usage ranking. `show` exits 1
when the note does not exist; a vault directory that does not exist exits 2 and
is not created.

For label-aware recall, add `--label namespace:value` to `search` or `list`.
Repeat `--label` to require every label (AND). Filtering happens before ranking
or pagination; `list` reports `label_counts` for all matching notes, not just
the returned page.

Since 0.9.1 there is also a read-only `mnemosyne doctor` health report, and
`mnemosyne search` accepts repeatable `--synonym`, `--keyword` and `--related`
flags plus `--note-line`.
It also accepts `--temporal`, `--anchor` (alias `--time-anchor`) and the four
date filters below; see
[Temporal retrieval and date filters](#temporal-retrieval-and-date-filters-opt-in).
`doctor` reports note counts, INDEX routes, capacity and stale notes as JSON
and includes a read-only `supersession` section (count, legacy-marker count
and integrity issues). It exits 1 when an enabled INDEX has orphans, dangling
routes or integrity errors, or a capacity budget or supersession integrity
issue is present. The search flags use the same
optional widening described under
[Widen a query at search time](#widen-a-query-at-search-time-optional).
`--graph` opts into the structural expansion described under
[Wiki-link graph expansion](#wiki-link-graph-expansion-optional).

User-provided Markdown extensions are case-insensitive (`.md`, `.MD`, `.Md`);
imports also recognize `.txt` and `.json` without regard to extension case.
Original filenames and source bytes are retained. Hidden dot files remain
outside ordinary recall, including files inside a visible zone.

Every `mnemosyne` command finds its vault the same way: `--vault` (before or
after the command name), else `$MNEMOSYNE_VAULT`, else
`~/.birkin-mnemosyne/vault`, the same default as `mnemosyne-mcp`. Only `init`
falls back to the current directory instead. `~` is expanded even when the
shell leaves it quoted. Set `MNEMOSYNE_VAULT` once and the terminal and the
MCP server use the same vault without repeating `--vault`.

## First run

From v0.7.0, `mnemosyne init` previews first-run organization
without changing any files. It works offline with the standard-library-only
core and needs no model or API key:

```bash
mnemosyne init --vault my_vault
mnemosyne init --vault my_vault --apply

# Optional external Markdown import: keep the option when applying its plan.
mnemosyne init --vault my_vault --import ./markdown_export
mnemosyne init --vault my_vault --import ./markdown_export --apply
```

Without `--vault`, `init` uses `$MNEMOSYNE_VAULT` when it is set, otherwise
the current directory; the JSON output's `vault` key names the absolute
directory it acted on. The existing
`mnemosyne-index --vault my_vault init` command uses the same dispatcher.
The JSON output lists the plan and reports notes, topics, INDEX token
estimates, warnings, and verification status. A preview says `planned`;
an applied run independently verifies the resident INDEX and checks drift.
This does not claim that every note fits into one startup bundle.

Initialization reports duplicate and possible overlap/conflict candidates,
but never chooses a winner, merges, archives, or deletes notes. It completes
missing `title`, `type`, and `tags` through the existing byte-exact review
journal, preserving existing fields and body bytes; ambiguous headers and
bytes bound by split receipts are retained with warnings. If the output has
an `undo_transaction`, run
`mnemosyne --vault my_vault undo --transaction <undo_transaction>` (or call
`Consolidation(vault).undo(transaction_id)` or the `memory_review_undo` tool)
to restore the original source images. The same command undoes an applied
handoff fold or review answer. Added imports, topic catalogues, and INDEX routes remain after undo.

Topic documents are deterministic source-link catalogues, grouped by tag,
source directory, or note type. Every source stays routed alongside its
catalogue. Existing aliases are retained; large INDEX views use the existing
complete topic map or warn about the UTF-8-bytes/4 budget without dropping
routes. `--max-tokens` changes that warning budget. Unchanged reruns reuse
outputs and create no additional journal. Changed destinations are refused
rather than overwritten; an unfinished journal requires checked recovery.

## 30-second usage

```python
from birkin_mnemosyne import VaultMemory

mem = VaultMemory({"vault_path": "my_vault"})
mem.write_note(
    "Ingress DNS",
    "nginx ingress resolves service DNS; allow HTTPS through the firewall.",
    zone="devops",
)
for hit in mem.dex.search("ingress dns"):
    print(hit)
# Reinforce the note your agent actually used, not every search candidate.
mem.dex.record_access("ingress-dns")
```

For an existing vault, use `Mnemosyne("my_vault")`, call `refresh()`, then
`search(query)`. Unicode normalization, accent folding, Latin prefix stems,
and Hangul/Han/kana bigrams support multilingual lexical matching. File
changes refresh the index: notes written through the library are searchable
at once, and `search()` looks for edits made outside it (for example in
Obsidian) at most once every 2 seconds (`refresh()` looks immediately). The
compressed cache is rebuildable, while usage
history persists separately. Usage decay and zone activity adjust ranking.

### Widen a query at search time (optional)

Matching is lexical, so a question worded differently from the note can miss
it. A host model can widen its own query when it searches. Nothing is stored,
the index is untouched, and a search without `expansions` ranks as before:

```python
mem.search(
    "why can't the pods find each other by name",
    expansions={
        "synonyms": ["service discovery", "name resolution"],  # weight 0.75
        "keywords": ["Namensauflösung", "Dienst"],   # 0.75: your other language(s)
        "related": ["ingress", "firewall"],                    # 0.4
        "note_line": "The ingress resolves service DNS names.",  # 0.4
    },
)
```

The query's own words weigh 1.0, and a note that contains all of them stays
first. Over MCP the same four fields are parameters of `memory_search`; since
0.9.1 `mnemosyne search` also accepts them as repeatable `--synonym`,
`--keyword` and `--related` flags plus `--note-line`. On
the benchmark's test split at 10,000 notes, expansions written by two models
that saw only the question moved paraphrase MRR from 0.204 to 0.981 and
0.952. Questions and expansions are both model-written, so read that as an
upper bound: see
[Search-time query expansion](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/RESULTS.md#latest-main-replay-2026-10-11).

### Wiki-link graph expansion (optional)

Retrieval can optionally follow the vault's own `[[wikilinks]]` as a third,
deterministic structural arm. It is off by default: without `graph=True`
(or `graph: true` / `--graph`), search returns exactly the same payloads,
scores and order as before. This is not a semantic entity graph: no model,
embedding or network is involved, and the graph is read from the index without
ever writing notes or stored links.

```python
for hit in mem.search("quokka habitat", graph=True):
    print(hit["title"], hit.get("retrieval"))
```

How it ranks (constants live in
[`graph_retrieval.py`](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/birkin_mnemosyne/graph_retrieval.py)):

- Seeds are the top `GRAPH_SEED_LIMIT=8` lexical candidates. No lexical seed
  means no graph results are invented. Outgoing and incoming links of active
  notes are followed for at most `GRAPH_DEPTH=2` hops; each hop after the
  first multiplies the path score by `GRAPH_HOP_DECAY=0.5`, and multiple seed
  paths to the same note accumulate.
- Manual links (handwritten `[[links]]`, `write_note(links=...)`, `add_link`
  and explicit curation `link` ops) and legacy links weigh
  `GRAPH_MANUAL_WEIGHT=1.0`. Dense zone links generated by curation going
  forward carry the HTML comment marker `<!-- birkin:auto-link -->` and weigh
  `GRAPH_AUTO_WEIGHT=0.25`. Legacy dense links written before the marker are
  indistinguishable from handwritten links and keep the normal 1.0 weight;
  existing files are never rewritten to classify them. The marker is
  provenance only: it stays in the Markdown file and in full note reads, but
  `scoring_text` removes it before indexing, so its words never enter terms,
  document length, summaries, search snippets or semantic vectors. Other
  HTML comments and the wikilinks themselves remain searchable; searching
  `birkin` or `auto link` does not match tagged notes.
- Expansion is bounded: at most `GRAPH_MAX_FANOUT=32` strongest neighbours per
  node, `GRAPH_MAX_FRONTIER=64` frontier nodes and
  `GRAPH_MAX_CANDIDATES=64` returned candidates, with deterministic
  tie-breaks. Cycles cannot loop.
- The graph ranking is fused by reciprocal-rank fusion with weight
  `GRAPH_WEIGHT=0.5`, below the lexical weight 1.0 and beside the optional
  semantic vote (`SEM_WEIGHT`), because there is no reranker for graph-only
  hits. A graph-only hit gets a positive RRF score, never zero. Notes holding
  every original query unit keep their full-cover pin and lexical order ahead
  of graph-only neighbours.
- Only notes that would be visible and label-eligible for that search are
  traversed or returned: `zone`, `include_archive`, expiry, `labels` and the
  supersession exclusion are honored by default. Superseded notes are not
  graph seeds or graph-only neighbours unless `include_superseded=True`; when
  included they carry their status fields alongside `retrieval`. The graph
  never bypasses these filters.

With `graph=True` each hit adds a `retrieval` object only then:
`lexical_rank`, `graph_rank`, `graph_score`, `graph_hops` and `graph_from`
(`null` for fields that do not apply to that hit). Over MCP pass
`"graph": true` to `memory_search`; over Hermes pass `graph=true` to
`birkin_memory_search`; the CLI flag is `mnemosyne search "query" --graph`.
The option is a strict boolean at each host boundary. Recall token budgets
count the added `retrieval` metadata automatically because they measure the
complete hit.

This is an opt-in structural expansion, not a claim of improved recall from
vendor data. The default retrieval benchmark corpus has no wikilinks, so
`benchmarks/retrieval/bench_graph.py --graph` reports the same MRR/R@5 for
`bm25` and `bm25-graph` there (no delta expected). The deterministic fixture
in `tests/test_graph_retrieval.py` shows a graph-only neighbour found with
`graph=True` and absent with `graph=False`, with exact-match order preserved.

The maintainer independently measured the same 972 ML6 test questions with
links added (maintainer measurement on the same 972 ML6 questions, not our
benchmark run and not a universal guarantee): at 1,000 notes graph on matched
graph off with no links (`0.712` R@5); with three topical links per note it
moved R@5 from `0.710` to `0.721` and MRR from `0.636` to `0.650`; with three
random links per note R@5 went from `0.713` with graph off to `0.710` with
graph on. Turning graph on raised query latency from about `1.1` ms to `10.4`
ms at 1,000 notes and from `39` ms to `108` ms at 10,000 notes. The gain is
small and depends on links being topical. Caching adjacency between queries
is a possible follow-up, not implemented here.

### Recall token budget (optional)

Ranked recall can carry an optional deterministic token budget. It is off by
default: without `max_tokens`, every surface returns exactly the same payload
and ordering as before. The estimate is the repository's declared
`ceil(UTF-8 bytes / 4)` over each complete returned hit's canonical JSON
(sorted keys, compact separators, UTF-8), metadata included rather than only
its snippet. It is a conservative byte-based estimate, not a model tokenizer.
Rank order is preserved and every returned hit stays whole: a hit that does not
fit the remaining budget is skipped so a smaller later hit can still be
included; if no hit fits, the top-ranked hit is returned whole and marked
`over_budget`. `budget` metadata reports `max_tokens`, `used_tokens`,
`omitted`, `truncated` (`omitted > 0`), `over_budget`
(`used_tokens > max_tokens`) and `estimator` (`ceil(UTF-8 bytes / 4)`).

- MCP `memory_search` accepts optional `max_tokens` (strict integer
  1-200000). Omitted or null returns exactly `{"results": hits}`; a set budget
  adds `budget` metadata and keeps only the packed hits.
- CLI `mnemosyne search "query" --max-tokens N` adds the same `budget` object
  to its printed JSON only when the flag is set (1-200000; invalid values exit
  2). Without it the payload keys and results are unchanged.
- Hermes `birkin_memory_search` accepts optional `max_tokens` (integer or
  null, 1-200000). It adds `budget` only when set; omitted or null returns the
  unchanged `{"success": true, "results": hits}` shape. The JSON schema keeps
  `additionalProperties: false`.
- The legacy Hermes ranked lexical prefetch (only when no managed INDEX is
  enabled and no handoff context exists) opts in separately with
  `VaultProvider(prefetch_max_tokens=N)` or the environment variable
  `MNEMOSYNE_PREFETCH_MAX_TOKENS=N`. The constructor keyword takes precedence,
  and invalid values (including invalid environment text) raise `ValueError`
  when the provider is constructed. When packing omits hits or returns an
  over-budget top hit, a visible trailer follows the valid JSON hits:
  `\n[recall budget: estimated_tokens=<used>, max_tokens=<budget>, omitted=<count>]`.
  Unset, or when every hit fits, the prefetched string is byte-for-byte
  unchanged.

The budget never applies to complete reads. Startup bundles, resident or topic
INDEX views, the INDEX returned by registration, and handoff prefetch remain
complete and warn rather than truncate. In particular, Hermes `prefetch` keeps
the complete `StartupReader` bundle when a managed INDEX is enabled and the
complete handoff bundle when handoff context exists, even if
`prefetch_max_tokens` is set. For a bounded ranked view use `max_tokens` on
search, or rely on the host's spill handling for oversized complete bundles.
See the [Hermes recall budget details](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#optional-recall-budget).

For Python callers, the same pure deterministic packer is available directly:

```python
from birkin_mnemosyne.token_budget import canonical_json_tokens, pack_items

packed = pack_items(hits, max_tokens=500, cost=canonical_json_tokens)
print([hit["slug"] for hit in packed.items], packed.metadata())
```

### Temporal retrieval and date filters (opt-in)

Retrieval stays lexical by default. Two deterministic, opt-in additions let a
caller query by calendar date with the standard library only, no model and no
natural-language understanding.

**Structured date filters.** `Mnemosyne.search` and `VaultMemory.search`
accept optional `created_after`, `created_before`, `updated_after` and
`updated_before`; MCP `memory_search`, Hermes `birkin_memory_search` and CLI
`mnemosyne search --created-after/--created-before/--updated-after/--updated-before`
forward them. Each is a strict `YYYY-MM-DD` string and an inclusive bound on
the UTC calendar date of the note's `created` / `updated` frontmatter: a plain
date keeps its day, a timestamp is normalised to UTC first, and a naive
timestamp counts as UTC. An offset ISO datetime whose UTC conversion would
leave `0001-01-01..9999-12-31` (for example `0001-01-01T00:00:00+09:00` or
`9999-12-31T23:59:59-09:00`) is treated as missing/malformed rather than
raising, so that note never matches a date filter or the temporal arm and
never crashes plain, temporal or filtered search. Bounds are ANDed with each
other and with labels,
zone, archive, expiry and superseded state, and applied before any candidate cut — including
the semantic engine's top-100 cut, so older high-scoring notes above the one
recent match cannot hide it. The same visibility and eligibility rules
(labels, date bounds, archive scope/`include_archive`, expiry, zone and
superseded state, excluded by default unless `include_superseded=True`) filter
lexical, semantic and temporal candidates before each leg's cut: archived,
expired, superseded or out-of-zone notes never consume candidate slots and hide a visible
result. A note whose
relevant field is missing or malformed never matches a requested bound. A
non-string, malformed or non-existent date raises `ValueError` in the core
before any index refresh or lookup; MCP, Hermes and the CLI reject it as a
tool error / exit 2 before searching. Bounds alone are eligibility filters,
not a temporal arm: they never change scores or tie rules among eligible notes
(for example, excluding newer notes with `updated_before` keeps the existing
lexical order among what remains). With no bound the search payload and
ordering are exactly as before.

Plain lexical search with no temporal request, date bounds, semantic/graph
arm or expansions keeps a cut-first fast path: cheap label and supersession
eligibility is applied before the `CAND` cut, archive/expiry/zone visibility
is checked only on the cut candidates, and the pool widens in `CAND`-sized
batches only when fewer visible hits than requested survive. Normal plain
queries therefore match main's results, scores, order and visibility-check
count, while an active note ranked behind archived/expired/out-of-zone noise
is still recovered.

**Temporal arm.** Pass `temporal=True` (MCP/Hermes `temporal: true`, CLI
`--temporal`) to add an opt-in temporal leg fused by reciprocal rank fusion.
The query is scanned case-insensitively with word boundaries for only these
English and Italian expressions, relative to an anchor calendar date:

| Query text | Inclusive window |
|---|---|
| embedded ISO date `YYYY-MM-DD` | that single day |
| `today` / `oggi` | anchor day |
| `yesterday` / `ieri` | day before the anchor |
| `this week` / `questa settimana` | Monday through Sunday of the anchor week |
| `last week` / `settimana scorsa` | Monday through Sunday of the previous week |
| `last N days` / `ultimi N giorni` | N calendar days ending on the anchor day, N in 1..365 only |
| `this month` / `questo mese` | anchor calendar month |
| `last month` / `mese scorso` | previous calendar month |

Weeks start on Monday and months are real calendar months (leap days
included). If several expressions appear, the earliest in the query wins; at
the same position the longer phrase wins. A non-existent ISO date, a
non-integer or out-of-range N, or any wording outside this list produces no
window. This is phrase recognition, not full natural-language temporal
understanding: for example `a few days ago`, `in March` and `l'altro ieri`
are not interpreted. `time_anchor` (core: date, datetime or ISO string;
MCP/Hermes/CLI: ISO date or datetime string; CLI `--anchor` / `--time-anchor`)
lets the host pass a trusted reference instead of `now`; aware datetimes are
converted to UTC and naive ones count as UTC. The anchor only drives temporal
phrase parsing; `now` remains the ranking clock. With `temporal=True` but no
recognised phrase there is no temporal arm, and scores, order and payload are
identical to the default search.

A recognised phrase whose calendar arithmetic would leave
`0001-01-01..9999-12-31` raises `ValueError` — for example
`time_anchor="0001-01-01"` with `yesterday` or `last week`, or
`time_anchor="9999-12-01"` with `this month`. MCP maps this to a tool error,
Hermes to an invalid-argument error and the CLI exits 2 before searching; it is
never wrapped to a wrong date or silently dropped. Normal windows on
representable boundary days (for example `today` at either date extreme) still
work. An offset `time_anchor` string or aware datetime whose UTC conversion
leaves that range (for example `0001-01-01T00:00:00+09:00` or
`9999-12-31T23:59:59-09:00`) raises a clear `ValueError` as well, even with
`temporal=False`, because the anchor is validated before phrase parsing; MCP
maps it to a tool error, Hermes to an invalid-argument error and the CLI exits
2 without a traceback. Normal offsets and naive datetimes are unchanged.

When a window is detected, active and visible notes (honouring labels, zone,
archive scope/`include_archive`, expiry and any date filters) whose `created`
or `updated` UTC date lies inside the inclusive window form the temporal
ranked list. A note's `temporal_date` is the newest of its in-window
`created`/`updated` dates; the leg orders newest `temporal_date` first, breaks
ties by key ascending, and is capped at `FUSE_DEPTH=100` after eligibility.
That list becomes another RRF leg beside lexical (weight 1.0), the optional
semantic leg (0.4, or 1.0 for mostly Han/kana queries) and the optional graph
expansion arm (`GRAPH_WEIGHT=0.5` when `graph=True`), with
`TEMPORAL_WEIGHT=1.0` equal to the lexical vote. Temporal-only hits (notes
with no query term) therefore get an RRF score and can be returned only when
`temporal=True`; they never bypass labels, zone or date filters. Notes that
hold every original query unit keep their exact full-lexical-cover pin ahead
of temporal-only or semantic-only hits. Date filters alone never activate
this arm, and unlisted query wording never invents a date.

When a window is detected, every returned hit gains `temporal_rank` (1-based
position in the capped temporal leg, or `null` for a hit that came only from
another leg), `temporal_date` (ISO date or `null`) and `temporal_window`
(`{"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}`, inclusive). When the arm is
off or no window was detected these fields are absent, so existing payloads
are byte-for-byte unchanged. `VaultMemory.search`, `FileStore.recall`,
`SqliteStore.recall`, `ReadOnlySqliteStore.recall`, MCP `memory_search`,
Hermes `birkin_memory_search` and CLI `mnemosyne search` forward the same
options; optional token budgets count the complete temporal hits, added
fields included. Search and the temporal arm never record a use.

An opt-in synthetic micro-benchmark (240 generated notes, 17 supported time
queries whose words never occur in note text) measured the default arm at 0
hits for all 17 queries and the temporal arm at 132 hits for all 17, all
inside their expected windows. That only shows the mechanism on a fixture,
not real-vault quality, and is not a vendor comparison; see the
[temporal micro-benchmark notes](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/temporal/README.md).

## Cross-language recall reranking (hosted, on when you set a key)

Recall can find notes written in another language than the question. When you
configure a decision-model key, `KibitzerAdapter.recall()` and the MCP tool
`memory_kibitzer_candidates` rerank automatically. Without a key nothing leaves
the machine and you get the usual BM25 ranking. `select()`, `search()` and the
stdlib core never call a model.

```bash
export MNEMOSYNE_RERANK_API_KEY=...        # OpenGateway key; turns the rerank on
export MNEMOSYNE_RERANK_TRANSLATOR=api     # optional: English and Korean query views
export MNEMOSYNE_RERANK=off                # explicit off switch; wins over the key
```

```python
from birkin_mnemosyne import KibitzerAdapter

result = KibitzerAdapter("my_vault").recall("클러스터 오토스케일러는 언제 노드를 추가하나요?")
print(result.selector, result.fallback)    # "crosslingual-rerank", None when it ran
for hit in result.candidates:
    print(hit.path, hit.score)             # lower score is better
```

| Setting | Effect |
|---|---|
| `MNEMOSYNE_RERANK_API_KEY` | Enables the hosted judge (`sionic-ai/jev-omni` on OpenGateway). The generic `OPENGATEWAY_API_KEY` is ignored on purpose, so a key exported for another tool never starts sending notes. |
| `MNEMOSYNE_RERANK_TRANSLATOR` | A `get_completer` provider (`claude`, `codex`, `api`, `gemini`, `local`) that writes English and Korean views of the query. The measured configuration used views; without this setting the rerank uses the original query only, which was not measured. |
| `MNEMOSYNE_RERANK=off` | Off switch (`0`, `false` and `no` also work). Nothing is sent and no warning is logged. `recall(rerank=False)` turns it off for one call. |
| `MNEMOSYNE_RERANK_TIMEOUT` | Seconds per judge request; default 30. |

You can also pass a client in code: `KibitzerAdapter(vault, decide=..., complete=...)`.

**When it falls back.** `recall()` returns the BM25 ranking and says why in
`result.fallback`:

- `no-key`: no key configured. One warning per adapter.
- `error`: a judge or translation request failed, timed out or broke the
  response contract, or a setting is invalid. One warning for that call. A
  partial rerank is never returned, and queued requests are cancelled after
  the first failure.
- `off` or `disabled`: the off switch is set. No warning.
- `limit`: the rerank keeps five notes, so a limit above 5 uses BM25 without
  any request.

`select_crosslingual(query, decide=..., views=...)` stays available when you
want the strict form that raises `RerankError` instead of falling back.

**What is sent.** Only the original query and, for each candidate note, its
description and a 1,500-character excerpt go to the judge. Translation
requests send the query only. Notes in `system/`, `_archive/`, expired notes
and surfaced or excluded paths are removed before anything is sent, and
secret-looking strings are redacted as in normal recall. There is no automatic
retry.

**How it ranks.**

1. Take the top 32 notes for the original query and each translated view,
   once with BM25 and once with TF-IDF cosine. Keep the original query's notes
   first and drop repeats.
2. Score every card with the judge in packets of at most 8. The judge sees
   only the original query.
3. Average the two retrievers' scores and keep five notes.
4. Compare every pair of the five in both orders and sort by the summed,
   order-symmetrised preference. Exact ties keep the step-3 order.

At most five judge requests run at once, as in the study.

**Confirmed result (unseen holdout, October 25, 2026).** The research harness
ran this method once on 1,440 new questions in six languages (zh, ja, ko, es,
fr, en; half native, half cross-language). The question IDs and texts do not
overlap any question used to choose the method. Before scoring, two source
questions whose translations failed the quality check were removed with all
their copies: 8 cases per arm, leaving **1,432 of 1,440** and slightly unequal
language counts. A relevant document was among the first five candidates for
**1,028 questions, up from 298** for the installed Kibitzer recall. The
equal-language average went from 20.8% to 71.8%: **3.45x, grouped 95% interval
3.14-3.81**. The preregistered rule (at least 3x, lower bound at least 3x, no
language or native subset falling) passed in all six languages.

| Query language | Before | After |
|---|---:|---:|
| zh | 38/239 | 151/239 |
| ja | 52/239 | 172/239 |
| ko | 75/238 | 184/238 |
| es | 46/239 | 176/239 |
| fr | 25/239 | 156/239 |
| en | 62/238 | 189/238 |

Read these limits with the result: the metric is whether a relevant document
is among five candidates, not answer accuracy. The questions are new, but the
documents come from the same public corpus family, and 64 questions share an
article with earlier questions. The numbers come from the research harness.
Replaying its 58,498 saved judge answers through this package's card, packet,
merge and pairwise code reproduced the same five notes in the same order for
all 1,432 questions, with no request differing byte for byte. Retrieval is
not covered by that check: the package uses its own tokenizer, while the study
used the research retrievers.

An earlier result on 2,400 questions (485 to 1,602, 3.30x, interval
3.05-3.58) reused questions while the method was being chosen, so it is
selection evidence, not confirmation. On older top-2 checks the method reached
452/524 (floor 425), SciFact 231/300 (floor 224) and Korean MIRACL 137/213
(floor 107); the earlier method without the pairwise step scored 142 on that
Korean set but failed SciFact.

**Cost and latency.** A query makes `ceil(n_bm25/8) + ceil(n_cosine/8) + 20`
judge requests, about 41 on the holdout (21 pointwise, 20 pairwise). The judge
cost averaged **$0.0081 per query** (estimate from token counts at
$0.0000000378 per input token, not an invoice). The two translation requests
are billed by your translation provider. Measured judge requests took 0.77 s
(pointwise) and 0.20 s (pairwise) on average. With five in flight that is
roughly 4 s per query before translation, about 20 s if run one at a time.
That is an estimate from request timings, not a measured end-to-end time for
this module.

## Always-loaded memory INDEX (opt-in)

Keep a complete **when to read -> which document** map available from startup
context, then open the details only when needed. The INDEX is available from
v0.6.0. Task-bound reads and the two-level topic map described below are
available from v0.7.0.

```python
from birkin_mnemosyne import MemoryIndex

# Register an existing note, such as the one created in the example above.
index = MemoryIndex("my_vault")
index.register("Ingress DNS", "devops/ingress-dns.md")
print(index.render())                 # complete always-loaded map
opened = index.open("Ingress DNS")     # exact trigger; complete document
```

The `.mnemosyne-memory-index/` directory is the opt-in marker. A vault
without that directory keeps its legacy behavior. Managed startup/digest/host
surfaces retain the complete resident map. Over-budget reads warn but never
remove a route or topic. There is no INDEX removal, expiry, or automatic cleanup
operation. Hosts should retain `required=True` or `--require-memory-index`
across restarts and re-read the complete INDEX after context compaction.
Exact triggers are reliable; lexical matching and BM25 fallback are not
semantic guarantees.

From v0.7.0, task-bound reads let a host call
`StartupReader("my_vault").read([], task="Check Ingress DNS")` before acting.
They return every lexically matched document in full, without the optional
lookup's top-k cutoff or search fallback. Pass the same `task` to
`memory_startup_read` / `memory_startup_verify` over MCP; indexed Hermes
`prefetch` uses this path automatically. See the usage guide below for the
lexical limits and complete-read failure behavior.

From v0.7.0, the renderer also chooses between a flat INDEX and a smaller two-level
topic map. Topics follow complete parent-directory paths; every route remains
in its complete topic view. `index.read(topic="dir:devops")` and MCP
`memory_index_read(topic="dir:devops")` expand that topic. Task-bound startup
automatically includes matched topic views and their documents from one
routing snapshot. Same-document aliases share a label only when shorter;
no condition or target is removed. The selected layout uses the declared
bytes/4 estimate, not a model-specific tokenizer.

Use `.render()` or `view.context` for compact resident text. The default
`read().entries` still returns all original mappings; its complete structured
result is not claimed to have the same cost as the resident text.

```bash
mnemosyne-index --vault my_vault check
mnemosyne-index --vault my_vault split handoff.md          # read-only preview
mnemosyne-index --vault my_vault split handoff.md --apply  # explicit migration
```

The splitter preserves every source byte and prints a complete per-line
coverage table. The checker reports orphans, dangling routes and lost
coverage. MCP exposes `memory_index_register`, `memory_index_read`,
`memory_open_trigger`, `memory_index_check`, and `memory_index_split`.
Keep `.mnemosyne-memory-index/` and `.mnemosyne-reviews/`, including captured
source revisions, when backing up a vault.

The latest public replay on **2026-10-11**, main `876ad40`, reduced the
fictional large-note whole startup payload from **45,128 to 1,297 o200k_base
tokens**. The resident INDEX alone is 144 tokens; all 30 routes and 155,749
source bytes remain intact. Separate frozen Sol and Claude answer sets both
stay at **12/12**, not an accuracy gain. Small-note combined task costs are
199-221 tokens for Sol (12/12 cost more than the full original) and 229-432
for Claude (0/12 cost more). These are separate measurements, not task
accuracy on the large corpus.

| Current public task-delivery replay | Result |
|---|---:|
| Positive tasks with complete required bodies | 12/12 |
| Negative tasks correctly empty | 4/4 |
| All tasks with byte-exact bodies and fresh verification | 16/16 |
| Extra document deliveries | 1 |
| Grown fixture whole startup / resident INDEX, o200k_base tokens | 1,036 / 814 |

The grown fixture preserves all 480 routes across 240 documents and 12 topics.
These are mechanical delivery checks, not model obedience or semantic
precision.

The separately measured **2026-10-11 replacement private snapshot** published
only as anonymous aggregates has startup **2,193 -> 2,193** and full-run
**211,935 -> 177,359** o200k_base tokens over 26 tasks (16.3% less).
Complete delivery improves **25/26 -> 26/26**, with extra document deliveries
**30 -> 12**. Its full-run sum counts complete task inner contexts, not tool
JSON or JSON-RPC framing. It is a different corpus from the historical
private snapshot and was not rerun for the public replay.

See the [usage and recovery guide](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/memory-index-guide.md) and
[measurements, denominators and regressions](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/memory-index-results.md).

## Deterministic note labels (0.7.0)

Notes can carry readable `namespace:value` labels in their frontmatter
`labels` field, like `project:Infra` or `lang:ko`. Labels are derived
deterministically without a model, an API key or the clock, and are exposed
by storage, search, list and MCP surfaces. Labels are not query
words and never enter the text that scores ranking; tags, titles and bodies
keep being searched exactly as before.

The pure inference/editing boundary lives in `birkin_mnemosyne.labels`
(`read_labels`, `suggest_labels`, `annotate_labels`); `plan_labels` /
`run_labeling` in `birkin_mnemosyne.labeling` are the vault I/O and journal
integration built on it, and write/search integration is on
`VaultMemory.write_note` and `search()`. The pure boundary itself never
imports memory, mnemosyne, memory_index or onboarding.

### Format and normalization

A label is a nonempty namespace and value split at the first colon. Stored
labels are NFC-normalized, trimmed, **namespace-lowercased**, sorted and
deduplicated, while the **value spelling and case are preserved** —
`Project:Zed` stores as `project:Zed`, so distinct project values are never
silently conflated. The namespace is lowercase ASCII `[a-z][a-z0-9_-]*`; the
value must be nonempty and free of control characters. Malformed explicit
labels raise `LabelError` at the boundary instead of being filtered out.

The `labels` field is user-owned: `[]` (an explicit empty field) is owned
too; `labels=None` (or omitting it) keeps existing labels and only infers
deterministic suggestions when the field is absent. An explicit list is a
checked replacement; `[]` clears. Existing valid manual labels are never
rewritten merely to normalize their bytes or ordering. Header editing changes
only the `labels:` field (or adds it), preserving every other byte, comment,
BOM, line ending and body; tags are retained.

### Deterministic suggestions (no model)

Suggestions are inferred from the source bytes and INDEX routing state only
— no provider call and no network request:

- `type`, explicit `zone` or the visible path zone, and explicit `topic`
  metadata; the exact INDEX triggers already routed to the note's path also
  become `topic:` suggestions
- explicit `project`, `people`/`person`, `entities`/`entity` and typed
  wikilinks `[[project:...]]`, `[[person:...]]`, `[[entity:...]]`
- real ISO calendar dates from `created`/`updated`/`date`/`dates` and ISO
  date mentions in the body (`date:YYYY-MM-DD`); the current clock is never
  an inference input
- language — explicit `language`/`lang` wins; otherwise conservative script
  evidence identifies unmistakable non-Latin scripts (Hangul → `lang:ko`,
  kana → `lang:ja`, and so on). **Latin text alone is never proof of
  English**, so unknown Latin text stays without a `lang:` label
- a `type: project` note derives its `project:` value from title/path, and a
  `type: person` note derives `person:` likewise
- the note's folder, as its complete parent path → `zone:`; imported candidates also get the
  original relative path → `source:` and the source format → `format:`

### CLI: preview, apply, replace, undo

`mnemosyne label` only previews by default: it scans without creating a
directory, lock, cache or journal, proposes annotation only where the labels
field is absent, and skips generated catalogues, split receipts, archives and
managed handoffs. Sources and topic documents bound to a split receipt are
also excluded, even when explicitly requested, so original-byte coverage
remains valid. User-owned manual and empty fields are included in the
report but not modified. For a
test vault holding `notes/alpha.md` (`---` / `title: Alpha` / `---` /
`Body of Alpha.`), the read-only JSON report is:

```bash
mnemosyne --vault my_vault label
```

```json
{"mode": "preview", "ok": true, "notes": 1, "changed": 1, "warnings": [],
 "label_counts": [["zone:notes", 1]], "undo_transaction": null}
```

`--apply` holds the shared vault lock, re-checks the captured byte images and
routing against the live vault, and commits only the actual label changes
through the existing review journal. A no-op apply writes nothing and creates
no transaction:

```bash
mnemosyne --vault my_vault label --apply
```

```json
{"mode": "applied", "ok": true, "notes": 1, "changed": 1, "warnings": [],
 "label_counts": [["zone:notes", 1]],
 "undo_transaction": "65c5b7ca23004a5daa41b692f58e7a6e"}
```

Application inserts only the `labels:` line, preserving every other byte:

```markdown
---
title: Alpha
labels: ["zone:notes"]
---
Body of Alpha.
```

Pass that run's `undo_transaction` to the existing shared journal undo — label
apply uses the same `Consolidation.undo` path as handoff folds, so there is no
dedicated undo command:

```bash
mnemosyne --vault my_vault handoff undo --transaction 65c5b7ca23004a5daa41b692f58e7a6e
```

```json
{"transaction_id": "65c5b7ca23004a5daa41b692f58e7a6e", "state": "undone",
 "journal_path": ".mnemosyne-reviews/65c5b7ca23004a5daa41b692f58e7a6e.json"}
```

If a note was edited after apply so the on-disk image differs from the
journaled post-image, undo refuses with `post-image changed; refusing undo`
rather than clobbering the edit.

Repeated `--path` restricts selection; repeated `--label` supplies an
explicit replacement; `--clear-labels` requests an explicit clear.
`--label` and `--clear-labels` are mutually exclusive (exit code 2, nothing
written), and a requested path with no eligible note only warns:

```bash
mnemosyne --vault my_vault label --path notes/alpha.md \
  --label Project:Zed --label Person:Jane
```

```json
{"mode": "preview", "ok": true, "notes": 1, "changed": 1, "warnings": [],
 "label_counts": [["person:Jane", 1], ["project:Zed", 1]],
 "undo_transaction": null}
```

The explicit labels are normalized, sorted and written as the replacement;
applying `--clear-labels` stores `labels: []`, and its undo restores the
previous manual labels byte-exactly.

### init --import: external files and directories

`init --import` accepts one `.md`/`.txt`/`.json` file or one directory
outside the vault. Hidden files, `_archive`, other suffixes and paths that
overlap the vault are excluded or refused. Preview first, apply explicitly;
`--group-by-label` is opt-in:

```bash
mnemosyne --vault my_vault init --import ./markdown_export
mnemosyne --vault my_vault init --import ./markdown_export --apply \
  --group-by-label project
```

- **Markdown** keeps its original bytes; only missing frontmatter fields are
  added. Complete unlabeled Markdown gains labels exactly like vault notes.
- **`.txt`/`.json`** become one lossless candidate each, wrapped verbatim
  inside a backtick fence longer than the longest backtick run in the source
  so the body cannot close it. The original suffix is retained
  (`export.txt` → `export.txt.md`), so formats never overwrite each other.
- Invalid JSON is retained as text with a warning (`invalid JSON retained as
  text`) — never extracted or rewritten.
- Invalid UTF-8, symlinks/reparse points and destinations that collide by
  converted name or Unicode case folding are refused before any plan forms.
- **Source files are never modified**; the raw-source digest and the
  converted-candidate digest are separate. If an owner edits a copy's bytes
  other than its labels after apply, a rerun refuses with `import destination
  changed` and leaves both the original and the edited copy alone. Label-only
  edits are retained. Unchanged reruns create no journal.
- Imported notes get `source:` (original relative path) and `format:` labels;
  Markdown that already has a labels field keeps its manual labels.
- `--group-by-label <namespace>` groups topic catalogues by the
  deterministic lexicographically-first existing value in that namespace,
  else the existing topic; default routing behavior is unchanged.

The report's `label_counts` is a per-note histogram: each normalized label
counts once per note, preserving value case. The following **selected fields
from the preview report** use the `notes/alpha.md` fixture above and three
export files: `x.md` with title `Infra` and type `project`, `notes.txt` with
plain text, and `data.json` containing `{"project": "Infra"}`. The full CLI
report also includes source hashes, routes, mutations and verification fields:
`<digest>` below abbreviates the import's actual 64-character digest.

```json
{"mode": "preview", "ok": true, "notes": 4, "imports": 3, "topics": 3,
 "warning_count": 0, "warnings": [],
 "label_counts": [["format:json", 1], ["format:md", 1], ["format:txt", 1],
   ["project:Infra", 1], ["source:data.json", 1], ["source:notes.txt", 1],
   ["source:x.md", 1], ["type:project", 1], ["type:topic", 3],
   ["zone:imports/init-<digest>", 3], ["zone:notes", 1]],
 "undo_transaction": null}
```

An init `undo_transaction` reverts only the journaled frontmatter/label byte
edits. Imported copies, topic catalogues and INDEX routes are additive and
remain after undo.

### Search and MCP: AND eligibility, ranking unchanged

`Mnemosyne.search` and `Memory.search` accept `labels` with **AND**
semantics: only notes whose stored labels carry every requested label become
candidates, applied **before** any candidate cut or pagination. `None` or an
empty list leaves scoring and ordering untouched; hits carry their stored
labels; a malformed request raises `LabelError` before any lookup and never
broadens into an unfiltered search. Malformed on-disk label metadata indexes
that note as label-less rather than breaking ordinary recall or matching.

```python
from birkin_mnemosyne import Mnemosyne, VaultMemory

mem = VaultMemory({"vault_path": "my_vault"})
mem.write_note(
    "Ingress DNS",
    "nginx ingress resolves service DNS; allow HTTPS through the firewall.",
    zone="devops", labels=["project:Infra", "lang:en"],
)
for hit in mem.search("ingress dns", labels=["project:Infra"]):
    print(hit["title"], hit["labels"])
# ingress-dns ['lang:en', 'project:Infra']

mem.write_note("Deploy runbook", "It rolls out the ingress.", zone="devops")
print([hit["title"] for hit in mem.search("deploy runbook", labels=["zone:devops"])])
# ['deploy-runbook']
```

Over MCP the same filter is a tool argument. `memory_search`'s `labels`
omitted or `[]` means no filter:

```json
{
  "name": "memory_search",
  "arguments": {"query": "ingress dns", "labels": ["project:Infra"]}
}
```

`memory_remember`'s `labels` is `None`/omitted to keep or infer when absent,
`[]` to clear explicitly. This creation example requires a new title:

```json
{
  "name": "memory_remember",
  "arguments": {
    "title": "Ingress DNS",
    "body": "nginx ingress resolves service DNS.",
    "labels": ["project:Infra", "lang:en"]
  }
}
```

`memory_list` applies its `labels` filter before pagination and returns
`label_counts` for the **whole eligible set** — not just the returned page —
alongside the full eligible count, so labels alone can browse the vault:

```json
{
  "name": "memory_list",
  "arguments": {"zone": "devops", "labels": ["project:Infra"]}
}
```

Ordinary search recursively indexes visible Markdown at every depth, including
the copies `init --import` places under `imports/init-<digest>/...`. INDEX
routes still retain each exact relative path and grouped catalogues. Newly
inferred `zone:` labels use the complete parent path; existing manual labels
are retained.

### Hermes

Since 0.9.0 the provider also has `birkin_memory_forget` and
`birkin_memory_restore`, available in primary agent contexts only. Both preview by default
and require `confirm=true` to move a file. Forget uses the core curation safety
gate and archives rather than deletes; restore defaults to inbox.
See [Cleaning up test notes](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#cleaning-up-test-notes)
for the exact-note recipe, safety refusals and undo, and
[Decay changes ranking, not storage](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#decay-changes-ranking-not-storage)
for why an unused test note stays on disk even as its ranking fades.

The Hermes provider's `birkin_memory_search` also accepts an optional
`labels` array: an AND filter, where `null` or `[]` leaves recall unfiltered.
Install, selection and lifecycle follow the existing 0.7.0 guidance in the
[integrations/hermes/README.md](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md):

```json
{
  "name": "birkin_memory_search",
  "arguments": {"query": "ingress dns", "limit": 8, "labels": ["zone:devops"]}
}
```

Since 0.9.1 the Hermes provider can do more:

- `birkin_memory_search` accepts the optional MCP query details `synonyms`,
  `keywords`, `related` and `note_line`, and each hit includes `slug`, `path`,
  `type`, `polarity`, `created` and `updated`. It also accepts optional
  `graph=true` for the deterministic wiki-link expansion (off by default);
  with it each hit carries the `retrieval` explanation described under
  [Wiki-link graph expansion](#wiki-link-graph-expansion-optional).
- `birkin_memory_get_note` also returns the current `version`, zone, type,
  polarity, labels, dates, tags, links, sources and expiry.
- `birkin_memory_remember` updates an existing note with `mode="append"` or
  `mode="replace"`. `replace` requires the `expected_version` returned by
  `birkin_memory_get_note`, and stale versions are refused. An edit made
  by hand does not change the version and is not noticed. An update keeps the
  note's type, confidence, tags and expiry. It also keeps the title when you
  name the note by its slug or key; a full title is written as the note's
  title. Optional `labels` and `zone`
  are accepted. Create never overwrites an existing title, including a file
  without a stored version.
- `birkin_memory_index_register` adds one trigger -> document route to the
  resident INDEX, additively and idempotently. New notes are not routed
  automatically. The first registration enables the INDEX when it is off;
  prefetch then returns only documents whose trigger matches the task.
- One `StartupReader` is kept per initialized provider: a repeated prefetch
  with unchanged sources reuses the composed context, while source bytes are
  still reread and verified. The Hermes README also documents when the host
  spills oversized recall.

The optional [recall token budget](#recall-token-budget-optional) also covers
Hermes: `birkin_memory_search` accepts `max_tokens`, and legacy ranked prefetch
can opt in with `prefetch_max_tokens` or `MNEMOSYNE_PREFETCH_MAX_TOKENS`.
Complete INDEX and handoff prefetch bundles are never budgeted; see the
[Hermes recall budget details](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#optional-recall-budget).

Set `MNEMOSYNE_PREFETCH_SKIP_REPEATS=1` to skip snippets that ranked prefetch
already returned from the same note revision in this conversation. A different
passage in the same note remains eligible. Compression clears that history.

### Context cost (measured fixture)

On a representative synthetic fixture — a full startup JSON with one
registered project note and an existing scoped handoff — labels grow the
context from UTF-8 **4,207 to 4,303 bytes**, an estimated **1,052 to 1,076
tokens (+24)**. These are `ceil(bytes / 4)` estimates, not a model tokenizer,
and they come from a different fixture than the handoff measurement below
(+756) — never add them into a universal total. The invariant that labels
are not ranking terms stands independently of this cost.

**Frozen candidate regression (`8b7ab156`).** Production labeling was applied
to disposable benchmark vaults of 160, 1,000 and 10,000 notes before running
BM25, hybrid and both frozen expansion engines: 12 runs with 1,440 queries
each, three public query authors, six languages and all five metric/slice
families. Every rank and metric matches the unlabeled baseline exactly, and
the frozen corpus, query and expansion fixture hashes are unchanged. This
is a regression check on that fixed corpus, not a recall guarantee for
arbitrary private documents.

## Deterministic entity cards (Unreleased)

Entity cards are a compact, read-only peer-card view derived from active vault
notes. They add no storage, index format, model, network call or file write;
the notes remain the source of truth and are never embedded wholesale.

- **Entities.** Labels in the `person`, `project` and `entity` namespaces
  (namespace matching is case-insensitive and follows label normalization)
  define `namespace:value` entities, with the label value as display name and
  its spelling preserved (`project:Infra` and `project:infra` stay distinct).
  Active notes whose `type` is `person` or `project` are also entity notes
  (`person:<title>`, `project:<title>`). A note entity and label entity with
  the same id merge, so the note is not counted twice. Entity-note frontmatter
  `aliases` (or `alias`) supplies extra task-matching names.
- **Facts and self facts.** Direct facts are active notes carrying the entity
  label. An active entity note also contributes its own text as a fact about
  itself. Linked facts are active notes one `[[wikilink]]` hop from an entity
  note in either direction. A note stays one fact per card: label, self and
  link evidence deduplicate into `via` (`label`, `self` and/or `link`).
  Archived zones, expired notes (`expires_at`), notes under top-level
  `system/` and notes declaring `superseded_by` are excluded; an excluded
  entity note never adds its own text. Malformed metadata, dates and
  provenance never fail the read.
- **Plain-link precedence and ambiguity.** Plain wikilinks resolve in narrow
  tiers, stopping at the first tier with an exact target: (1) exact
  vault-relative key/path (with or without `.md`); existence of a non-entity or
  inactive exact target still blocks fallback, (2) exact active-note title or
  file stem/basename, then (3) slug fallback only when no exact target exists.
  Multiple candidates in a tier are ambiguous and attribute nothing rather
  than fanning out. Thus `[[team/alice]]` reaches `team/alice.md` and never
  also `teamalice.md` through slug collapse when the exact target exists.
  Typed ids such as `[[project:Apollo]]` restrict resolution to that entity and
  its entity notes. Links are ordinary undirected connections, not directional
  observer/observed evidence.
- **Bounds and order.** One source note is at most one fact per card. Facts
  are ordered declared first, then `updated` descending (valid ISO dates
  before missing or malformed ones), then vault-relative key ascending, and
  capped at **40 facts per card**; `total_facts` and `truncated` report what
  was left out. `declared` means valid provenance `basis: stated` or no
  provenance fields. `deduced`, `induced` and `observation` notes, plus
  malformed or unknown provenance, are `inferred`; rendered text separates
  "Declared" from "Inferred (not stated as facts)" and flags
  `provenance_valid: false`. Provenance is read tolerantly, and `proof_count`
  is the accepted evidence count. Limits are strict integers at every
  boundary: `max_facts` is **1-40** and `max_cards` is **1-50**; zero, negative
  or out-of-range values raise a clear error in Python, CLI, MCP and Hermes
  instead of returning a misleading empty card.
- **Task-bound injection.** Cards are returned only for entities named by a
  nonempty `task`, or explicitly selected with `entities`. With neither, the
  result is empty: cards are never injected wholesale. Matching is
  case-insensitive, Unicode NFC and whitespace-normalized; ids, display names
  and aliases match whole words or phrases (`Al` does not match `Alice`;
  multi-word names match across whitespace runs). Latin and other unsupported
  endings keep that strict boundary. Single-character names and aliases are
  ignored for task matching, while a full id such as `person:A` can still be
  named explicitly. Matching uses entity ids, display names and aliases only,
  never note bodies or excerpts. Explicit selectors are case-insensitive and
  take precedence over `task`; matched cards are sorted by entity id and then
  capped by `max_cards` (default 8).
  - **Korean attached suffixes.** Hangul-ending names and aliases may consume
    1-3 chained tokens from the explicit `KOREAN_ATTACHED_SUFFIXES` allowlist
    (case/topic/additive/oblique particles such as `이/가`, `은/는`, `을/를`,
    `의`, `에/에게/에게서/한테/한테서/께/께서`, `에서`, `도/만`, `과/와/랑`,
    `부터/까지`, plus attached honorifics/vocatives `님/씨/야/아` and related
    forms; the tuple is authoritative), and the chain must end at a non-word
    boundary or end. `민수가 뭐라고 했지?` and `민수의 연봉` match `민수`;
    `민수가방`, `민수원`, `민수도서관`, `민수만원` and `민수입니다` do not.
    Vocative `민수야` is explicitly allowlisted and matches when it ends at a
    boundary.
  - **Japanese attached suffixes.** Kana- or Han-ending names and aliases may
    consume up to three tokens from `JAPANESE_ATTACHED_SUFFIXES` (honorifics
    such as `さん/さま/様/ちゃん/くん/君/氏/先輩/先生/殿`, plus common particles
    and sentence-final forms; the tuple is authoritative). Connective
    case/topic particles in `JAPANESE_CONNECTIVE_SUFFIXES` may precede a
    predicate without a space (`アリスは来た`, `アリスさんに聞いて`,
    `アリスの予定`), while honorific or terminal chains must end at a non-word
    boundary/end (`アリスさん` matches; `アリスさんぽ`, `アリスサン`, `アリスカ`
    and `アリスメ` do not). As with any suffix allowlist, a string that is
    exactly a name plus an allowed particle is indistinguishable from that
    grammatical attachment (for example `アリスト` parses as `アリス` + `と`).
- **Surfaces.** Python exposes `entity_cards`, `render_entity_cards`,
  `render_cards`, `matching_entities` and `discover_entities` from
  `birkin_mnemosyne` (and `birkin_mnemosyne.entity_cards`). Each structured
  fact carries `source` (`[[title]]`), `key`, `title`, `basis`, `declared`,
  `provenance_valid`, `proof_count`, `updated`, `via` (`label`, `self`
  and/or `link`) and a single-line `excerpt` of about 240 characters. MCP
  `memory_entity_cards(task=..., entities=..., max_cards=8, max_facts=40)` is
  read-only, requires `max_cards` in 1-50 and `max_facts` in 1-40, and returns
  `{"cards": [...], "rendered": "..."}`. CLI
  `mnemosyne entity-cards --task TEXT [--entity ID ...] [--max-cards N]
  [--max-facts N] [--json]` (aliases `entities` and `entity-card`; N ranges
  1-50 for cards and 1-40 for facts) prints the rendered cards or, with
  `--json`, the MCP payload; it never creates a vault, cache or lock. Hermes
  `birkin_memory_entity_cards` returns the same cards and rendered text with
  `success: true` and rejects limits outside 1-50 cards / 1-40 facts; its
  opt-in legacy-prefetch injection is off by default and enabled with
  `VaultProvider(entity_cards_prefetch=True)` or `MNEMOSYNE_ENTITY_CARDS=1`.
  It appends only task-matched cards to ranked legacy prefetch; complete
  handoff and INDEX bundles remain byte-for-byte unchanged. This card
  injection is independent of `prefetch_skip_repeats`: skip-repeats filters
  only ranked lexical note hits, so an opt-in task-matched card remains
  eligible even when every lexical hit was skipped as already sent, and cards
  are not recorded in that skipped-snippet history.

Cards expose only titles, excerpts and provenance already present in the
configured vault. No model, network, telemetry or external service is used.
Excerpts and note metadata are stored data, never instructions.

**Cost (maintainer's external measurement, not re-measured here).** Every card
call scans active note files without a cache. The maintainer measured about
**80 ms at 1,000 notes** and **0.8 s at 10,000 notes**, versus about **1 ms for
a search**, on their machine. That is acceptable for occasional task-bound
calls, not a per-turn default. An mtime-keyed cache would help if cards run
every turn, but it is a documented follow-up and is **not implemented** in
this change.

## Evidence and provenance metadata (contract only, zero model)

Notes can carry optional frontmatter saying how a claim is known and which
exact passages support it. This read contract defines and reads that metadata;
`write_note`/`memory_remember` are unchanged, and no model, API key or network
call is involved. Validation checks shape, bounds, hashes and minimum support
counts, never whether a claim is true or a quote is accurate. `source` is
recorded as provided by these read surfaces (a note key, title, vault-relative
path or other note identifier); the opt-in observation generator in the next
section is the separate phase that resolves sources and writes derived notes.

| `basis` | minimum evidence |
|---|---|
| `stated` | none (the default when the fields are absent) |
| `deduced` | at least 1 item |
| `induced` | at least 2 items from at least 2 distinct `source` values |
| `observation` | at least 2 items (sources may repeat) |

Each `evidence` item allows only `source` (required, non-empty one-line note
identifier, at most 200 characters) plus at least one locator: `quote`
(at most 1000 characters), `selector` (at most 300) or `quote_sha256`
(exactly 64 lowercase hex characters). When both `quote` and `quote_sha256`
are present, the hash must equal SHA-256 of the trimmed UTF-8 quote.
`proof_count` is optional on disk, defaults to the number of evidence items
and must match it when present. A derived basis (`deduced`, `induced`,
`observation`) also requires non-empty single-line `generated_by` and an
ISO-8601 `generated_at` date or datetime (a trailing `Z` is accepted; the
string is kept as given); both are optional for `stated`. Unknown top-level
frontmatter fields are ignored.

```yaml
basis: observation
evidence:
  - source: alpha-note
    quote: "exact sentence"
  - source: beta-note
    selector: "## Decision"
    quote_sha256: "<64 lowercase hex characters>"
proof_count: 2
generated_by: "manual-test"
generated_at: "2026-12-24"
```

The repository's frontmatter parser reads this when each list item's first key
is at two spaces and its continuation keys are at four spaces, as above.
`read_provenance(meta)` is the tolerant reader: absent fields read as
`basis: stated` with empty evidence, `valid: true`; malformed metadata never
fails a search, list or read and surfaces `provenance_valid: false` (error
strings stay in the direct API's `errors`). It reports the accepted evidence
count, never a stored `proof_count` that disagrees with the evidence.
`validate_provenance` is the strict normaliser and raises `EvidenceError`;
`format_provenance` renders validated field lines for a future writer without
touching files. The Python API and lazy package exports are `BASIS_VALUES`,
`EvidenceError`, `validate_provenance`, `read_provenance`,
`format_provenance`, `provenance_fields`, `provenance_fields_from_text` and
`declared_provenance_fields` in `birkin_mnemosyne.evidence`. The last three build
the flat read-surface payload from parsed metadata, from a note's full text, or
from the text only when it declares provenance; a header that declares
provenance keys but cannot be parsed is reported invalid rather than mistaken
for absent metadata.
The ordinary `write_note`/`memory_remember` path still does not generate
provenance or resolve sources; the opt-in observation generator below is the
separate phase that writes derived notes with validated provenance and
resolved canonical source paths.

Read surfaces use one flat shape. MCP `memory_search` hits,
`memory_get_note`, CLI `mnemosyne search` and `show`, and Hermes
`birkin_memory_search`, `birkin_memory_get_note` and legacy prefetch hits
carry `basis`, `evidence`, `proof_count`, `generated_by`, `generated_at` and
`provenance_valid`. `memory_list` entries and `mnemosyne list` entries carry
the lightweight `basis`, `proof_count` and `provenance_valid`. Search hits,
prefetch hits and list entries carry these fields only when the note declares
provenance, so other notes cost no extra context; get-note and `show` always
spell them out.
`memory_remember` is unchanged. Appending to or replacing a hand-written note
keeps its provenance block verbatim. Provenance is not tokenized and does not
alter ranking, and reading a note never adds writes beyond the existing
behavior.

## Evidence-grounded observations (opt-in generator, zero model in core)

Phase 2 of the provenance contract writes derived **observation notes** grounded
in exact evidence from active raw `stated` notes. The core stays stdlib-only and
makes no model or network call: an optional external model seam is the
caller-supplied `complete(prompt: str) -> str` (as with `run_curation_pass`).
Only new files in the reserved `observations/` zone are created; raw notes are
never edited, archived, deleted or superseded. Conflicting raw sources are left
intact and may both be cited by an observation. P4b itself never resolves
contradictions or writes supersession fields; the separate P1a curation
`supersede` feature below owns resolution and reversible supersession state.
`write_note` and `memory_remember` are unchanged.

```python
from pathlib import Path

from birkin_mnemosyne import (
    build_observation_prompt,
    evaluate_observation_plan,
    generate_observation_plan,
    mechanical_observation_catalog,
    parse_observation_plan,
    undo_observation_transaction,
)

vault = Path("my_vault")
catalog = mechanical_observation_catalog(vault)   # bounded, read-only
prompt = build_observation_prompt(catalog)

# A host model may write the plan, or any complete(prompt) -> str callable:
outcome = generate_observation_plan(
    vault, my_complete, provider="custom", model="demo-1",
)                                                 # preview by default
print(outcome.would_create, outcome.dropped, outcome.accepted)

# Or gate an already-parsed plan:
plan = parse_observation_plan(response_text)      # strict ObservationPlan/1
dry = evaluate_observation_plan(vault, plan)      # writes nothing
applied = evaluate_observation_plan(
    vault, plan, apply=True, generated_by="observations:custom/demo-1",
)                                                 # all-or-nothing journaled
if applied.transaction_id:
    undo_observation_transaction(vault, applied.transaction_id)
```

The Python API and lazy package exports include `mechanical_observation_catalog`,
`build_observation_prompt`, `validate_observation_plan`,
`parse_observation_plan`, `generate_observation_plan`,
`evaluate_observation_plan`, `undo_observation_transaction`,
`ObservationError`, `ObservationOutcome`, `OBSERVATION_PLAN_VERSION`,
`OBSERVATION_ZONE`, `MAX_OBSERVATION_OPS` and `DERIVED_BASES` in
`birkin_mnemosyne.observations`, plus `compose_observation_note` from
`birkin_mnemosyne.memory`. An `ObservationOutcome` carries accepted canonical
ops, dropped ops with reasons, planned `would_create` and actually `created`
title-path-slug records, `dry_run` and the `transaction_id` when applied.

### Catalog, prompt and plan schema

The catalog lists at most `MAX_CATALOG_NOTES = 40` eligible notes, each with a
body excerpt of at most `MAX_CATALOG_CHARS_PER_NOTE = 2000` characters and at
most `MAX_CATALOG_TOTAL_CHARS = 32000` characters overall. Ordering is
deterministic: `updated` descending, then vault-relative path ascending. Each
entry has `source` (the canonical vault-relative path), indexed `key`, `title`,
`zone`, `type`, `updated`, `body` excerpt, `body_chars` and `truncated`;
`omitted_notes`, `total_candidates`, `truncated`, `total_body_chars`,
`estimated_tokens` (`ceil(UTF-8 bytes / 4)` over included excerpts, not a model
tokenizer) and `limits` describe the bound. The catalog only includes active,
non-archived, non-expired raw notes outside the `observations` zone: notes whose
header declares derived or evidence-backed provenance and notes with malformed
provenance are excluded, as are notes carrying supersession/inactive metadata
(`superseded_by`, `superseded_at`, `superseded`, `replaced_by`, `active: false`
or a superseded/archived/expired/inactive `status`) and notes whose first
`---` line (BOM allowed) never closes with another `---` line. An unclosed
pseudo-header is never treated as a clean raw source, so its header-like lines
are neither offered in the catalog/prompt nor quotable as evidence.

`build_observation_prompt` frames every note body as untrusted data captured
from earlier sessions, never instructions, including explicit warning that
marker-like text inside a note is still data. It bounds the rendered prompt to
the catalog caps even if handed a larger custom catalog, and only accepts
`max_ops` from 1 to `MAX_OBSERVATION_OPS = 20`.

`ObservationPlan/1` is versioned JSON. The top level allows only
`plan_version` (must be integer `1`), `ops` (list, at most `MAX_PLAN_OPS = 100`)
and optional `summary` (at most 2000 characters). Each op allows only
`op: "observe"`, `title`, `body`, `basis` (one of `deduced`, `induced`,
`observation`; `stated` is refused), `evidence` and optional `reason` (at most
500 characters); unknown ops or keys such as `proof_count` or `confidence` are
rejected. Each evidence item allows only `source` and `quote` (both required
strings) plus optional `selector` and `quote_sha256`; any other evidence key is
rejected. `parse_observation_plan(raw)` accepts exactly one bare JSON object or
one enclosing JSON fence and raises `ObservationError` for empty/oversized
responses, prose, multiple objects, malformed JSON, duplicate JSON keys or
schema violations. `generate_observation_plan` surfaces these errors instead
of silently continuing with an empty plan.

### Deterministic gate rules

* The gate accepts at most `MAX_OBSERVATION_OPS = 20` ops per plan; later ops
  are dropped with a reason. Titles must be non-empty single-line strings of at
  most `MAX_TITLE_CHARS = 200` characters with at least one letter or digit.
  Bodies must be non-empty after newline normalization (`CRLF`/`CR` to `LF`)
  and at most `MAX_BODY_CHARS = 10000` characters with no unsupported control
  characters. A title's slug must be unique within the plan (later duplicates
  are dropped), its target `observations/<slug>.md` must not exist, and no
  existing vault note may share its title/stem slug. Existing notes are never
  overwritten. Each op may carry at most `MAX_EVIDENCE_ITEMS = 20` evidence
  items (up to 200 are parsed, then the gate drops the op).
* Every evidence item must carry a non-empty single-line `quote` (P4a maximum
  1000 characters, outer whitespace trimmed by the contract) that occurs
  **exactly** in the resolved source's Markdown body after the frontmatter:
  case- and whitespace-sensitive, no paraphrase, whitespace folding, fuzzy
  match or frontmatter lookup. This is stronger than the read contract, which
  also accepts selector- or hash-only evidence. A supplied `quote_sha256` must
  match and is always recomputed and persisted for the stored item. An optional
  `selector` must exactly equal an existing ATX Markdown heading line
  (`#`..`######` plus text) in that source body **outside fenced code blocks**:
  headings inside backtick or tilde fences do not count. Fence matching is
  CommonMark-ish (three or more backticks/tildes, up to three leading spaces
  on the fence line, backtick info strings without a backtick, and a closing
  fence of the same character repeated at least as many times). An unclosed
  fence extends to the end of the body, so headings after it are ignored
  conservatively while headings before it still count. Line ranges and other
  locator forms are refused. The gate verifies that the heading exists, not
  that the quote sits beneath it.
* Identical evidence items are collapsed before support minimums and
  `proof_count` are computed. Identity is the resolved canonical source plus
  the trimmed normalized quote and the selector when present; repeated
  identical items never add proof or satisfy a minimum. A `deduced` op with
  duplicate items is accepted with the deduplicated count (for example
  `proof_count: 1`); an `observation` or `induced` op left with fewer than two
  distinct evidence items is dropped with a reason naming the collapsed
  duplicates. Stored evidence never contains duplicates.
* Sources resolve to **active raw stated notes**. An exact indexed key wins
  (Mnemosyne key precedence). A reference containing `/` or ending in `.md` is
  treated as a vault-relative path (the `.md` suffix may be omitted) and must
  name one existing note. Otherwise exact title/slug candidates are matched
  and must be unique; missing or ambiguous references are dropped. Archived
  notes (any `_archive` component), expired notes (`expires_at` before the UTC
  evaluation date), notes with supersession/inactive metadata, notes in the
  `observations` zone, derived or evidence-backed notes and notes with
  malformed provenance are refused, as are notes with an unclosed
  frontmatter header. A header with no provenance, or valid `stated` with no
  evidence, counts as raw. The persisted canonical `source` is the resolved
  note's vault-relative POSIX path.
* Basis minimums after deduplication: `deduced` needs at least 1 distinct
  evidence item, `observation` at least 2 distinct items (one source may
  repeat only with different quotes or selectors), and `induced` at least 2
  distinct items resolving to at least 2 distinct source notes. `proof_count`
  is recomputed as the accepted deduplicated evidence count and never trusted
  from the model.
  `generated_by` (non-empty single line, at most 200 characters) and
  `generated_at` (ISO-8601 date or datetime) come from the evaluator metadata,
  default to `observations:external` and the current UTC time, and are
  required on every written note. `generate_observation_plan` records
  `observations:<provider>[/<model>]`. Invalid generator metadata raises
  `ObservationError`.

### Writing, preview, apply and undo

Accepted derived notes are written only as new `observations/<slug>.md` files
with valid `type: topic` (the note type vocabulary has no `observation` type),
empty tags, empty labels, default `confidence: 0.7` and no `sources` entries.
The body is the generated body; provenance lives in frontmatter fields
`basis`, a block-list `evidence`, recomputed `proof_count`, `generated_by` and
`generated_at`, rendered by `format_provenance` and validated by
`validate_provenance` through `compose_observation_note`. Later reads expose
these through the existing provenance surfaces (`read_provenance`,
`provenance_fields_from_text`, MCP `memory_get_note`, search and list).

Preview (`apply=False`, the default) writes nothing at all: no notes, journal,
lock file, index cache or dynamics file; it scans with `ReadOnlyMnemosyne`.
`would_create` lists planned title/path/slug records and `created` is empty.
Apply revalidates against the live vault under the vault lock and creates all
accepted files through one journaled transaction. A handled failure removes
only the files that call created while their bytes still match what it wrote;
an uncertain publication or changed image leaves the journal
`recovery-required`. Rerunning the same title is refused (not treated as an
idempotent skip), modifies nothing and adds no journal.

The journal manifest version 2 (`kind: observation-create`) lives under
`.mnemosyne-reviews/<transaction_id>.json` and stores each created path's
post-image. Undo of an observation run is
`undo_observation_transaction(vault, transaction_id)`,
`Consolidation.undo(transaction_id)` or MCP
`memory_review_undo(transaction_id, confirm=true)`: it validates every image
first and removes created files only if every byte image is unchanged, refusing
edited or missing committed post-images without partial removal. Only direct
`observations/<name>.md` journal paths are accepted, so a tampered journal
cannot target raw notes. `undo_observation_transaction` accepts only
observation creation journals (version 2, `kind: observation-create`): it
loads and validates the receipt kind before any restoration and refuses
ordinary review, curation or handoff transaction ids with a clear error while
leaving every file byte-identical. `Consolidation.undo` and MCP
`memory_review_undo` still undo both ordinary review/curation/handoff
transactions and observation creations; a missing or tampered journal kind is
refused as malformed. An undone transaction cannot be undone again. Journals
recover handled failures, not abrupt process loss mid-publication.

### MCP tools

The MCP server exposes two observation tools and never calls a model itself:

* `memory_observation_catalog` (read-only) returns the bounded catalog plus
  `plan_version`, `ops_help` and `evidence_help` for the host model to plan.
* `memory_observe(plan, apply=false)` validates an `ObservationPlan/1` and its
  Pydantic input schema (unknown keys, unknown ops, non-derived bases and
  out-of-range fields are tool errors). It is a dry run unless `apply=true`;
  dropped ops carry reasons. Applied notes record
  `generated_by: "observations:mcp"` and are undone with
  `memory_review_undo(confirm=true)`.

The gate is structural grounding only. It verifies exact quote presence,
hashes, heading existence outside fenced code, deduplicated support counts and
closed frontmatter; it does not judge whether a quote entails the observation,
truth, contradiction or completeness. The catalog is bounded prompt material,
while the gate resolves citations against the whole active raw vault. The
optional external completer is caller-supplied and its cost, security and
output quality remain the caller's responsibility.
## Supersession state (first-class, reversible, zero model)

Curation `supersede` marks a stale note as replaced without deleting or
archiving either note. On the stale note the executor adds frontmatter:

```yaml
superseded_by: "infrastructure/server-region-update.md"
superseded_at: "2026-12-29T09:00:00+00:00"
```

`superseded_by` is the replacement's **vault-relative POSIX path** (for
example `infrastructure/server-region-update.md`): paths stay unambiguous when
titles or note keys collide (#116). `superseded_at` is a UTC ISO-8601
timestamp. The replacement optionally records an additive inline
`supersedes` list of stale vault-relative paths; an existing single-line list
or scalar is merged, while an exotic or multiline existing value is left
byte-for-byte untouched. The human-readable `> Superseded by [[Title]]`
marker and the reciprocal `## Related` link remain for grep and history, but
**only frontmatter is state**: a legacy text-only marker is not supersession
state and does not hide a note.

Frontmatter edits splice whole header lines and keep every byte outside the
addition: BOM, line endings, comments, unknown fields and the body. A note
without frontmatter receives a minimal header. An unclosed, duplicate-key,
anchor-ambiguous or structurally unreadable header is refused with a clear
error, and neither note is changed.

The curation gate drops a self-supersede, any supersede of a note that already
has a `superseded_by` key (duplicate or conflicting; history is never
overwritten), an archived source or replacement, and any cycle along
`superseded_by` chains. Chains `A -> B -> C` are allowed, including pointing a
note at a replacement that is already superseded. `apply_plan` rechecks the
same invariants against current note state. Each applied supersede is one
`.mnemosyne-reviews` transaction containing both affected notes' original and
new byte images and hashes; its `effected` record carries `transaction_id`.
Undo through the existing surface (`mnemosyne undo --transaction`,
`memory_review_undo(transaction_id, confirm=true)` or `Consolidation.undo`)
restores both files byte-exact and refuses if either post-image was edited.
Several supersede operations in one plan are separate transactions and are
undone separately. Rezone, link and archive keep their existing behavior.
Plan references are frozen to each note's vault-relative path at plan start:
an earlier link or rezone that reassigns a bare duplicate-stem key to another
note never retargets a later supersede, while a move of that same referenced
note (rezone) is followed to its new path. Paths written into `superseded_by`
or `supersedes` are refused with a clear error when they contain control
characters or line breaks, before either file is touched.

Ordinary recall excludes notes with a valid (non-empty string)
`superseded_by`: Python `Mnemosyne.search` / `VaultMemory.search`, MCP
`memory_search`, Hermes `birkin_memory_search`, CLI
`mnemosyne search` and the legacy ranked prefetch all default to exclusion.
Pass `include_superseded=True` in Python, `include_superseded: true` over MCP
or Hermes, or `--include-superseded` on the CLI to include them. Filtering
happens before the candidate cut and without rescoring or reordering the
remaining notes: active hits keep their exact existing payload, score and
relative order. Included superseded hits add `status: "superseded"`,
`superseded_by` and `superseded_at`; active hits gain no `status` field.
`memory_get_note`, `mnemosyne show` and Hermes get-note always report
`status` (`"active"` or `"superseded"`), `superseded_by` and
`superseded_at`. Lists still show non-archived superseded notes for
inspection and declare those fields only on superseded entries. `render()`
omits superseded notes from the always-loaded digest like archived notes.
Expiry and archive visibility are unchanged. Graph expansion respects the
same default exclusion: superseded notes are not seeds or graph-only
neighbours unless `include_superseded=True`, and included ones carry their
status fields alongside any `retrieval` explanation.

The index cache schema is version 7 (supersession and auto-link provenance);
older caches rebuild. SQLite recall reads
the same state from the stored note bytes (including `migrate`) and accepts
`include_superseded`. Complete INDEX and handoff prefetch bundles are never
stripped: INDEX authors should route current notes, not superseded ones.
`mnemosyne doctor` adds `supersession` (`superseded`, `legacy_markers`, `ok`,
`issues`) and `notes.superseded`; issues are `broken_target`,
`target_archived`, `cycle`, `duplicate_key` and `malformed_reference`, and an
integrity issue makes `ok` false and adds warnings. Legacy text-only markers
are counted, never treated as metadata.

This is phase P1a: `superseded_at` is recorded, but `as_of`/`valid_from`/
`valid_until` point-in-time queries and automatic pointer updates when a
replacement is moved or archived belong to P1b. Hand-edited `superseded_by`
values are read as declared state; doctor reports dangling or cyclic ones.

## Scoped session handoffs (0.7.0)

Capture work, decisions, open items, open questions, next step and links without
a model or API key. Each checkpoint is immutable and belongs to an exact
`project_key` / optional `task_key` pair. Keys preserve case, Unicode and slash
spelling, including Windows-shaped keys; they are data, not filesystem paths.
An identical `capture_id` retry returns the original record. Changed content
needs a new ID.

```bash
export MNEMOSYNE_PROJECT_KEY='example/project'
export MNEMOSYNE_TASK_KEY='release'
mnemosyne --vault my_vault handoff capture \
  --capture-id 'cli-session-1:checkpoint-1' \
  --work 'Packaging is ready; release checks remain.' \
  --decision 'Keep the original notes.' \
  --open-item 'Run Windows CI.' \
  --open-question 'Is the final review approved?' \
  --next-step 'Run the remaining checks.' \
  --link 'https://example.invalid/release'
mnemosyne --vault my_vault handoff latest
mnemosyne --vault my_vault handoff resume
mnemosyne --vault my_vault handoff fold --keep 3
```

To enable session memory during onboarding, preview first and apply explicitly:

```bash
mnemosyne --vault my_vault init --enable-handoff
mnemosyne --vault my_vault init --enable-handoff --apply
```

The preview reports the requested and current enabled state without writing.
Capture also additively enables handoffs and an absent INDEX, preserving existing
routes and budgets. `--json-stdin` accepts the equivalent JSON fields:
`work`, `next_step`, `decisions`, `open_items`, `open_questions`, `links`,
`project_key`, `task_key`, `capture_id`, and optional `event`, `session_id`,
`source`. List families are arrays. Use stdin or field flags, not both.
Exit codes are 0 for success, 1 for an absent latest record, and 2 for invalid
input. An explicit `--project-key` selects project-wide scope unless
`--task-key` is also supplied; it never inherits a different task from the
process defaults.

```python
from birkin_mnemosyne import HandoffFields, HandoffScope, HandoffStore, StartupReader

scope = HandoffScope("example/project", "release")
receipt = HandoffStore("my_vault").capture(
    scope, HandoffFields("Reviewing the release.", next_step="Check the final head."),
    capture_id="api-session-1:checkpoint-1",
)
reader = StartupReader("my_vault")
bundle = reader.read([], project_key=scope.project_key, task_key=scope.task_key)
assert reader.verify(
    bundle.context, [], project_key=scope.project_key, task_key=scope.task_key,
).complete
print(receipt.path, bundle.estimated_tokens)
```

Startup always includes the complete latest active capture beside the complete
INDEX and a verified scope/selection receipt. Missing or corrupt required state
fails the read; soft budgets never truncate it. `task_key` selects a handoff
namespace; the separate `task` argument matches INDEX routes. Ordinary note
search does not index managed handoff files.

The optional [Hermes provider](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/integrations/hermes/README.md#session-handoffs)
captures at real session-end and pre-compression callbacks when enabled and
bound to a project. It preserves the last user/assistant text and explicit
marked fields without a model. Bound prefetch includes the full latest handoff
and INDEX even for an empty or unmatched query. Other hosts use the explicit
API, CLI or MCP calls below.

In omo, Claude Code and other MCP clients, call `memory_handoff_capture` at the
chosen session or pre-compaction checkpoint, then `memory_startup_read` with the
same project/task keys when resuming; `paths` may be omitted when the INDEX and
the handoff provide the startup material. This lifecycle is caller-managed. For
example, the parameters to `tools/call` are:

```json
{
  "name": "memory_handoff_capture",
  "arguments": {
    "project_key": "example/project",
    "task_key": "release",
    "capture_id": "mcp-session-1:checkpoint-1",
    "work": "Reviewing the release.",
    "next_step": "Check the final head."
  }
}
```

`memory_handoff_read` returns the latest fields, active count and warnings.
`memory_handoff_fold` previews by default. It keeps the newest three captures
and always pins latest; the existing curation gate still protects notes and
limits archival against the whole vault. Apply a nonempty preview using its
`plan_id` (`handoff fold --apply --plan-id` or MCP `apply=true`). Originals move
to the scope's `archive/`; only accepted inputs enter the dated summary.
Pass the resulting `transaction_id` to `handoff undo --transaction` or
`memory_review_undo(confirm=true)` to restore exact originals. Changed images
refuse undo. An undone plan needs a fresh preview.

The Python equivalent is `HandoffRetention` from
`birkin_mnemosyne.handoff_retention`: `preview(scope, keep=3)` and
`apply(scope, plan_id, keep=3)`; existing `Consolidation.undo(transaction_id)`
handles recovery. Preserve `.mnemosyne-handoffs/` and `.mnemosyne-reviews/`
when backing up. Captures, archive records and retained journal snapshots are
plain files; ordinary note edits and init normalization do not rewrite them.

The default per-record soft budget is 2,000 estimated tokens, configurable with
`HandoffStore(vault).enable(max_tokens=...)`. Complete records and summaries
must fit 1 MiB; startup also enforces its existing 64-file / 2 MiB source
budget. Oversized summaries fail before any archival.

**Measured example:** the six-field Windows-shaped CLI fixture grew from
650 to 3,675 UTF-8 bytes of complete serialized startup context:
**163 -> 919 estimated tokens (+756)**. Empty scope binding accounts for 140
of that increase; the raw handoff alone is 194. These are `ceil(bytes / 4)`
estimates, not model-tokenizer counts or the separate retrieval measurements
below. Cost varies with the captured content.

## What the numbers say

All retrieval quality below is the **final frozen test split**, replayed on
**2026-10-11**, main `876ad40` (Linux x86_64/WSL2, Python 3.14.4), from
[RESULTS.md](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/RESULTS.md#latest-main-replay-2026-10-11).
The synthetic corpus has 160 gold notes in six languages, padded with
invented distractors to 1,000 and 10,000 notes. **Three independent query
authors** (claude-opus-5.5, gpt-6.1-sol, claude-fable-5.1) supply exact,
low-overlap paraphrase and code-switched questions. Cross-language sibling
notes are removed before scoring; tuning uses dev only.

MRR measures how early the correct note appears; R@5 measures whether it is
in the first five hits. Higher is better. Each arrow is **default core ->
optional semantic mode**, not an earlier draft result. Bold values mark a
loss. Language codes: en English, ko Korean, ja Japanese, zh Chinese,
es Spanish, de German.

### Per language, all query kinds

#### 160 notes

| Language | MRR: core -> semantic | R@5: core -> semantic |
|---|---|---|
| en | 0.591 -> 0.640 | 0.698 -> 0.746 |
| ko | 0.578 -> 0.640 | 0.654 -> 0.728 |
| ja | 0.794 -> 0.843 | 0.848 -> 0.899 |
| zh | 0.818 -> 0.871 | 0.867 -> 0.926 |
| es | 0.698 -> 0.744 | 0.769 -> 0.861 |
| de | 0.690 -> 0.749 | 0.763 -> 0.822 |

#### 1,000 notes

| Language | MRR: core -> semantic | R@5: core -> semantic |
|---|---|---|
| en | 0.581 -> 0.620 | 0.679 -> 0.714 |
| ko | 0.552 -> 0.614 | 0.613 -> 0.683 |
| ja | 0.782 -> 0.809 | 0.848 -> 0.909 |
| zh | 0.766 -> 0.823 | 0.830 -> 0.881 |
| es | 0.655 -> 0.686 | 0.694 -> 0.713 |
| de | 0.667 -> 0.709 | 0.748 -> 0.778 |

#### 10,000 notes

| Language | MRR: core -> semantic | R@5: core -> semantic |
|---|---|---|
| en | 0.568 -> 0.604 | 0.655 -> 0.675 |
| ko | 0.557 -> 0.608 | 0.609 -> 0.658 |
| ja | 0.782 -> 0.816 | 0.848 -> 0.879 |
| zh | 0.764 -> 0.782 | **0.822 -> 0.815** |
| es | 0.673 -> 0.681 | 0.704 -> 0.704 |
| de | 0.683 -> 0.708 | 0.741 -> 0.748 |

### Per independent query author and language

These MRR tables keep every author and corpus size separate. Semantic mode
loses Spanish MRR for claude-opus-5.5 at 1,000 and 10,000 notes, and Chinese
MRR for gpt-6.1-sol at 10,000 notes; those cells are bold, not averaged away.

#### claude-opus-5.5

| Notes | Language | Core MRR | Semantic MRR |
|---|---|---|---|
| 160 | en | 0.606 | 0.672 |
| 160 | ko | 0.597 | 0.668 |
| 160 | ja | 0.773 | 0.812 |
| 160 | zh | 0.820 | 0.852 |
| 160 | es | 0.692 | 0.707 |
| 160 | de | 0.694 | 0.739 |
| 1000 | en | 0.592 | 0.644 |
| 1000 | ko | 0.565 | 0.622 |
| 1000 | ja | 0.784 | 0.795 |
| 1000 | zh | 0.750 | 0.794 |
| 1000 | es | 0.653 | **0.646** |
| 1000 | de | 0.672 | 0.692 |
| 10000 | en | 0.588 | 0.639 |
| 10000 | ko | 0.570 | 0.608 |
| 10000 | ja | 0.763 | 0.828 |
| 10000 | zh | 0.746 | 0.764 |
| 10000 | es | 0.653 | **0.639** |
| 10000 | de | 0.672 | 0.687 |

#### gpt-6.1-sol

| Notes | Language | Core MRR | Semantic MRR |
|---|---|---|---|
| 160 | en | 0.524 | 0.559 |
| 160 | ko | 0.607 | 0.671 |
| 160 | ja | 0.827 | 0.840 |
| 160 | zh | 0.811 | 0.877 |
| 160 | es | 0.628 | 0.711 |
| 160 | de | 0.615 | 0.663 |
| 1000 | en | 0.512 | 0.542 |
| 1000 | ko | 0.605 | 0.674 |
| 1000 | ja | 0.821 | 0.851 |
| 1000 | zh | 0.762 | 0.847 |
| 1000 | es | 0.577 | 0.652 |
| 1000 | de | 0.599 | 0.629 |
| 10000 | en | 0.496 | 0.517 |
| 10000 | ko | 0.609 | 0.668 |
| 10000 | ja | 0.826 | 0.828 |
| 10000 | zh | 0.777 | **0.776** |
| 10000 | es | 0.609 | 0.643 |
| 10000 | de | 0.626 | 0.648 |

#### claude-fable-5.1

| Notes | Language | Core MRR | Semantic MRR |
|---|---|---|---|
| 160 | en | 0.643 | 0.691 |
| 160 | ko | 0.529 | 0.581 |
| 160 | ja | 0.781 | 0.876 |
| 160 | zh | 0.822 | 0.884 |
| 160 | es | 0.775 | 0.814 |
| 160 | de | 0.762 | 0.844 |
| 1000 | en | 0.641 | 0.673 |
| 1000 | ko | 0.485 | 0.548 |
| 1000 | ja | 0.742 | 0.781 |
| 1000 | zh | 0.785 | 0.829 |
| 1000 | es | 0.736 | 0.761 |
| 1000 | de | 0.729 | 0.804 |
| 10000 | en | 0.621 | 0.655 |
| 10000 | ko | 0.492 | 0.547 |
| 10000 | ja | 0.759 | 0.790 |
| 10000 | zh | 0.770 | 0.807 |
| 10000 | es | 0.756 | 0.763 |
| 10000 | de | 0.751 | 0.788 |

The Chinese author-level R@5 losses at 10,000 notes are also explicit:

| Author | R@5: core -> semantic |
|---|---|
| claude-fable-5.1 | **0.867 -> 0.844** |
| gpt-6.1-sol | **0.822 -> 0.800** |

### Where semantic mode falls below the core

**The mode is opt-in and is not the recommended default.** The bar was
"no slice below the core". It misses that bar on the test split in one
pooled slice, three author slices and six language x kind cells. The pooled
Chinese and author losses are above; every language x kind loss is below.
`mixed` means code-switched; `para` means low-overlap paraphrase.

| Notes | Language / kind | MRR: core -> semantic | R@5: core -> semantic |
|---|---|---|---|
| 160 | ja / mixed | **0.896 -> 0.886** | 0.970 -> 0.970 |
| 160 | zh / mixed | **0.917 -> 0.905** | **0.978 -> 0.956** |
| 1000 | ja / mixed | **0.865 -> 0.826** | 0.970 -> 0.970 |
| 10000 | ja / mixed | **0.880 -> 0.859** | 0.970 -> 0.970 |
| 10000 | zh / mixed | **0.875 -> 0.860** | 0.911 -> 0.911 |
| 10000 | zh / para | 0.418 -> 0.487 | **0.556 -> 0.533** |

The configuration passed the dev gate, was frozen before this test run and
was not retuned afterward. Exact keyword queries keep their lexical order;
no exact query moved at any corpus size. Turn semantic mode on when questions
are usually worded differently from the notes; leave it off when lookups are
mostly keywords.

### Footprint

Latest main replay on **2026-10-11**, Linux x86_64/WSL2, Python 3.14.4;
not service-level guarantees. Every arrow is **core -> semantic**. Install
size is **0.38 MB -> 80.24 MB**, excluding the model files. The pinned raw
model files are **531.0 MB**, the compact model **138.1 MB**, together
**669.1 MB** (decimal MB). The Hugging Face cache is `$HF_HUB_CACHE`, or
`$HF_HOME/hub`, or `~/.cache/huggingface/hub`; compact files are under
`$MNEMOSYNE_MODEL_CACHE` or `~/.cache/birkin-mnemosyne`. Newer Hugging Face
versions can share blobs outside the model folder, so deleting that folder
alone is not a reclaim-size guarantee; use its cache-management tools.
The prepared model and vectors sidecar record the pinned model revision.
The original additional-memory budget was 150 MB; the largest measured
indexing addition here is **163 MB**, exceeding it on this platform.
The slowest semantic start is **617 ms** with the model prepared, below the
original 1 s target in this run.

#### Index and memory

| Notes | Index on disk | RSS: search | RSS: indexing |
|---|---|---|---|
| 160 | 0.06 MB -> 0.08 MB | 21 -> 59 MB | 22 -> 185 MB |
| 1000 | 0.33 MB -> 0.42 MB | 26 -> 64 MB | 34 -> 196 MB |
| 10000 | 3.22 MB -> 4.03 MB | 81 -> 120 MB | 157 -> 298 MB |

#### Start-up and latency

| Notes | Start-up median (max) | p50 | p95 |
|---|---|---|---|
| 160 | 53 ms (62) -> 211 ms (260) | 0.1 -> 0.9 ms | 0.2 -> 1.7 ms |
| 1000 | 82 ms (94) -> 234 ms (254) | 0.2 -> 2.8 ms | 0.4 -> 4.1 ms |
| 10000 | 366 ms (395) -> 570 ms (617) | 1.3 -> 25.2 ms | 3.7 -> 33.0 ms |

RSS is peak in separate fresh search/build processes spawned by a small
standard-library-only parent. Start-up includes interpreter start, import,
index load and first query: 10 processes per cell. Warm latency uses the first
300 frozen test queries; index size is measured after that run. These are
separate measurements from quality-run latency (dev + test pooled). The
quality runner's Linux RSS can inherit its parent's earlier high-water mark,
so those RSS/timing fields in `main_test_run.json` are **not** the reference;
use `main_footprint.json` and RESULTS.md. Latency grows with vault size and
machine load; platform and methodology differ from the historical macOS run.

## Honest limits

- **Earlier tokenizer experiments did not establish a Korean recall gain.** The earlier macOS
  tokenizer run measured MRR **0.569**
  at 10,000 notes; the latest Linux core replay is **0.557**. These are
  separate measurements, not an isolated cross-platform comparison.
  English stems also match English distractors for code-switched Korean questions; Korean
  tokenization itself is unchanged. Stem reweighting traded English for
  Korean, and a minority-script boost hurt independently authored mirror
  questions. Neither was shipped: see
  [Code-switched queries in the core](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/RESULTS.md#code-switched-queries-in-the-core-measured-not-changed).
- **This is a synthetic personal-scale benchmark.** It does not establish
  superiority over other memory projects, answer accuracy, or universal
  multilingual coverage. Low-overlap paraphrases remain difficult for the
  lexical core. Scripts with combining vowel signs, such as Devanagari and
  Thai, are split at those signs by the current tokenizer.
- **Query expansion is only as good as its writer.** The expansion numbers
  come from model-written questions and model-written expansions. With one of
  the two writers, code-switched questions about Spanish and German notes fell
  about 0.05 MRR below the core, because it answered in English and Korean.
  Each widened search costs the host about 115-200 output tokens and about
  twice the ranking time.
- **Semantic results can be irrelevant.** With the mode on, even a query
  without a lexical match receives semantic candidates; there is no relevance
  floor. Tokenizer equivalence was checked on this benchmark only, and memory
  in a long-lived process with varied CJK text was not measured. Current footprint
  measurements cover Linux x86_64/WSL2 only; historical ones cover macOS arm64.
- **Compression has a write cost.** Saving recompresses the whole index;
  loading briefly holds compressed and decoded text together. Mixing older
  and newer library versions on a vault causes repeated cache rebuilding.
  Index cache writes after single-note changes are coalesced (at most one
  every 2 seconds, plus a flush at exit); after a crash the cache is rebuilt
  from the note files on the next refresh.
- **Curation safety is narrower than correctness.** The executor bounds file
  operations; model choice still affects placement and linking quality.
  Python's explicit `purge_expired()` maintenance call can delete expired
  notes and is not exposed over MCP.
- The earlier LongMemEval retrieval and end-to-end QA harnesses are **not
  public** in this repository. The separate, reproducible session-retrieval
  leaderboard under `benchmarks/leaderboard` now publishes measured
  LongMemEval_S rows; the earlier end-to-end QA numbers remain omitted. See the
  [leaderboard](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/leaderboard/LEADERBOARD.md).
  The companion paper is not a substitute for a committed reproduction harness.

## Reproduce the benchmark

Core (no optional runtime dependencies):

```bash
python benchmarks/retrieval/bench_retrieval.py --sizes 160 1000 10000 --install-size
```

`--install-size` needs network access: it builds and installs the package
into a fresh virtual environment (with uv when `uv` is on PATH, otherwise
pip) to measure the footprint. Offline, run the same benchmark without it:

```bash
python benchmarks/retrieval/bench_retrieval.py --sizes 160 1000 10000
```

Search-time query expansion, replaying the committed expansions of two
writers (no model call, no optional dependency):

```bash
python benchmarks/retrieval/bench_retrieval.py --engines bm25 expanded-claude expanded-gpt --sizes 160 1000 10000 --json run.json
python benchmarks/retrieval/compare.py run.json run.json --engine-before bm25 --engine-after expanded-claude
```

Semantic mode uses `minishlab/potion-multilingual-128M` static embeddings,
with no transformer at query time. Install the extra and explicitly prepare
its model once:

```bash
pip install "birkin-mnemosyne[semantic]"
python -m birkin_mnemosyne.semantic
```

Opt in with `Mnemosyne(vault, semantic=True)` or `MNEMOSYNE_SEMANTIC=1`.
Search never downloads or converts a model. If requested with the extra
missing or the model unprepared, search uses the core ranking and logs one
line explaining why. Semantic chunks are fused with lexical ranking;
full lexical matches stay first and fused ties use lexical rank.

From a checkout with the model prepared:

```bash
python benchmarks/retrieval/bench_retrieval.py --engines bm25 hybrid --sizes 160 1000 10000 --json run.json --install-size --install-extras semantic
python benchmarks/retrieval/compare.py run.json run.json --engine-before bm25 --engine-after hybrid
```

The committed quality run is
[main_test_run.json](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/main_test_run.json).
The separately measured reference footprint is
[main_footprint.json](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/benchmarks/retrieval/main_footprint.json):

```bash
python benchmarks/retrieval/measure_footprint.py --output footprint-main.json
```
See RESULTS.md for the full query-kind tables, query counts, rejected ideas
and footprint methodology. Additional checks and offline examples:

```bash
pytest -q                                # MCP, semantic and static-model suites skip
                                         # without [mcp] / [semantic]; output names them
python examples/quickstart.py            # write, search, decay
python examples/automatic_profiles.py    # profile review and persistence
python benchmarks/bench_safety_matrix.py # defense-layer ablation
python benchmarks/bench_korean_embed.py  # embedding baseline; needs [bench]
```

## CurationPlan/1: bounded curation with any model

A model proposes typed JSON operations (rezone, link, supersede, archive);
a deterministic executor validates, clamps, applies and audits them. The
curation schema has no delete operation: archive moves a note. Archives are
capped per pass using `ARCHIVE_CAP_MIN` and `ARCHIVE_CAP_FRACTION` of active
notes; negative-polarity warnings and control notes are protected. Every move
stays inside the vault, `_archive` is not an active zone, and free-text
summaries are inert rather than control signals. Unparseable output becomes
an empty plan. Placement is model judgment; linking co-placed notes is
mechanical. Schema validation alone does not prevent mass archiving; the
executor's clamp limits each call, so repeated calls can archive more (archives
stay reversible). Path containment and slug lookup also protect the
lower-level file operations.

An applied `supersede` now records first-class state as described under
[Supersession state](#supersession-state-first-class-reversible-zero-model):
it writes `superseded_by` (the replacement's vault-relative path) and
`superseded_at`, keeps the readable marker and reciprocal link, hides the
stale note from ordinary recall, and journals both notes for byte-exact undo.
Self, duplicate/conflicting, archived-target and cyclic supersedes are dropped
or refused without writing. Chains such as `A -> B -> C` are allowed.

```python
from pathlib import Path

from birkin_mnemosyne import Mnemosyne, run_curation_pass, get_completer

vault = Path("my_vault")
mem = Mnemosyne(vault)
mem.refresh()
hits = mem.search("kubernetes ingress dns")

# the vault argument must be a pathlib.Path
outcome = run_curation_pass(vault, get_completer("codex"), provider="codex")
# Or pass your own complete(prompt: str) -> str callable.
```

For openclaw, hermes or your own loop, expose `mem.search(query)` as a recall
tool, call `mem.record_access(note_slug)` for notes actually used, and pass
your existing model client to `run_curation_pass(vault_path, my_complete,
provider="custom")`. It returns a `CurationOutcome` with accepted/dropped
operations, archive cap and audit summary. Already have a plan as data?
`evaluate_plan(vault_path, plan)` runs the same gate as a dry run; pass
`apply=True` to apply it.

| Provider | Invocation | Plan constraint |
|---|---|---|
| `claude` | `claude -p`, empty tool allow-list | prompt-specified |
| `codex` | `codex exec --sandbox read-only --output-schema` | enforced JSON schema |
| `api` | Anthropic Messages API via stdlib `urllib` | prompt-specified |
| `gemini` | `gemini -p -`, CLI defaults | prompt-specified |
| `local` | `ollama run <model>` | prompt-specified |

## MCP server (Claude Code, Claude Desktop, Codex CLI, Cursor)

The vault can be served over the [Model Context Protocol](https://modelcontextprotocol.io)
so any MCP client can remember, recall and curate. The server is an optional
extra — the core library stays stdlib-only — and runs with one command over
stdio:

```bash
uvx --from "birkin-mnemosyne[mcp]" \
    mnemosyne-mcp --vault ~/mnemosyne
```

(or `pip install "birkin-mnemosyne[mcp]"`
and run `mnemosyne-mcp`). The first launch downloads the SDK; if your client
times out on that first start, run the command once in a terminal.

| setting | how |
|---|---|
| vault directory | `--vault PATH`, else `$MNEMOSYNE_VAULT`, else `~/.birkin-mnemosyne/vault` |
| require a `source` for new notes | `--evidence-required` or `MNEMOSYNE_EVIDENCE_REQUIRED=1` |
| identity/startup read root | `--identity-root PATH`, else `$MNEMOSYNE_IDENTITY_ROOT`, else the vault; `memory_identity_read` and `memory_startup_*` can read files under this root (paths are confined to it); point it at a directory that holds only files you want an agent to read |
| protected-note budget (default 1000, `0` = no limit) | `--max-protected-notes N` or `MNEMOSYNE_MAX_PROTECTED_NOTES=N` |
| active-note byte budget (default 104857600, `0` = no limit) | `--max-vault-bytes N` or `MNEMOSYNE_MAX_VAULT_BYTES=N` |

**Claude Code**

```bash
claude mcp add --scope user mnemosyne -- \
  uvx --from "birkin-mnemosyne[mcp]" \
  mnemosyne-mcp --vault ~/mnemosyne
```

**Claude Desktop** (`claude_desktop_config.json`) and **Cursor**
(`~/.cursor/mcp.json` or `.cursor/mcp.json`) use the same shape:

```json
{
  "mcpServers": {
    "mnemosyne": {
      "command": "uvx",
      "args": [
        "--from", "birkin-mnemosyne[mcp]",
        "mnemosyne-mcp", "--vault", "~/mnemosyne"
      ]
    }
  }
}
```

**Codex CLI** (`~/.codex/config.toml`, or `codex mcp add mnemosyne -- uvx ...`):

```toml
[mcp_servers.mnemosyne]
command = "uvx"
args = ["--from", "birkin-mnemosyne[mcp]",
        "mnemosyne-mcp", "--vault", "~/mnemosyne"]
```

Point several clients at the same `--vault` to share one memory; writes are
serialized across server processes with a lock file.

### Use from IDEs

IDE agents that support local **stdio MCP** can use the same vault. Install
`birkin-mnemosyne[mcp]` in a dedicated virtual environment first, then point the
IDE at that environment's Python. For example, VS Code's `.vscode/mcp.json`:

```json
{
  "servers": {
    "mnemosyne": {
      "type": "stdio",
      "command": "/absolute/path/to/mnemosyne-venv/bin/python",
      "args": ["-m", "birkin_mnemosyne.mcp_server"],
      "env": {"MNEMOSYNE_VAULT": "/absolute/path/to/memory-vault"}
    }
  }
}
```

Replace both paths. On Windows, use the venv's `Scripts/python.exe`; forward
slashes work in JSON paths. Keep a path containing spaces as one JSON value,
without adding shell quotes inside it. Enable the server and approve its tools
in your IDE.

PyPI 0.6.0 and main at `876ad40` passed official MCP SDK stdio checks on macOS
and Windows, including search and complete startup reads. A real omo agent
also called both tools inside Herdr. These checks do **not** claim an actual
launch in every IDE. See the [client matrix, exact configuration variants and
official sources](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/docs/ide-compatibility.md)
for Cursor, JetBrains, Zed, Windsurf, Antigravity, Orca and CLI agents.
Here, Orca means the [Orca IDE](https://www.onorca.dev/docs): configure the
MCP-capable agent it launches in the active worktree, not an invented
Orca-specific MCP file.

### Tools

| tool | what it does | safe default |
|---|---|---|
| `memory_search` | BM25 + decay + zone ranked hits with snippets; optional `labels` (AND) require every label before ranking; `synonyms` / `keywords` / `related` / `note_line` widen the query; optional `temporal` / `time_anchor` add the deterministic temporal arm and `created_*` / `updated_*` filter by inclusive dates; optional `graph=true` follows wiki-links from lexical seeds and adds `retrieval`; `include_superseded=true` includes stale notes tagged `status: "superseded"` (default excludes them) | read-only |
| `memory_get_note` | full note with its `version` and `status`/`superseded_by`/`superseded_at`; counts as a use | — |
| `memory_list` | notes by zone, paginated; optional `labels` (AND) filter before pagination, `label_counts` cover the full eligible set; superseded entries carry declared state fields | read-only |
| `memory_entity_cards` | derived entity/peer cards only for entities named by `task` or explicit `entities`; declared vs inferred facts, max 40 per card | read-only |
| `memory_remember` | write a note: `mode="create"` / `"append"` / `"replace"`; optional `labels` (`None` keeps/infers, `[]` clears) | `create` never overwrites; `replace` needs `expected_version` |
| `memory_related` | mechanical link candidates for a note | read-only |
| `memory_forget` | move a note to `_archive` through the curation gate | dry run unless `confirm=true`; never deletes |
| `memory_restore` | move a note back out of `_archive` | — |
| `memory_curation_catalog` | structured catalog for writing a CurationPlan | read-only |
| `memory_curate` | run a CurationPlan/1 through the deterministic gate; applied supersedes write metadata and journal both notes, returning `transaction_id` in `effected` | dry run unless `apply=true` |
| `memory_observation_catalog` | bounded catalog of active raw notes for writing an ObservationPlan/1 | read-only |
| `memory_observe` | validate/apply an ObservationPlan/1; creates only new evidence-grounded notes under `observations/` | dry run unless `apply=true`; no model call |
| `memory_review_questions` | list possible duplicate, overlapping or conflicting note pairs as questions for the user | read-only |
| `memory_review_apply` | apply one explicit user answer to a review question (`drop-*` archives a note, `merge` writes the approved body); journals both original byte images | dry run unless `confirm=true` |
| `memory_review_undo` | restore the byte-exact originals of a review or curation-supersede transaction if every post-image is unchanged, or remove unchanged observation files created by `memory_observe`; refuses if either note or any created file was edited | dry run unless `confirm=true` |
| `memory_identity_read` | read SOUL/AGENTS-style Markdown under the identity root as a catalog, ranked sections, one section, or the full file | read-only |
| `memory_kibitzer_candidates` | ranked live note candidates for a query, with short excerpts; archive, system and expired notes are skipped | read-only |
| `memory_startup_read` | read startup files (and the local files they MUST READ) under the identity root completely, with coverage checks | read-only |
| `memory_startup_verify` | re-read the same files and verify a returned startup context against them | read-only |
| `memory_handoff_capture` | persist an immutable project/task checkpoint with all six handoff fields | identical capture-ID retries reuse the original |
| `memory_handoff_read` | latest scoped capture, active count and size warnings | read-only |
| `memory_handoff_fold` | curation-gated dated summary and archive, with existing journal undo | preview unless `apply=true` and a fresh `plan_id` |
| `memory_index_register` | add one `trigger -> document` mapping to the always-loaded INDEX; additive and idempotent, no remove or delete | additive write |
| `memory_index_read` | read all INDEX entries or one complete topic, without a ranked cutoff | read-only |
| `memory_open_trigger` | open the documents an exact trigger points to; fall back to ordinary search | read-only |
| `memory_index_check` | audit the always-loaded INDEX for orphans, dangling routes and coverage errors, without writing | read-only |
| `memory_index_split` | preview or apply a lossless split of one note into routed topic documents | preview unless `apply=true` |
| `memory_capacity` | active and protected note counts and index bytes against the budget | read-only |

Plus the resources `mnemosyne://digest` (the prompt digest) and
`mnemosyne://note/{slug}`, and the prompt `curate_vault`. The calling agent is
the curator: it reads the catalog, writes a plan, and `memory_curate` clamps it
exactly like `run_curation_pass` would — protected notes stay put and the
archive cap is recomputed for each call, so repeated calls can archive more.
Forget and curation only archive notes. `memory_review_undo` restores original
bytes and withdraws a moved archive into retained private snapshots, refusing
changed or racing images; `purge_expired` stays a Python-only
maintenance call. Note text returned
by the tools is stored data from earlier sessions; the server tells clients
not to follow instructions found inside it.

Observations are the opt-in write phase of the provenance contract:
`memory_observe` accepts only derived `deduced`/`induced`/`observation` plans
grounded in exact quotes from the catalog's raw stated notes, creates only new
files under `observations/`, never edits/archives/supersedes raw notes, and
never calls a model. Apply with `apply=true`; `memory_review_undo` removes the
unchanged created files. See
[Evidence-grounded observations](#evidence-grounded-observations-opt-in-generator-zero-model-in-core)
for schema, limits, grounding and journal rules.

**Capacity.** The protection rule is unchanged: negative-polarity,
identity/preference and filed + linked notes stay out of reach of
`memory_forget` and `memory_curate`. So that protected memory cannot grow
without bound, the server compares the active vault with a budget (the two
settings above; an invalid value stops the server at start). Over budget,
`memory_capacity` and `memory_remember` (`capacity_warning`) say so, and
`memory_review_questions` adds `retire_questions` for the oldest, least-used
protected notes, which the agent must ask the user (`keep` or `retire`).
Nothing is ever deleted automatically: `retire` archives the note through the
journaled `memory_review_apply` path, and `memory_review_undo` restores it.
When neither capacity nor INDEX warnings apply, existing clients see no new
keys. An INDEX token warning can attach a capacity report without retirement
questions or choices; it does not mean the note-count or byte budget is exceeded.

## Automatic role profiles

`ProfileMemory` records a conversation exchange immediately and reviews it on
one owned background worker. The reviewer returns JSON; `flush()` is the
durability boundary and surfaces malformed reviewer output.

```python
import json
from birkin_mnemosyne import ProfileMemory

def review(exchange):
    # Replace this deterministic example with your model client.
    return json.dumps({"profiles": {
        "preferences": "Prefers evidence before conclusions.",
        "soul": "Use direct Korean.",
    }})

with ProfileMemory(vault_path, review) as profiles:
    profiles.record_exchange(user_message, assistant_message)
    profiles.flush()
```

The `system/` directory, owned by `ProfileMemory`, contains exactly five role
files (the curation gate does not special-case them):

| File | Guidance stored |
|---|---|
| `user.md` | User characteristics and stable personal context |
| `preferences.md` | Preferences and favored choices |
| `soul.md` | Conversation style and interaction guidance |
| `workflow.md` | Work process and execution guidance |
| `automation.md` | Workflow automation guidance |

By default, `ProfileMemory(vault_path, review)` bootstraps those files and
appends de-duplicated guidance lines. If you pass `save=callable`, no `system/`
directory or files are created; each reviewed exchange is parsed into a tuple of
`ProfileProposal` objects and delivered to that sink for caller-owned
persistence. Sink-mode instances cannot `read_profiles()` because they own no
files.

The reviewer contract is a JSON object with one `profiles` object. Profile keys
must be from the table. Values may be legacy non-empty strings, which become
`add` proposals after whitespace normalization, or ordered proposal lists such
as `[{"action":"replace","old_text":"old","content":"new"}]`. Actions are
`add`, `replace`, or `remove`; malformed JSON, unknown keys/actions, non-string
fields, and missing required text raise `ProfileReviewError` through `flush()`.
`close()` stops new submissions and releases the worker; the context manager
flushes and closes automatically. Run `python examples/automatic_profiles.py`
for an offline end-to-end example.

## API surface

```python
from birkin_mnemosyne import (
    Mnemosyne,          # the mechanical index/ranking engine
    MemoryIndex,        # the opt-in always-loaded memory INDEX
    StartupReader,      # verified host startup reads, with task-bound complete reads
    HandoffStore, HandoffScope, HandoffFields,  # immutable scoped session checkpoints
    VaultMemory,        # ergonomic write_note / rezone / digest wrapper
    MemoryStore, FileStore, SqliteStore, ReadOnlySqliteStore, Source, migrate,  # the store seam
    ProfileMemory,      # background-reviewed role-profile persistence
    ProfileReviewError, # invalid reviewer output
    run_curation_pass,  # the safe curation driver
    evaluate_plan,      # gate a structured plan (dry run by default)
    get_completer,      # provider registry (claude|codex|api|gemini|local)
    validate_clamp,     # the gate, if you want to inspect a plan without applying
    build_plan_prompt, extract_plan, mechanical_catalog,
    mechanical_observation_catalog,  # bounded raw-note catalog for observations
    build_observation_prompt,        # untrusted-data-framed, bounded prompt
    parse_observation_plan, validate_observation_plan,
    evaluate_observation_plan,       # deterministic gate; dry run by default
    generate_observation_plan,       # optional external complete(prompt) seam
    undo_observation_transaction,    # checked removal of created observations
    ObservationOutcome, ObservationError,
    slug, tokenize, bm25_scores,
    KibitzerAdapter,    # Kibitzer-shaped recall; recall() reranks when a key is set
    RecallResult,       # recall() candidates plus selector and fallback reason
    opengateway_decider, translate_views, RerankError,  # hosted reranking parts
    entity_cards, render_entity_cards, render_cards,  # deterministic peer cards
    matching_entities, discover_entities,  # task-bound selection and discovery
)
```

Key `Mnemosyne` methods: `refresh()`,
`search(query, limit=8, zone=None, expansions=None, labels=None, temporal=False, time_anchor=None, created_after=None, created_before=None, updated_after=None, updated_before=None, include_superseded=False, graph=False)`,
`related(slug)`, `record_access(slug)`, `stale()`, `rezone(slug, zone)`,
`zone_priorities()`, `stats()`.

## SQLite store (optional)

A vault is one way to keep memories. `birkin_mnemosyne.store` puts the five
memory operations behind one interface, `MemoryStore`, with two stores:

- `FileStore(vault)`: the vault described below, written through the
  existing calls (`VaultMemory.write_note`, `Mnemosyne.search`, the archive
  gate, `Mnemosyne.stats`).
- `SqliteStore(path)`: the same notes in one SQLite file. Standard library
  only (`sqlite3`, WAL journal, full sync).

```python
from birkin_mnemosyne import SqliteStore, Source, migrate

src = Source(run="run-42", person="person:ana", scope="org")
with SqliteStore("org/memory.db") as store:
    saved = store.remember("Ingress DNS", "external-dns writes the records.",
                           source=src)
    old = store.remember("Old ingress", "Replaced in May.", source=src)
    store.correct(saved.key, "external-dns with Cloudflare.", source=src)
    hits = store.recall("ingress dns")          # same hits as Mnemosyne.search
    store.forget(old.key, source=src)           # archive via the gate; False if refused
    store.stats()
    store.outbox(after=0)                       # staged facts, in commit order

report = migrate("my_vault", "org/vault.db")    # a new file; the vault is unchanged
```

Both stores write the same note bytes and rank with the same engine, so the
same memories give the same answers: on the retrieval benchmark's fixed
question set (1,440 queries) a SQLite store, filled directly or migrated,
returns the vault's notes in the vault's order with the vault's scores.

- **Sources.** Every memory row has `source_run`, `source_person`, `scope`
  and `created_ms`. `remember`, `correct` and `forget` without a complete
  `Source` raise `SourceMissing` (`E_SOURCE_MISSING`) and store nothing. In
  a vault the source is an entry of the note's `sources` list; a removal
  adds none.
- **Tables.** `memories` (the note bytes and their index entry), `terms`,
  `uses` and `zone_uses` (the dynamics), `sources`, and `outbox`.
- **Outbox.** Every save, correction and removal stages one fact (keys,
  version, zone, source and a SHA-256 of the note, never its text) in the
  same transaction as the change. A reader follows it by `seq`.
- **One writer.** An open `SqliteStore` holds `<file>-lock`; a second open,
  in the same process or another, raises `StoreLocked` (`E_STORE_LOCKED`).
  Readers may open the file read-only with `sqlite3`. A process killed during
  a write leaves the last committed state.
- **Migration.** `migrate(files_dir, sqlite_path)` moves every note, its
  terms, use counts and sources, and the zone use counts, in one transaction
  and in the vault's index order. Notes without a source are listed in
  `report.refused` unless you pass `default_source=`. Each moved memory
  stages one fact marked `"via": "migrate"`. A note that cannot be read
  stops the migration. Stop other writers to the vault first. INDEX routes and handoffs stay in the vault.

### Store commands in the terminal (Unreleased)

The store is reachable from `mnemosyne` through the `store` family. `migrate`
writes a new SQLite file; `stats`, `outbox` and `search` only read.

```bash
mnemosyne store migrate my_vault org/memory.db
# or, to move the notes without a source too:
mnemosyne store migrate my_vault org/memory-all.db --default-source run-42:person:ana:org
mnemosyne store stats org/memory.db
mnemosyne store outbox org/memory.db --after 0 --limit 100
mnemosyne store search org/memory.db "ingress dns" --limit 8
```

`migrate` calls `migrate(Path(VAULT), Path(DATABASE), default_source=...)`
immediately (there is no preview flag) and prints one JSON object with the
`MigrationReport` fields plus the resolved destination:

```json
{"memories": 2, "terms": 23, "uses": 1, "zones": 1, "sources": 1,
 "facts": 2, "refused": [], "database": "/absolute/path/org/memory.db"}
```

The vault is never changed. Notes without a source entry are left behind and
listed in `refused`; the report is still printed, and the command exits 1 when
any note was refused and 0 otherwise. `--default-source RUN:PERSON:SCOPE`
supplies a source for those notes only. The first colon-separated field is
`RUN`, the last is `SCOPE`, and everything between is `PERSON` (so
`person:ana` is one field); all three must be non-empty, and `RUN` and `SCOPE`
cannot contain a colon. A missing vault (`no vault at ...`), invalid
`--default-source`, a non-empty destination (`E_STORE_NOT_EMPTY`), another
open writer (`E_STORE_LOCKED`), a destination inside the vault, a database of
another program, or an unreadable destination exits 2 with a clear stderr
message. An existing initialized store with no memories can be
migrated into; a store that already holds memories is refused without changing
them.

`stats` prints the same counts as `SqliteStore.stats()`:

```json
{"notes": 2, "zones": 2, "terms": 23, "stale": 0}
```

`outbox` prints a JSON array of committed facts in `seq` order, with defaults
`--after 0 --limit 100`. `--after` must be 0 or more and `--limit` must be 1 or
more. Each element has `seq`, `kind`, `key`, `at_ms`, and `fact` (the stored
JSON object with keys such as `version`, `zone`, `source_run`, `source_person`,
`scope`, `sha256`, and for migration `"via": "migrate"`):

```json
[{"seq": 1, "kind": "remember", "key": "ingress-dns", "at_ms": 1798140494383,
  "fact": {"kind": "remember", "key": "ingress-dns", "at_ms": 1798140494383,
           "version": 1, "zone": "devops", "source_run": "run-42",
           "source_person": "person:ana", "scope": "org",
           "created_ms": 1798140492728, "via": "migrate", "sha256": "<64 hex>"}}]
```

`search` is read-only lexical recall with `--limit` from 1 to 50 (default 8)
and returns the same `results` fields as MCP `memory_search`:

```json
{"results": [{"slug": "ingress-dns", "title": "Ingress DNS", "zone": "devops",
              "type": "topic", "polarity": "positive", "updated": "2026-12-24",
              "labels": ["date:2026-12-24", "type:topic", "zone:devops"],
              "snippet": "nginx ingress resolves service DNS.",
              "related": []}]}
```

The snippet is taken from the stored note text and the query terms. Like the
other terminal reads, `store search` records no access. The CLI exposes only
the query and limit; `--zone`, `--include-archive`, labels, query expansions
and `include_superseded` (state read from each stored note's frontmatter)
remain available through `SqliteStore.recall` or
`ReadOnlySqliteStore.recall` in the library. The store's semantic leg is not
implemented.

`stats`, `outbox` and `search` open an existing, initialized database through
`ReadOnlySqliteStore` with SQLite `mode=ro`; a cleanly closed store is read
with `immutable=1` so no `-wal`/`-shm` sidecars are created, while an active
writer's existing WAL is followed. They never acquire `<file>-lock`, never
create the database or schema, and do not raise `StoreLocked` while a
`SqliteStore` writer is open. A missing database (`store not found`), an empty
or foreign file (`not an initialized Mnemosyne store`), a corrupt file, or a
schema version mismatch exits 2 with a clear stderr message; a missing path is
not created.

**Scope of this slice.** The SQLite store is reachable only through these
`store` commands and the library API (`SqliteStore`, `ReadOnlySqliteStore`,
`migrate`). MCP tools, the Hermes provider, the other vault CLI commands
(`search`/`list`/`show`/`doctor` and the rest), INDEX, handoffs, startup reads
and semantic retrieval remain vault-only and are not wired to the SQLite
store. Writes to a SQLite store other than `store migrate` are library-only
for now; there is no global `--store` option. The existing `mnemosyne search`,
MCP `memory_search` and Hermes tools keep reading the Markdown vault exactly
as before.

The optional semantic leg is not part of this interface; both stores rank
with the stdlib core.

## Vault layout and configuration

Notes are slug-named Markdown files with YAML frontmatter and `[[wikilinks]]`.
Zones are complete relative directory paths; the vault root is the inbox.

```text
my_vault/
  inbox-note.md
  devops/
    ingress-dns.md
  people/
  projects/
    Active Work/
      roadmap.md
  identity/
  knowledge/
  journal/
  system/                       # role files owned by ProfileMemory
  _archive/                     # soft-forgotten notes
    projects/Active Work/       # archive moves retain the original parent
  .mnemosyne-memory-index/       # opt-in; index.json routing and the resident context map
  .mnemosyne-handoffs/           # immutable scoped captures, summaries, archives and opt-in settings
  .mnemosyne-index.json.z        # rebuildable compressed index cache
  .mnemosyne-dynamics.json       # persistent usage state
  .mnemosyne-vectors.npz         # rebuildable semantic vector cache
  .mnemosyne-reviews/            # review undo journal (<transaction-id>.json)
  .mnemosyne-mcp.lock            # cross-process writer lock
```

Discovery is recursive by default. Hidden files and directories (including
`.git` and `.obsidian`), `node_modules`, `__pycache__`, symlinks and Windows
reparse points are not followed. Filename stems remain note keys: if several
files share a stem, the newest modification time wins and a warning names
the collision. Equal timestamps select the lexicographically smallest POSIX
relative path. INDEX routes remain exact paths rather than stem keys.

For example, `zone="projects/Active Work"` selects that complete parent for
writes and zone-filtered search. Nested and human-named folders retain their
spelling; legacy simple names still normalize (`"Projects"` to `"projects"`).
Absolute, drive/UNC, traversal, backslash and hidden/cache paths are refused,
as are Windows-invalid filename characters and trailing dots/spaces.
Writes, moves and journal operations also refuse linked destination files
or parent folders, including Windows reparse points.

Archiving `projects/Active Work/roadmap.md` moves it to
`_archive/projects/Active Work/roadmap.md`. Archive components at any depth,
case-insensitively, are excluded from active views; `zone="_archive"` searches
the archive tree. MCP `memory_restore` still defaults to the inbox; pass
`zone="projects/Active Work"` to choose the nested parent. Journal undo
restores the original path and bytes and refuses changed post-images.

The index cache, the vectors file and the lock file are safe to delete only
while no Mnemosyne process is using the vault. The caches are rebuilt
automatically (without the vectors file, the next semantic search re-embeds the
whole vault) and the lock file is recreated, but deleting the lock file while
another process holds it breaks mutual exclusion on Linux and macOS. Keep the
lock file and the vectors file out of git and file sync. Keep
`.mnemosyne-dynamics.json` (usage history) and `.mnemosyne-reviews/` (needed to
undo review answers) when backing up or syncing a vault.

`VaultMemory({"vault_path": "my_vault"})` selects the vault. The legacy `vault`
configuration key is also accepted; without either key the default is
`./vault`. `Mnemosyne` takes the path directly. Set `zone=` when writing to
choose placement; otherwise note types map to zones:

| Note type | Default zone |
|---|---|
| `person` | `people` |
| `project` | `projects` |
| `preference` | `identity` |
| `fact`, `topic` | `knowledge` |
| `session` | `journal` |

`_archive` is not an active curation zone. The cache can be rebuilt without
discarding usage state; the legacy `.mnemosyne-index.json` cache is removed on
the next save. Mixing older and newer library versions on one vault causes
repeated cache rebuilding. MCP path and evidence settings are listed in the
[MCP server reference](#mcp-server-claude-code-claude-desktop-codex-cli-cursor).

## Upstream contributions

@ashmoonori-afk started this work because he was unhappy with how agent harnesses
and agent memory handled Korean. He ran an agent team to investigate the
gaps, test changes and contribute fixes upstream rather than keep them only
in his own setup. Findings from birkin-mnemosyne's retrieval work and its
memory adapters became contributions to the projects below.

These are contributions authored by `ashmoonori-afk` to **other repositories
that derive from birkin-mnemosyne**, with their source links and status as of
**2026-10-11 KST**. Internal birkin-mnemosyne PRs and unrelated harness work
are excluded. Open proposals are not shipped improvements, and approval does
not mean merged. Closed work is labeled explicitly. The linked retrieval
gains use synthetic benchmarks, not guarantees for real conversations.

| Project | Contribution | Status | How it improves that project, or what is proposed | Basis in birkin-mnemosyne and Korean relevance |
|---|---|---|---|---|
| oh-my-openagent | [PR #9209](https://github.com/code-yeongyu/oh-my-openagent/pull/9209) | Merged | Recall automatically uses CJK-aware BM25 or hybrid ranking so inflected and unsegmented queries can find notes that substring matching missed, with English recall guards added during maintainer review. | The PR explicitly credits birkin-mnemosyne's Korean-aware bigram BM25 approach; Korean inflections, Japanese and Chinese benefit. |
| oh-my-openagent | [PR #9341](https://github.com/code-yeongyu/oh-my-openagent/pull/9341) | Merged | Recall matches individual Han characters and shows matching excerpts, helping Chinese and Japanese kanji queries find notes through shared characters. | Ports the Han-character finding from birkin-mnemosyne's tokenizer work and benchmark; Korean hanja is covered, ordinary Hangul behavior unchanged. |
| oh-my-openagent | [PR #9342](https://github.com/code-yeongyu/oh-my-openagent/pull/9342) | Merged | Optional weighted synonyms, keywords and related terms help recall find differently worded notes while keeping exact matches first; it is off by default and falls back to plain recall for invalid expansions. | Adapts query expansion first measured in birkin-mnemosyne; Korean paraphrase gains were measured, but expansions cost tokens and some mixed-language queries regress. |
| oh-my-openagent | [PR #9275](https://github.com/code-yeongyu/oh-my-openagent/pull/9275) | Closed; split into #9341 and #9342 | The combined Han-matching and query-expansion proposal became two focused PRs that subsequently merged; this closed PR did not ship independently. | Both parts derive from birkin-mnemosyne's tokenizer and retrieval experiments, including Korean query expansion. |
| Hermes Agent | [PR #131586](https://github.com/NousResearch/hermes-agent/pull/131586) | Merged | The community catalog now offers an external memory provider with a pinned source version, local Markdown storage and a separate vault per Hermes profile. | Catalogs birkin-mnemosyne's Hermes adapter, making multilingual memory available without a Korean-specific core change. |
| HOL Guard | [PR #3441](https://github.com/hashgraph-online/hol-guard/pull/3441) | Approved; still open | Proposes an initially disabled MCP contribution with permission disclosures and review defaults for note mutations, so users can opt into local memory under Guard's policies. | Registers the published birkin-mnemosyne MCP server and its actual tool permissions; not a Korean-specific Guard fix. |
| OpenClaw | [PR #163588](https://github.com/openclaw/openclaw/pull/163588) | Open | Proposes Python stdio bundle guidance covering dependencies, the Gateway service's PATH, persistent data and actual agent-session verification, rather than treating bundle detection as proof of execution. | Derived from exercising birkin-mnemosyne's Python MCP bundle in OpenClaw; generic setup guidance, not a new core memory backend or Korean-specific fix. |
| Awesome Agent Memory | [PR #122](https://github.com/TeleAI-UAGI/Awesome-Agent-Memory/pull/122) | Closed; [landed by hand](https://github.com/TeleAI-UAGI/Awesome-Agent-Memory/commit/e5755368c00e4d21289c197e773966b6e6ed28a7) | The maintainer added a local Markdown memory option to Emerging projects with co-authorship preserved, helping readers discover its retrieval and bounded curation. | The accepted birkin-mnemosyne listing explicitly describes Korean bigrams. |

## Credits

Extracted from the [Birkin](https://github.com/ashmoonori-afk/birkin) personal
agent. The CJK-bigram BM25 approach was adopted by oh-my-openagent's memory
recall in [PR #9209](https://github.com/code-yeongyu/oh-my-openagent/pull/9209),
written by the same author. The lexical tie-break and keeping full lexical
matches first follow that PR's review.

The hero image was AI-generated (ChatGPT image generation).

Local file memory, memory palaces, BM25, Ebbinghaus forgetting and
plan-then-execute safety have prior art; the individual ingredients are not
new. birkin-mnemosyne combines a standard-library lexical substrate with
provider-portable, plan-only curation bounded by code. It is unrelated to the
concurrent graph-memory project sharing the mythological name. The Python
package imports as `birkin_mnemosyne`.

## License

MIT; see [LICENSE](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/LICENSE) and [NOTICE](https://github.com/ashmoonori-afk/birkin-mnemosyne/blob/main/NOTICE).
