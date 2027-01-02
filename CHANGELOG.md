# Changelog

## Unreleased

### Added

- Opt-in deterministic temporal retrieval arm and structured date filters
  (stdlib only, no model/NLU). `Mnemosyne.search` and `VaultMemory.search`
  accept optional `created_after`/`created_before`/`updated_after`/
  `updated_before` — strict inclusive `YYYY-MM-DD` UTC bounds on note metadata
  (missing/malformed fields never match; non-string or malformed bounds raise
  `ValueError` before refresh/lookup) — plus `temporal: bool = False` and
  `time_anchor` (date/datetime/ISO string, default UTC date of `now`). MCP
  `memory_search`, Hermes `birkin_memory_search`, CLI `mnemosyne search`
  (`--temporal`, `--anchor`/`--time-anchor`, `--created-after` etc.) and the
  store `recall` methods forward the same options with strict surface
  validation. The temporal arm recognises only documented English/Italian
  phrases (`today`/`oggi`, `yesterday`/`ieri`, `this week`/`questa settimana`,
  `last week`/`settimana scorsa`, `last N days`/`ultimi N giorni` for N 1..365,
  `this month`/`questo mese`, `last month`/`mese scorso`) and embedded ISO
  dates; weeks start Monday, months are calendar months. No phrase means no
  arm and an unchanged default result. Candidates are active/visible notes with
  `created` or `updated` UTC date inside the inclusive window, ranked by newest
  in-window date then key (cap `FUSE_DEPTH=100`) and fused through RRF with
  `TEMPORAL_WEIGHT=1.0` beside lexical (1.0) and optional semantic (0.4, or
  1.0 for mostly Han/kana); exact full-lexical-cover pins stay ahead and
  temporal-only hits cannot bypass labels/zone/archive/expiry/date filters.
  When a window is detected hits add `temporal_rank`, `temporal_date` and
  `temporal_window`; off/no-window payloads are unchanged, budgets count the
  complete hits, and search never records access. Added
  `benchmarks/temporal/` as an opt-in synthetic micro-benchmark (default 0/17
  queries hit, temporal arm 132 hits on 17/17, all in-window) — mechanism
  evidence only, not a real-vault quality or vendor claim. README, README.ko
  and Hermes README document the options and limits.
- Hardened the temporal arm and date filters after review.
  Visibility/eligibility (labels, date bounds, archive scope/`include_archive`,
  expiry, zone) now filters lexical, semantic and temporal candidates BEFORE
  every candidate cut, so archived, expired or out-of-zone high-scoring notes
  cannot consume candidate slots and hide the one active result (for example
  one active note dated `today` plus 35 archived notes containing `today`
  returns the active note). Date bounds, labels, zone and visibility also
  reach `_semantic_ranking` and are applied before its top-`FUSE_DEPTH` cut,
  so 150 older semantically high notes no longer hide the one recent match
  with `updated_after` (all four `created_*`/`updated_*` bounds apply). A
  recognised temporal phrase whose calendar arithmetic would leave
  `0001-01-01..9999-12-31` for an extreme `time_anchor` (for example
  `0001-01-01` with `yesterday`/`last week`, or `9999-12-01` with
  `this month`) now raises a clear `ValueError` before refresh/lookup instead
  of `OverflowError`, mapped to MCP `ToolError`, Hermes `InvalidArgument` and
  CLI exit 2; normal windows on representable boundary days still work.
- Guarded year-boundary UTC conversion for offset datetime strings: ISO
  datetimes whose UTC conversion would leave `0001-01-01..9999-12-31` (for
  example `0001-01-01T00:00:00+09:00` or `9999-12-31T23:59:59-09:00`) return
  `None` from note-date parsing, so such notes are treated as
  missing/malformed and never match date filters or the temporal arm and never
  crash plain, temporal or date-filtered search. As `time_anchor` the same
  strings raise a clear `ValueError` with `temporal=true` or `temporal=false`
  (MCP `ToolError`, Hermes `InvalidArgument`, CLI exit 2 without traceback),
  never `OverflowError`; normal timezone conversions are unchanged.
- Evidence-grounded observation notes (opt-in generator, zero model in core).
  New stdlib module `birkin_mnemosyne.observations` with lazy package exports,
  `ObservationOutcome`/`ObservationError`, `mechanical_observation_catalog`,
  `build_observation_prompt`, `validate_observation_plan`,
  `parse_observation_plan`, `generate_observation_plan`,
  `evaluate_observation_plan` and `undo_observation_transaction`. The catalog
  and prompt are bounded (40 notes, 2000 chars per note, 32000 total, newest
  first then path), list only active non-archived/non-expired/non-superseded
  raw stated notes outside `observations/`, exclude derived/evidence-backed or
  malformed provenance and notes with an unclosed first `---` header
  (pseudo-header lines are never catalogued, prompted or quotable as
  evidence), and frame note text as untrusted data never instructions.
  Optional external `complete(prompt: str) -> str` is the only
  model seam; `parse_observation_plan` is strict for one bare or fenced JSON
  object (`ObservationPlan/1`, only `observe` ops, only derived
  `deduced`/`induced`/`observation` bases, unknown ops/keys such as
  `confidence`/`proof_count` rejected, malformed output raises rather than
  becoming an empty plan).
- Deterministic observation gate and journaled writer: at most 20 accepted
  ops, title/body limits, unique title slugs within the plan and against
  existing notes, no target overwrite, at most 20 evidence items, exact
  single-line quote substring verification in the resolved raw note body
  (case/whitespace sensitive, stronger than read locators), verified/recomputed
  `quote_sha256`, optional exact existing Markdown heading `selector` outside
  backtick/tilde code fences (unclosed fences hide later headings), unique
  source resolution by exact key then vault path/title slug, identical
  evidence deduplication (same resolved source, normalized quote and selector
  when present) before `deduced`/`induced`/`observation` minimums and
  recomputed `proof_count`, caller-supplied `generated_by`/`generated_at`.
  Repeated identical items never add proof; a `deduced` op keeps count 1,
  while an `observation`/`induced` op left short is dropped with a reason and
  stored evidence has no duplicates. Accepted notes are new
  `observations/<slug>.md` files with `type: topic`, empty tags/labels and
  validated frontmatter provenance rendered by `format_provenance`; raw notes
  are never edited, archived, superseded or deleted. Preview (`apply=False`)
  writes nothing including cache/dynamics/journal/lock. Apply revalidates under
  the vault lock, refreshes the index and commits exclusively through a review
  journal version 2 `observation-create` manifest. Checked undo via
  `undo_observation_transaction`, `Consolidation.undo` or MCP
  `memory_review_undo` removes created files only while every byte image is
  unchanged, refuses edited/missing committed images, accepts only direct
  `observations/<name>.md` journal paths and cannot target raw notes.
  `undo_observation_transaction` accepts only observation creation journals
  (validates the receipt kind before any restoration) and refuses ordinary
  review/curation/handoff transaction ids without changing files; the ordinary
  `Consolidation.undo` path and MCP `memory_review_undo` still undo both kinds,
  and a missing/tampered kind is refused as malformed. Handled
  failures roll back; uncertain failures leave a recoverable
  `recovery-required` journal. Reruns are refused without overwriting. P4b
  itself writes no supersession fields and performs no conflict resolution;
  that remains the separate P1a curation supersession feature.
- MCP tools `memory_observation_catalog` (read-only bounded catalog plus plan
  help) and `memory_observe(plan, apply=false)` (strict Pydantic input schema,
  dry run by default, `generated_by: "observations:mcp"`, never calls a model);
  apply is undoable with `memory_review_undo(confirm=true)`. README.md,
  README.ko.md, this changelog and the Hermes provider README document the
  opt-in API/MCP surface, limits, structural-only verification and journal
  behavior.
- Review tightening: `undo_observation_transaction` now refuses ordinary
  review/curation/handoff transactions before touching any file; unclosed
  frontmatter notes are excluded from raw evidence; duplicate evidence items
  are collapsed before proof/basis counts; and `selector` headings must be
  outside fenced code blocks (unclosed fences extend to the end of the body).
  New tests cover the owner fixtures, fence variants and receipt-kind
  tampering; ordinary review undo and observation undo keep working.
- Deterministic, read-only entity/peer cards derived from active vault notes
  (`birkin_mnemosyne.entity_cards`; the package's lazy `entity_cards` export
  is the callable module, forwarding to its public function). Label entities come from
  `person`, `project` and `entity` labels; active `type: person`/`project`
  notes are entity notes, merged by exact id, with incoming/outgoing
  `[[wikilink]]` neighbors as linked facts and frontmatter `aliases`/`alias`
  as extra matching names. An active entity note's own text is a `self` fact;
  label, self and linked evidence deduplicates per source note and records the
  relations in `via`. Plain links resolve by exact vault-relative key/path
  (including inactive/non-entity target existence), then exact active title or
  stem, then slug fallback only when no exact target exists; multiple
  candidates are conservatively ambiguous and attribute nothing, so
  `[[team/alice]]` cannot also reach `teamalice.md` through slug collapse while
  the exact target exists. Facts are ordered declared first, updated
  descending, key ascending and capped at 40 per card; archive, expired,
  top-level `system/` and `superseded_by` notes are skipped, including their
  own text. Tolerant provenance separates valid `stated`/absent declared facts
  from `deduced`/`induced`/`observation` and malformed inferred facts. Task
  matching is case-insensitive NFC/whitespace-normalized matching on ids,
  display names and aliases, never bodies. Latin endings keep strict
  word/phrase boundaries; Hangul endings may take 1-3 chained allowlisted
  Korean particles/honorifics ending at a boundary, and kana/Han endings may
  take allowlisted Japanese particles/honorific suffixes with connective
  particles allowed before predicates and honorific/terminal chains ending at
  a boundary. Single-character names/aliases are skipped; explicit selectors
  override task; with neither selection no cards are returned. `max_facts`
  must be 1-40 and `max_cards` 1-50 at Python, CLI, MCP and Hermes boundaries;
  invalid limits raise a clear error rather than rendering an empty card. Adds MCP
  `memory_entity_cards` (read-only, returns cards and rendered text), CLI
  `mnemosyne entity-cards` (aliases `entities`, `entity-card`, optional
  `--json`), Hermes `birkin_memory_entity_cards`, and opt-in Hermes legacy
  prefetch injection via `VaultProvider(entity_cards_prefetch=True)` or
  `MNEMOSYNE_ENTITY_CARDS=1` (off by default; complete handoff and INDEX
  bundles unchanged). This opt-in card injection is independent of
  `prefetch_skip_repeats`: only ranked lexical hits are filtered and recorded,
  so a task-matched card remains eligible even when every ranked hit was
  skipped as already sent, and cards are not stored in that history. No new
  storage, index format, model, network call or file writes. The docs record
  the maintainer's external cost measurement
  (about 80 ms at 1,000 notes and 0.8 s at 10,000 notes versus about 1 ms for
  a search); an mtime-keyed cache is a documented follow-up, not implemented.
- Opt-in deterministic wiki-link graph retrieval arm (`graph=True` /
  `graph: true` / `mnemosyne search --graph` / Hermes `birkin_memory_search`
  `graph=true`). Off by default: existing calls return identical results,
  scores, order and payloads. When on, the top `GRAPH_SEED_LIMIT=8` lexical
  candidates seed a bounded traversal over outgoing and incoming active links
  up to `GRAPH_DEPTH=2` hops (`GRAPH_HOP_DECAY=0.5`), with fan-out/frontier/
  candidate caps of 32/64/64 and deterministic tie-breaks. Manual and legacy
  links weigh 1.0; marked auto-generated links weigh 0.25. The graph ranking
  is fused by reciprocal rank fusion with `GRAPH_WEIGHT=0.5` beside lexical
  1.0 and the optional semantic vote; graph-only hits get a positive RRF
  score while full-cover lexical matches keep their pin and order. The graph
  honors `zone`, `include_archive`, expiry, `labels` and the supersession
  exclusion (default excludes superseded notes; `include_superseded=True`
  lets them seed or be reached as graph neighbours and carries their status
  fields), never writes notes or links, and invents no result without a
  lexical seed. With graph requested, hits add `retrieval`
  (`lexical_rank`, `graph_rank`, `graph_score`, `graph_hops`, `graph_from`);
  otherwise the payload is unchanged. Pure stdlib implementation lives in
  `birkin_mnemosyne.graph_retrieval`.
- Dense zone links generated by curation from now on are tagged with the
  Markdown comment `<!-- birkin:auto-link -->` (the accepted dense link op
  carries additive `auto: true`); explicit curation `link` ops and manual
  links remain untagged and model plans cannot set the tag. Existing/legacy
  dense links are indistinguishable from manual links and keep the normal
  weight; no file is rewritten to classify old links. `_append_related`
  idempotency is unchanged and the index records `auto_links` alongside
  `links` (`INDEX_VERSION` 7, after upstream 6 supersession). The marker stays in the file and full note
  reads as link provenance, but is excluded from `scoring_text`, indexed
  terms, document length, summaries, search snippets and semantic vectors;
  `auto_links` is still read from the marker-preserving provenance text.
  Other HTML comments and wikilinks remain searchable, and searching
  `birkin` or `auto link` no longer matches tagged notes. A separate opt-in
  `benchmarks/retrieval/bench_graph.py --graph` wrapper runs `bm25` beside
  `bm25-graph` over the frozen benchmark without changing its default
  engines or numbers; the default corpus has no wikilinks, so graph on/off
  shows no recall delta there.
- Independent maintainer measurement on the same 972 ML6 questions (not our
  benchmark run and not a universal guarantee): at 1,000 notes graph on
  matched graph off with no links (`0.712` R@5); three topical links per note
  moved R@5 from `0.710` to `0.721` and MRR from `0.636` to `0.650`; three
  random links per note went from `0.713` R@5 with graph off to `0.710` with
  graph on. Graph-on query latency was about `1.1` ms -> `10.4` ms at 1,000
  notes and `39` ms -> `108` ms at 10,000. The gain is small and depends on
  topical links; caching adjacency between queries is a possible follow-up,
  not implemented here.
- First-class supersession state (phase P1a), deterministic and zero-model.
  Curation `supersede` now writes additive frontmatter on the stale note:
  `superseded_by` is the replacement's vault-relative POSIX path and
  `superseded_at` a UTC ISO-8601 timestamp; the replacement optionally records
  an additive inline `supersedes` list. The readable
  `> Superseded by [[Title]]` marker and reciprocal `## Related` link stay.
  Header edits preserve comments, unknown fields, BOM, line endings and body;
  notes without frontmatter get a minimal header; malformed headers are
  refused without changing either note. Legacy text-only markers are not
  treated as state.
  The curation gate rejects self-supersedes, duplicate/conflicting supersedes
  of a note that already has `superseded_by`, archived sources/targets and
  cycles; chains `A -> B -> C` are allowed. Every applied supersede is one
  `.mnemosyne-reviews` transaction with both original/new byte images and
  hashes, surfaced as `transaction_id` in the `effected` record. Undo through
  `Consolidation.undo`, `memory_review_undo(..., confirm=true)` or
  `mnemosyne undo --transaction` restores both notes byte-exact and refuses if
  either post-image was edited; multiple supersede ops are separate
  transactions.
  Ordinary recall excludes notes with valid `superseded_by` state by default
  while keeping remaining hits' scores and order unchanged; superseded hits
  are included on request with `status: "superseded"`, `superseded_by` and
  `superseded_at`. `Mnemosyne.search` and `VaultMemory.search` gain
  `include_superseded=False`; MCP `memory_search` and Hermes
  `birkin_memory_search` gain optional `include_superseded` (default false);
  CLI `mnemosyne search` gains `--include-superseded`; legacy ranked prefetch
  uses the default exclusion. Get-note/show surfaces always report `status`
  (active/superseded), `superseded_by` and `superseded_at`; lists keep showing
  non-archived superseded notes with declared-only state fields; `render()`
  omits superseded notes from the prompt digest. INDEX and handoff prefetch
  bundles remain complete and untouched (route current notes in INDEX).
  Index cache schema is version 7 (6 for supersession, 7 adds auto_links
  after 6 supersession) so older caches rebuild; SQLite recall reads
  supersession from stored note bytes (including `migrate`) and supports
  `include_superseded`. Read-only `mnemosyne doctor` adds
  `notes.superseded` and a `supersession` section with `superseded`,
  `legacy_markers`, `ok` and `issues` (`broken_target`, `target_archived`,
  `cycle`, `duplicate_key`, `malformed_reference`). Full `as_of`/
  `valid_from`/`valid_until` queries remain P1b.
- Hermes ranked prefetch can skip snippets already returned from the same
  note revision with `MNEMOSYNE_PREFETCH_SKIP_REPEATS=1`. A query that finds
  a different passage in that note still returns it.
- Optional deterministic token budgets for ranked recall. MCP `memory_search`,
  Hermes `birkin_memory_search` and CLI `mnemosyne search --max-tokens` accept
  an integer budget from 1 to 200000 and report `budget` metadata only when one
  is set. The estimate is `ceil(UTF-8 bytes / 4)` over each complete returned
  hit's canonical JSON (metadata included, not only the snippet), not a model
  tokenizer. Rank order is preserved and hits stay whole: an oversized hit is
  skipped so later smaller hits may fit; if none fits, the top-ranked hit is
  returned whole and marked `over_budget`. Omitted budgets keep existing
  payloads, results and ordering unchanged.
- `birkin_mnemosyne.token_budget` provides the pure packer
  (`pack_items`/`Packed.metadata()`). Hermes legacy ranked lexical prefetch
  can opt in separately with `VaultProvider(prefetch_max_tokens=N)` or
  `MNEMOSYNE_PREFETCH_MAX_TOKENS`; omitted hits (or an over-budget top hit)
  append a visible recall-budget trailer to the valid JSON hits. Invalid
  constructor or environment values raise `ValueError`.
- Evidence/provenance metadata contract for notes (zero model, read-only in this
  phase). New stdlib module `birkin_mnemosyne.evidence` with `BASIS_VALUES`
  (`stated`, `deduced`, `induced`, `observation`), deterministic minimum
  evidence counts, `EvidenceError`, strict `validate_provenance`, tolerant
  `read_provenance`, `format_provenance` and lazy package exports.
  `proof_count` must match the evidence and is never trusted over it;
  `quote_sha256` must be 64 lowercase hex characters and match the normalised
  quote when both are present; induced notes need at least two evidence items
  from at least two distinct `source` values; observation needs at least two
  items; derived bases require `generated_by` and an ISO-8601 `generated_at`.
  This read-contract phase defers source resolution and generation, with no
  model or new dependency involved; the opt-in observation generator below
  adds deterministic derived generation and canonical source resolution.
- Read exposure of provenance. MCP `memory_search` hits, `memory_get_note`,
  CLI `mnemosyne search` and `show`, and Hermes `birkin_memory_search`,
  `birkin_memory_get_note` and legacy prefetch hits return `basis`, `evidence`,
  `proof_count`, `generated_by`, `generated_at` and `provenance_valid`.
  `memory_list` entries and `mnemosyne list` return the lightweight `basis`,
  `proof_count` and `provenance_valid`. A note that declares no provenance adds
  no fields to search hits, prefetch hits or list entries; reading that one note
  spells out the defaults (`stated`, empty evidence, `provenance_valid: true`).
  Malformed metadata returns `provenance_valid: false` and never breaks search,
  list or get.
  `write_note` and `memory_remember` are unchanged; handwritten provenance
  blocks are preserved verbatim on append/replace. Ranking and access tracking
  are unchanged.
- CLI `mnemosyne store migrate VAULT DATABASE [--default-source
  RUN:PERSON:SCOPE]` copies a Markdown vault into a SQLite store through
  `birkin_mnemosyne.store.migrate`, prints the `MigrationReport` fields as
  JSON plus the resolved `database` path, and leaves the vault unchanged.
  Notes without a source are listed in `refused` (exit 1) unless a default
  source is given. A missing vault, invalid default source, non-empty
  destination (`StoreNotEmpty`) or store error exits 2 with a stderr message.
  A destination inside the vault, or a SQLite database of another program, is
  refused before anything is written.
- CLI `mnemosyne store stats DATABASE`, `mnemosyne store outbox DATABASE
  [--after N] [--limit N]` and `mnemosyne store search DATABASE QUERY
  [--limit N]` expose store counts, committed outbox facts and ranked lexical
  hits as JSON. These commands are read-only: they take no writer lock,
  never create a missing database or schema, and work while a `SqliteStore`
  writer is open. `search` returns the same `results` hit fields as MCP
  `memory_search` and defaults to 8 hits (1-50); `outbox` defaults to
  after=0, limit=100.
- `birkin_mnemosyne.store.ReadOnlySqliteStore`: a read-only observer over an
  initialized SQLite store, with `stats()`, `outbox()`, `recall()` and
  `read_doc()`. It opens with `mode=ro` (using `immutable=1` for a cleanly
  closed store with no WAL sidecars), and raises `StoreError` for a missing,
  uninitialized, corrupt or wrong-version database.

This vertical slice exposes only the CLI/store surface. MCP, the Hermes
provider, the vault CLI commands, INDEX, handoffs and semantic retrieval
remain vault-only and are not wired to SQLite yet; SQLite writes beyond
migration remain library-only through `SqliteStore`.

### Fixed

- Curation supersede references are bound to each note's vault-relative path
  frozen at plan start. An earlier link or rezone that reassigns a bare
  duplicate-stem key to another note no longer retargets a later supersede
  (the gate and apply use the same plan-start identities); a move of the
  referenced note itself is followed. `apply_plan` called directly uses the
  initial index as its frozen binding.
- Paths written into `superseded_by` or `supersedes` (both source and
  replacement) are rejected before any write when they contain control
  characters or line breaks, so an injected CR/LF can never break the header.
  The gate drops the op with a clear reason and apply reports the error with
  both notes byte-identical.
- One damaged note header no longer stops every search of the vault. A number
  with more digits than Python reads, or lists nested more than 32 deep, stay
  text; a header indented past the recursion limit gives no metadata.
- Plain default search no longer loses an active note behind archived ones:
  the cut-first lexical path widens its candidate pool when fewer visible
  notes than requested survive the cut, while ordinary queries keep main's
  fast path and results.

### Unchanged

- Complete startup bundles, resident/topic INDEX views, INDEX registration
  results and handoff prefetch are never trimmed or altered by a recall
  budget. Hermes `prefetch` keeps its complete `StartupReader` bundle when a
  managed INDEX is enabled and its complete handoff bundle when handoff context
  exists, regardless of `prefetch_max_tokens`; host spill or a budgeted
  `birkin_memory_search` remain the bounded alternatives.

## 0.9.1 - 2026-12-24

### Added

- Hermes `birkin_memory_search` accepts optional `synonyms`, `keywords`,
  `related` and `note_line` query-expansion fields. Its hits, and the hits in
  a prefetch without an INDEX, carry `slug`, `path`, `type`, `polarity`,
  `created` and `updated`. `birkin_memory_get_note` returns the current
  `version` and note metadata.
- Hermes `birkin_memory_remember` supports `mode="append"` and
  `mode="replace"` with `expected_version`, plus optional `labels` and `zone`.
  An update keeps the note's type, confidence, tags and expiry, and its title
  when the note is named by its slug or key. Create remains the default and
  still refuses a title whose file name or key is taken.
- Hermes `birkin_memory_index_register` adds one explicit, additive and
  idempotent trigger -> document route to the resident INDEX. The first
  registration enables the INDEX when it is off. New notes are not routed
  automatically.
- CLI `mnemosyne search` accepts repeatable `--synonym`, `--keyword` and
  `--related` flags plus `--note-line`.
- CLI `mnemosyne doctor` prints a JSON health report with note counts, INDEX
  health, capacity, stale notes and warnings, and writes nothing into the
  vault. It exits 1 when the enabled INDEX has orphans, dangling routes or
  integrity errors, or a capacity budget is exceeded.
- `py.typed`, PEP 639 license metadata, a ruff CI gate and `CONTRIBUTING.md`.
- `birkin_mnemosyne.store`: a `MemoryStore` interface over the five memory
  operations (`remember`, `recall`, `correct`, `forget`, `stats`) with two
  stores behind it. `FileStore(vault)` is the existing vault and writes
  through the existing calls; `SqliteStore(path)` keeps the same notes in one
  SQLite file (standard library only): memories, their index terms, their use
  counts, their sources, and an `outbox` table in which every save,
  correction and removal stages its fact in the same transaction as the
  change. Every memory row carries `source_run`, `source_person`, `scope` and
  `created_ms`; a memory without a source is refused with `E_SOURCE_MISSING`
  and nothing is stored. A second writer, in this process or another, is
  refused with `E_STORE_LOCKED`.
- `migrate(files_dir, sqlite_path)` moves a vault into a SQLite store in one
  transaction and reports counts; notes without a source are listed as
  refused unless a `default_source` is given.

### Changed

- The Hermes provider keeps one `StartupReader` per initialized provider, so
  a repeated prefetch with unchanged sources reuses the composed context.
  Source bytes are still reread and verified every time. Its README documents
  when the host spills oversized recall.
- The README's LongMemEval limits now point to the public, reproducible
  session-retrieval leaderboard instead of saying the earlier numbers are
  omitted.
- `VaultMemory.write_note` composes the note through a shared helper that
  both stores use, so a SQLite memory holds the bytes a vault file would.
  Its signature and output are unchanged.

### Fixed

- MCP `memory_remember` with `mode="append"` or `mode="replace"` no longer
  replaces a note's stored title with the slug or key that names the note. A
  full title is still written, which repairs a title lost this way if the file
  name matches it and no other file has that name.
- MCP `memory_remember` with `mode="replace"` could replace the body of another
  note when two notes shared a title, or a title was another note's file name,
  and both had the same version. MCP and Hermes now refuse such a name before
  writing and list the keys to use. A title spelled exactly like a key is still
  accepted. If no file name matches the title, the message only says that there
  is no such note.
- Hermes `birkin_memory_remember` in create mode refused an existing title only
  when its version was non-zero. An existing versionless note could be
  overwritten. Create now checks the index and the resolved on-disk path before
  writing, under the vault lock, and preserves the original bytes.
- An update of a note without frontmatter whose first line only starts with
  `---`, such as `-----`, removed the text down to the next `---`. Only a first
  line of exactly `---` opens a header now.
- An update keeps the header fields it does not write itself, a type of your own
  and a single `tags: work` or `sources: <url>`. They were dropped or reset before.
  `VaultMemory.write_note` still resets your own type to `topic` unless you pass it.
- One note with a YAML list at the indentation of its key, or with a header that
  mixes a list and keys, stopped every operation on the vault. The first is read
  now, but an append or replace is refused until you indent the list; the second
  is indexed by its text, an append or replace is refused, and the review
  questions skip it. A link added by `memory_curate` is still written below the text.
- An update keeps tags in a list that goes on over indented lines or ends with a
  comment, and every comment line of the header. A review merge keeps a single
  `sources: <url>`.
- `VaultMemory.add_link` and MCP `memory_get_note` read the header of a file
  that starts with a byte order mark.
- `VaultMemory.add_link` found the note again by its title before writing. When
  two notes shared a title, or a title named another note's file, it replaced
  the other note's body; when a file name and its title differed, it could
  create a second note. It now writes only the note it read.

### Measurement

- On the retrieval benchmark's fixed question set (160 notes, 1,440
  queries), a directly filled SQLite store and one migrated from the vault
  return the same notes in the same order, with the same scores, as the
  vault (`tests/test_store.py`). The store survives 200 kills of a writing
  process with every committed change and its staged fact intact.

## 0.9.0 - 2026-10-31

### Added

- Hermes `birkin_memory_forget` and `birkin_memory_restore` share the MCP
  archive/restore core and default to preview unless `confirm=true`.
  Forget returns a vault-relative archive path for unambiguous read-back and
  restoration even if another writer creates a newer same-name note.
  Existing protected-note and archive-cap safeguards remain enforced.
- `Mnemosyne.rezone(..., dry_run=True)` checks the same destination and zone
  limits as a move without changing the file or its index entry; Hermes
  restore previews use this path.

### Fixed

- Preserve MCP `memory_forget`'s normal `allowed=false` / `unknown slug`
  result for missing notes; Hermes cleanup keeps its own not-found error.
- Validate restore previews for destination collisions and the zone cap,
  and limit provider error conversion to lifecycle errors.
- Document unique canary titles, archive-file retention and title reservation,
  durable profile isolation, decay and wikilink protection; use absolute
  links in both README translations.

## 0.8.0 - 2026-10-28

### Added

- Cross-language recall reranking: `KibitzerAdapter.select_crosslingual()` and
  `birkin_mnemosyne.crosslingual` (`opengateway_decider`, `translate_views`,
  `RerankError`), from #90. It takes the top-32 BM25 and TF-IDF cosine notes
  for the original and translated queries, scores them pointwise in packets of
  eight with a hosted judge, averages the scores to five, then orders the five
  by symmetric pairwise preference.
- `KibitzerAdapter.recall()` and the MCP tool `memory_kibitzer_candidates`
  rerank automatically when a judge is configured, through
  `MNEMOSYNE_RERANK_API_KEY` or `KibitzerAdapter(vault, decide=...)`.
  `MNEMOSYNE_RERANK_TRANSLATOR` adds English and Korean query views,
  `MNEMOSYNE_RERANK_TIMEOUT` sets seconds per request. The generic
  `OPENGATEWAY_API_KEY` does not enable it.
- `RecallResult` reports the `selector` used and the `fallback` reason; the
  MCP response gains a `fallback` field.

### Changed

- Judge requests run at most five at a time (they ran one at a time in #90),
  with results kept in input order. After the first failure, queued requests
  are cancelled.

### Safety

- Without a configured key nothing leaves the machine; `recall()` returns the
  BM25 ranking and logs one warning per adapter. A failed, timed-out or
  malformed judge or translation response returns the BM25 ranking with one
  warning, never a partial rerank. `MNEMOSYNE_RERANK=off` (or
  `recall(rerank=False)`) is an explicit off switch that sends nothing.
  `select()`, `search()` and the stdlib core still never call a model.

### Measurement

- Confirmed on an unseen holdout (research harness, October 25, 2026):
  initial-candidate Hit@5 rose from 298 to 1,028 of 1,432 six-language
  questions; equal-language macro 20.8% -> 71.8%, 3.45x, grouped 95% ratio
  interval 3.14-3.81. Every language and native subset passed the
  preregistered no-decline rule. Before scoring, two source questions whose
  translations failed the quality check were removed with all their copies,
  leaving 1,432 of 1,440 with unequal language counts.
- The earlier 2,400-question result (485 -> 1,602, 3.30x) reused questions
  during method selection and is selection evidence only.
- Judge cost averaged an estimated $0.0081 per query (not an invoice).
- Replaying all 58,498 saved holdout judge answers through this package's card,
  packet, merge and pairwise code gave the same five notes in the same order
  for 1,432 of 1,432 questions, every request byte-identical. Retrieval is not
  covered: the package uses its own tokenizer, the study the research
  retrievers.

## 0.7.2 - 2026-10-15

### Fixed

- Index every visible same-stem Markdown file instead of dropping all but one.
  The newest file retains the bare stem, with the existing sorted-path tie-break;
  other files use relative path keys. Writes, winner deletion and file renames
  refresh those keys without changing source files.
- Keep curation targets bound to their physical files across re-keying, return
  usable identifiers after MCP mutations, and attribute reads/writes to the
  actual note rather than another same-stem file.

### Measurement and release decision

- On 20,000 public round-two documents, heldout known-gold recall@2 improves
  from 270/1,011 to 537/1,011 (+26.41 percentage points; 274 gains, seven losses).
  The already-indexed development slice declines from 231/405 to 224/405.
- Independent source anchors show 28 gains and no losses (p=7.45e-9).
  The preregistered family interval was not computable because of singleton
  strata. The owner explicitly decided to ship on the paired evidence and
  waived that criterion; it is not claimed to have passed.
- Only the slug-indexing fix ships. The experimental ranking correction and
  taxonomy code remain excluded.

### Documentation

- Update English/Korean READMEs, release notes and both landing pages with the
  measured public aggregates, loss slice and statistical limitation.
- Align core 0.7.2 and the bundled plugin 0.2.3 install metadata.

## 0.7.1 - 2026-10-14

### Added

- Recursive vault discovery by default, including nested imports and folders
  with spaces or Unicode names. Hidden files/directories, dependency caches,
  symlinks and Windows reparse points are excluded. Duplicate filename stems
  select the newest file, with a warning; equal timestamps select the
  lexicographically smallest POSIX relative path.
- Complete relative zone paths across labels, INDEX routing, startup reads,
  curation and MCP. Archive moves preserve the original relative subpath;
  journal undo restores exact paths and bytes. MCP restore keeps its inbox
  default and accepts an explicit nested destination.
- Repeatable `--label namespace:value` filters for CLI `search` and `list`,
  matching MCP AND semantics before ranking, pagination and label counts.
- Read-only `mnemosyne search`, `list` and `show` print the same JSON fields as
  the MCP `memory_search`, `memory_list` and `memory_get_note` tools without
  recording a use or changing usage ranking.
- `mnemosyne undo --transaction ID` undoes an `init --apply`, fold or review
  transaction through the existing checked journal (`handoff undo` remains).
- `mnemosyne --version`, matching `mnemosyne-mcp --version`.
- `init` JSON output names the resolved absolute `vault`.

### Fixed

- Nested writes, moves and journal archive/undo refuse symlink or Windows
  reparse-point destinations and parent folders, preserving the source
  rather than following a link into another directory.
- Archived descendants, including case-variant archive components, stay out
  of active search, rendering, catalogs and curation limits. Nested rezone
  targets cannot bypass archive protection or caps.
- Path-bound consolidation answers validate the offered document rather
  than an unrelated duplicate-stem winner.
- Corrupt INDEX state still reports inventory and errors, but no longer
  classifies documents as orphaned when their routes cannot be read.
- Supported source extensions are recognized case-insensitively across recall,
  onboarding, imports, INDEX checking and splitting without renaming originals.
- Hidden Markdown files inside visible zones no longer enter ordinary recall.
- Curation inserts links into the actual Related section, respecting later
  sections, fenced examples and setext headings.
- INDEX token warnings no longer offer memory-retirement choices unless
  active-note or protected-note capacity is actually exceeded.
- Atomic writes use a short temporary sibling name instead of repeating the
  destination basename, so valid long paths do not fail during staging.
  Persistent handoff names and identifiers are unchanged.
- MCP startup reports invalid vault paths on stderr without a traceback or
  protocol output. Explicit budget flags override malformed values in the
  corresponding environment variables; unrelated invalid settings still fail.
- `memory_startup_read` and `memory_startup_verify` no longer require `paths`,
  so the documented resume call with only project/task keys (or only `task`)
  works. Reads with nothing to read still fail with the existing message.
- Every `mnemosyne` command resolves its vault as `--vault`, then
  `$MNEMOSYNE_VAULT`, then the `mnemosyne-mcp` default
  `~/.birkin-mnemosyne/vault` (`init` keeps the current directory as its
  fallback). `check`, `split` and `handoff` no longer fail without `--vault`.
- `~` is expanded in `--vault`, `$MNEMOSYNE_VAULT` and `init --import`, so a
  quoted `~/mnemosyne` no longer creates a literal `~` directory.

### Documentation

- English and Korean installation and quick-start examples use the published
  0.7.1 package rather than requiring a checkout for the terminal commands.
- English and Korean landing pages describe nested folders and read-only
  terminal inspection, with the existing measurement limits retained.
- Hermes plugin 0.2.2 pins core 0.7.1 through its matching manifests and
  documented plugin-manager installation. OpenClaw's install example also
  pins core 0.7.1.

## 0.7.0 - 2026-10-11

### Fixed

- Label annotation preserves receipt-bound split sources and topic documents,
  including explicitly requested paths and sources restored by undo. Apply
  revalidates coverage authority under the vault lock before changing notes.
- Pure journal moves and undo preserve late-arriving files and retain checked
  private snapshots instead of replacing or unlinking an unverified image.
- Scoped startup requires the INDEX even when a fresh reader has never seen
  its marker; losing the INDEX cannot silently downgrade a handoff startup.
- Installed-wheel CLI checks no longer prepend the checkout to subprocess
  imports (#66). Every INDEX CLI test subprocess verifies that its package
  origin matches the parent's interpreter before running the real command,
  so checkout or working-directory shadow packages fail provenance checks.
- Review merges and checked undo now work on filesystems without hard links
  (#65). Exclusive copies verify their complete bytes and destination identity
  after file synchronization, retaining original captured inodes and refusing
  to overwrite arrivals. A copy in progress can be visible to readers; an
  incomplete or changed publication remains `recovery-required`, with its
  original capture preserved, rather than risking destructive rollback.

### Added

- Immutable project/task handoff captures through Python, CLI and MCP, with
  stable checkpoint IDs, complete verified startup delivery and size warnings.
- Deterministic provider-free `namespace:value` note labels: readable,
  normalized labels inferred offline from metadata, typed wikilinks, real ISO
  dates, bounded script evidence and INDEX/path context — no model, clock or
  API credentials. Values keep their case while namespaces lower; manual
  labels and explicit `[]` stay user-owned, `None` keeps or infers only when
  absent, and explicit replacement/clearing are checked operations. Unknown
  Latin text is never assumed English.
- `mnemosyne label` previews or — with `--apply` — journals deterministic
  label annotation through the existing review journal: repeated `--path`
  restricts selection, repeated `--label` supplies an explicit replacement
  and `--clear-labels` clears. The JSON report exposes notes/changed counts
  and `label_counts`; the returned `undo_transaction` restores exact bytes
  through the shared `handoff undo --transaction`, refusing edited
  post-images. Generated catalogues, split receipts and managed handoffs are
  excluded; no-op applies write nothing.
- `init --import` accepts one external Markdown/text/JSON file or directory:
  Markdown keeps its original bytes, text/JSON become lossless fenced
  candidates, invalid JSON is retained with a warning, and invalid UTF-8,
  linked or ambiguous sources are refused before any plan. `--group-by-label
  <namespace>` optionally groups topic catalogues by a deterministic label
  value; reports carry a per-note `label_counts` histogram, manual labels are
  never overwritten and source files are never modified. Imported copies,
  catalogues and INDEX routes remain after undo (additive; only journaled
  byte edits revert).
- Label-aware recall and browsing: `Mnemosyne.search`, `Memory.search`, MCP
  `memory_search`/`memory_list` and Hermes
  `birkin_memory_search` accept `labels` with AND eligibility before any
  candidate cut or pagination; omitted/`[]` filters leave scores and ordering
  unchanged, returned hits expose stored labels, `memory_list` reports
  `label_counts` for the full eligible set, and malformed filters raise
  before lookup instead of broadening the search. Labels never become query
  words or ranking boosts; ordinary search keeps indexing root plus one zone
  level. MCP `memory_remember` accepts explicit labels on writes.
- Deterministic dated handoff folds through the existing curation gate, with
  archived originals, preview-bound apply, exact journal undo and checked replay.
- Opt-in Hermes session-end/pre-compression capture with stable project/task
  binding and complete scoped prefetch, including empty and unmatched queries.
- `init --enable-handoff` previews and explicitly enables session memory while
  retaining existing INDEX routes and handoff budgets.
- Task-bound startup reads return every lexically matched document in full
  and include complete topic views from one routing snapshot. Managed startup
  verification reports INDEX drift without removing routes.
- Resident INDEX rendering chooses a flat map or a complete two-level topic
  map, retaining every route and same-document alias. Budget warnings do not
  evict entries; topic expansion returns the complete registered view.
- First-run `mnemosyne init` through the existing INDEX CLI dispatcher.
  The default offline plan scans visible Markdown and optional external
  imports without writing files, reports existing review candidates, and
  shows deterministic topic catalogues and complete additive INDEX routes.
- Explicit `--apply` supports empty-vault INDEX enablement, conservative
  frontmatter completion through byte-exact journal/undo, safe reruns,
  retained existing aliases, resident startup verification and drift warnings.
  Original information is never automatically merged, archived or deleted;
  split-receipt bytes and ambiguous headers remain unchanged.

### Documentation

- English and Korean handoff usage, client-managed checkpoint conventions,
  init enablement, Hermes callbacks, archive recovery and a complete-context
  startup-cost estimate.
- English and Korean labeling usage: CLI preview/apply/replace/undo,
  label normalization and deterministic suggestions, external init imports
  with grouping, search/MCP AND filters and Hermes parameter examples,
  plus the measured label context cost (4,207 -> 4,303 UTF-8 bytes,
  1,052 -> 1,076 estimated tokens, `ceil(bytes/4)`) and the frozen
  candidate regression at `8b7ab156` (12 runs x 1,440 queries: every rank,
  metric and fixture hash unchanged on the labeled write path).
- English and Korean retrieval, expansion, INDEX, task-read and footprint
  results now share fresh 2026-10-11 measurements with explicit source
  revisions and separate-corpus caveats.
- Heading-bounded BM25 chunks were evaluated at 1000, 2000 and 4000 body
  characters but are not included: the dev-selected candidate failed the
  declared held-out quality and language-slice gates. Whole-note indexing
  remains unchanged.
