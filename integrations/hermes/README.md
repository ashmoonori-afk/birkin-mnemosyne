# birkin-mnemosyne for Hermes Agent

A standalone local memory provider using Hermes' documented `MemoryProvider`
interface. It stores explicit durable notes in a Markdown vault and recalls
matching snippets before a turn. No model, API key, MCP subprocess, network
service, telemetry, or automatic transcript capture is required.

## Install and select

The plugin and core library declare Python 3.10 or later. Hermes itself
requires Python 3.11 or later, so use a Python version supported by your
Hermes installation when loading the plugin.

Plugin 0.9.1 pins the published `birkin-mnemosyne==0.9.1` core, including
nested-folder recall, task-bound reads, complete topic expansion, scoped
handoffs, note labels and reversible note cleanup. Use the `v0.9.1` checkout for
the installation below.
The core `v0.7.0` tag retains the earlier plugin 0.1.0 manifest.

This directory is the plugin source, not an addition to Hermes' built-in provider
tree. Use the Hermes plugin installer so it prepares the declared
`birkin-mnemosyne==0.9.1` dependency through Hermes' package manager:

```text
hermes plugins validate ./integrations/hermes --install-deps
hermes plugins install "file://$PWD#integrations/hermes"
hermes memory setup birkin-mnemosyne
```

Run these commands from a checkout of this repository with your intended Hermes
profile selected. The installer asks whether to enable the plugin. Without a terminal
it cannot ask: run `hermes plugins enable birkin-mnemosyne` before the setup line. Do not install Python packages directly into a Hermes-managed
environment. After changing the selected provider, start a new session.

The provider uses the home Hermes supplies at initialization, not a global
`~/.hermes` path. Its vault is `<hermes_home>/birkin-mnemosyne/vault`; each profile has a
separate vault. A default profile is not consulted when another profile is active.

## Use

The provider exposes eight memory-provider tools. `birkin_memory_index_register`,
the append/replace update, the query-expansion fields and the metadata returned
by search and `get_note` were added in 0.9.1; `birkin_memory_entity_cards` is
unreleased. The two cleanup tools,
`birkin_memory_forget` and `birkin_memory_restore`, were added in 0.9.0. The
write tools (`birkin_memory_remember`, `birkin_memory_forget`,
`birkin_memory_restore` and `birkin_memory_index_register`) run only in a
primary agent context.

- `birkin_memory_remember`: create a durable note with `title` and `body`, or
  update an existing note with `mode="append"` / `"replace"`. The default
  `create` never overwrites an existing title, including a file whose version is
  missing or zero. `replace` requires the `expected_version` returned by
  `birkin_memory_get_note`; a stale version is refused. An edit made by
  hand does not change the version and is not noticed. An update keeps the
  note's type, confidence, tags and expiry. It also keeps the title when you
  name the note by its slug or key; a full title is written as the note's
  title. Optional `labels`
  (`null` keeps or infers, `[]` clears) and `zone` (new notes only) match the
  core writer.
- `birkin_memory_search`: retrieve ranked snippets with `query`, an optional
  `limit` from 1 to 20, and an optional `labels` array. `labels` is an AND
  filter: every `namespace:value` entry must be carried by the note; `null`
  or `[]` leaves recall unfiltered. Optional `synonyms`, `keywords`, `related`
  and `note_line` widen the query at search time exactly like the MCP
  `memory_search` fields; nothing is stored and a search without them ranks as
  before. Hits also carry `slug`, `path`, `type`, `polarity`, `created` and
  `updated`, plus the provenance fields `basis`, `evidence`, `proof_count`,
  `generated_by`, `generated_at` and `provenance_valid`. Legacy prefetch hits
  (when no handoff/INDEX bundle applies) carry the same fields. Both add them
  only for a note that declares provenance.
  Optional `max_tokens` (strict integer 1-200000 or `null`) budgets
  only the returned hits and adds `budget` metadata only when set; see
  [Optional recall budget](#optional-recall-budget).
  Optional `temporal` (strict boolean, default `false`), `time_anchor` (ISO
  date/datetime string or `null`) and inclusive `created_after`,
  `created_before`, `updated_after`, `updated_before` (`YYYY-MM-DD` or `null`)
  add the deterministic temporal arm and structured date filters described
  under [Temporal retrieval and date filters](#temporal-retrieval-and-date-filters-optional).
  Optional `graph=true` (strict boolean, default `false`) adds deterministic
  wiki-link expansion from the top lexical seeds; hits then add a `retrieval`
  explanation. See [Optional wiki-link graph expansion](#optional-wiki-link-graph-expansion).
  Optional `include_superseded` (boolean, default `false`) includes notes
  carrying `superseded_by` state; by default ordinary recall excludes them.
  Included stale hits carry `status: "superseded"`, `superseded_by` and
  `superseded_at`; active hits keep their existing payload. Legacy ranked
  prefetch uses the default exclusion.
- `birkin_memory_get_note`: read the full body of a selected `title` and its
  current `version`, zone, type, polarity, labels, dates, tags, links, sources
  and expiry, plus `status` (`"active"` or `"superseded"`), `superseded_by`,
  `superseded_at`, `basis`, `evidence`, `proof_count`, `generated_by`,
  `generated_at` and `provenance_valid`.
- `birkin_memory_entity_cards`: read-only derived entity/peer cards from active
  vault notes. Optional `task` selects only entities named on case-insensitive
  whole-word/phrase boundaries, including allowlisted attached Korean/Japanese
  particles and honorifics; optional `entities` (ids, display names or
  aliases) overrides `task`. `max_cards` is 1-50 (default 8) and `max_facts`
  is **1-40** (default 40); zero or out-of-range limits return an error.
  Returns `{"success": true, "cards": [...],
  "rendered": "..."}`; excerpts are stored data, not instructions. With neither
  `task` nor `entities`, it returns no cards. See
  [Derived entity cards and opt-in prefetch](#derived-entity-cards-and-opt-in-prefetch).
- `birkin_memory_index`: read the resident INDEX or expand a complete `topic`
  copied from its topic map.
- `birkin_memory_index_register`: add one exact `trigger` -> `document` route
  to the resident INDEX. Registration is additive and idempotent, accepts a
  vault-relative path or note slug, and never removes a route. New notes are
  not routed automatically: register one when it should appear in the
  always-loaded map and task prefetch. The first registration **enables the
  INDEX** in a vault where it is off, like the MCP `memory_index_register`, and
  no tool turns it off. From then on prefetch returns only documents whose
  trigger matches the task; unrouted notes stay reachable with
  `birkin_memory_search`.
- `birkin_memory_forget`: archive one exact `note`, with an optional `reason`.
  Preview by default; only `confirm=true` moves the file. If the note has an
  INDEX route, a prefetch that matches its trigger fails until you restore the
  note to its original zone; no tool removes a route.
- `birkin_memory_restore`: restore an archived `note` to `zone` (default `inbox`).
  Preview by default; only `confirm=true` moves it back. A nested zone is the
  complete new parent, not a prefix for the original directory.

## Derived entity cards and opt-in prefetch

`birkin_memory_entity_cards` is a deterministic, read-only view over the
profile's vault. It adds no storage, model, network call or file write. The
library entry points are `entity_cards`, `render_entity_cards`, `render_cards`,
`matching_entities` and `discover_entities` in `birkin_mnemosyne`; MCP exposes
the same selection as `memory_entity_cards`, and the CLI as
`mnemosyne entity-cards`.

- Labels in the `person`, `project` and `entity` namespaces define
  `namespace:value` entities with their value spelling preserved. Active
  `type: person` and `type: project` notes are entity notes too; an entity note
  and label entity with the same id merge without double counting. Entity-note
  frontmatter `aliases`/`alias` adds task-matching names.
- Direct facts carry the entity label, and an active entity note contributes
  its own text as a `self` fact. Linked facts are active notes one
  `[[wikilink]]` hop from an entity note in either direction. Label, self and
  link evidence on the same note deduplicate into one fact whose `via` lists
  the applicable relations. Archive, expired, top-level `system/` and
  `superseded_by` notes are skipped, including their own text; malformed
  metadata never fails the read.
- Plain links resolve by exact vault-relative key/path first, then exact
  active-note title/stem, then slug fallback only when no exact target exists.
  An existing non-entity or inactive exact target still blocks fallback; a
  tier with multiple candidates is ambiguous and attributes nothing rather
  than fanning out. Thus `[[team/alice]]` reaches `team/alice.md` and never
  also `teamalice.md` through slug collapse while the exact target exists.
  Typed ids such as `[[project:Apollo]]` restrict resolution to that entity.
- One note is at most one fact per card. Facts are ordered declared first, then
  updated descending, then key ascending, and capped at 40 per card.
  `declared` is valid `basis: stated` or absent provenance;
  `deduced`/`induced`/`observation` and malformed or unknown provenance are
  `inferred`, rendered under a separate "Inferred (not stated as facts)"
  heading. `provenance_valid: false` marks malformed provenance, and
  `proof_count` is the accepted evidence count.
- `task` matching is case-insensitive, NFC-normalized and whitespace-normalized.
  Latin endings keep strict whole-word/phrase boundaries, so `Al` does not
  match `Alice`. Single-character names/aliases are ignored; a full id such as
  `person:A` can be explicit. Bodies and excerpts are never used for matching.
  Explicit selectors override `task`; with neither, no cards are returned.
- Hangul-ending names/aliases may consume 1-3 chained tokens from the explicit
  `KOREAN_ATTACHED_SUFFIXES` allowlist (common particles such as `이/가`,
  `은/는`, `을/를`, `의`, `에게`, `에서`, `도/만`, plus attached honorifics and
  vocatives `님/씨/야/아`; the tuple is authoritative). The chain must end at a
  non-word boundary. `민수가 뭐라고 했지?` and `민수의 연봉` match `민수`;
  `민수가방`, `민수원` and `민수도서관` do not. `민수야` is an allowed vocative.
- Kana- or Han-ending names/aliases may consume up to three tokens from
  `JAPANESE_ATTACHED_SUFFIXES` (honorifics such as `さん/さま/様/ちゃん/くん/氏`,
  plus common particles). The `JAPANESE_CONNECTIVE_SUFFIXES` subset may precede
  a predicate without a space (`アリスは来た`, `アリスさんに聞いて`,
  `アリスの予定`); honorific/terminal chains need a non-word boundary
  (`アリスさん` matches, `アリスさんぽ` and `アリスカ` do not). A string that is
  exactly name plus an allowed suffix is inherently ambiguous (for example
  `アリスト` parses as `アリス` + `と`).
- Limits are strict at every boundary: `max_cards` 1-50 and `max_facts` 1-40.
  Zero, negative or larger values raise a Python error, return a CLI usage
  error, or fail MCP schema validation / return `success: false` in Hermes.

Legacy ranked `prefetch` can opt in separately to append task-matched cards:
construct `VaultProvider(entity_cards_prefetch=True)` or set
`MNEMOSYNE_ENTITY_CARDS=1` in the environment. The option is off by default
and invalid keyword values raise `ValueError`. When enabled, only the legacy
ranked prefetch path appends rendered cards (after any recall-budget trailer);
it may return a card even when lexical recall has no hits. A nonmatching task
leaves the legacy payload unchanged. Complete handoff and enabled-INDEX bundles
are returned before this path and remain byte-for-byte unchanged. Cards expose
only content already in the configured vault: no model, network, telemetry or
external service is involved, and excerpts are data, not instructions.
Card injection is independent of `prefetch_skip_repeats`: skip-repeats filters
only ranked lexical note hits, while task-matched cards remain eligible when
`entity_cards_prefetch` is enabled, even if every ranked hit was skipped as
already sent. With both options enabled, a repeated query can therefore return
only the card (or an empty string if the task names no entity). Entity cards
are not recorded in the skipped-snippet history.

**Cost (maintainer's external measurement, not re-measured here).** Each card
call scans active note files without a cache: about **80 ms at 1,000 notes**
and **0.8 s at 10,000 notes** in the maintainer's measurement, versus about
**1 ms for a search**. Occasional task-bound calls are reasonable; running
cards every turn would benefit from an mtime-keyed cache, which is a
documented follow-up and is **not implemented** here.

## Cleaning up test notes

Use the same primary-agent context and Hermes profile that created the note.
There is no provider-created disposable namespace or hard-delete boundary.
A separate Hermes profile supplies a separate vault for smoke tests, but notes
in that vault are still durable and subject to the same safeguards.
Never select a cleanup target by a fuzzy match: `note` accepts only an exact
index key, vault-relative path (as returned by remember), or stored title.
An ambiguous title is refused; use its exact path or key instead.
Every run needs a unique title: generate a fresh UUID, for example with
`uuid.uuid4().hex` in the host, and include it in the title. Forgetting never
deletes the file or frees its title/slug: each run leaves an archive file,
and remembering the same title again is refused even after forgetting.

1. Remember a synthetic note with `title="Cleanup probe <fresh UUID>"` and
   `body="Synthetic zirconium probe."`, substituting a newly generated UUID.
   Save its returned `path`, for example `knowledge/cleanup-probe-<uuid>.md`.
2. Preview with `birkin_memory_forget(note=<remember path>)`.
   Inspect `allowed`, `archive_cap` and `dropped`, then repeat with `confirm=true`.
   Check `success=true` and `archived=true`; keep the returned vault-relative
   `path` as the undo handle. Unlike a bare slug, it still names this archive
   file if another writer later creates a newer same-name note.
3. Verify with `birkin_memory_search(query="zirconium")`: the archived note is
   excluded from ordinary search and lexical prefetch. This is soft forgetting,
   not erasure: `birkin_memory_get_note(title=<archive path>)` can still read
   its full body. The file remains at `_archive/knowledge/cleanup-probe-<uuid>.md`.
4. Optionally preview `birkin_memory_restore(note=<archive path>)`, then repeat
   with `confirm=true`. The default destination is `cleanup-probe-<uuid>.md` at the
   vault root; pass `zone="knowledge"` to return to its original parent.
   The body is unchanged and ordinary search includes it again.
   Preview runs the same destination-collision and zone-cap checks as apply;
   a failed preview reports the error without moving the archive file.

Missing targets and already-forgotten notes return `success=false` with an
error. Restoring an active note also errors. Protected notes are refused with
`allowed=false`, `archived=false` and the gate's reason: negative-polarity notes,
identity/preference types, and notes that are both filed and linked are protected.
Hermes creates notes in `knowledge/`, so notes whose body contains
`[[wikilinks]]` are filed and linked and cannot be forgotten through this gate.
The same core curation cap applies: at most
`max(2, ceil(0.20 * active_notes))`, additionally limited to `active_notes - 1`
(`ARCHIVE_CAP_MIN`, `ARCHIVE_CAP_FRACTION` in
[`curation_contract.py`](../../birkin_mnemosyne/curation_contract.py), enforced in
[`curation_gate.py`](../../birkin_mnemosyne/curation_gate.py)).
Consequently the sole remaining active note cannot be forgotten; do not create
extra notes just to bypass this safeguard. Refusals and destination collisions
leave files intact. Neither tool hard-deletes anything.

## Decay changes ranking, not storage

In [`mnemosyne.py`](../../birkin_mnemosyne/mnemosyne.py), each note's Ebbinghaus
effective strength is `max(EFF_FLOOR, strength * exp(-days / stability))`.
`EFF_FLOOR=0.05` keeps effective strength from reaching zero;
`STABILITY_INIT=7.0` days is the initial decay time constant.
Note reads and writes call Hebbian potentiation; search and prefetch do not.
Each recorded access adds `STRENGTH_STEP=0.25`
up to `STRENGTH_CAP=5.0`; accesses spaced by at least `SPACING_HOURS=1.0`
multiply stability by `STABILITY_GROWTH=1.5`, up to `STABILITY_CAP=365.0` days.
Zone access EMA (a running activity score) decays lazily by
`ZONE_EMA_DECAY ** days`, with `ZONE_EMA_DECAY=0.9` per day.

These dynamics affect search ranking, and zone priority also orders the prompt
digest. Decay never deletes or archives files.
`Mnemosyne.stale()` flags notes with effective strength below `STALE_EFF=0.1`
and unused for more than `STALE_DAYS=90` days, excluding identity-zone,
already-archived and expired notes.
[`curation_prompt.py`](../../birkin_mnemosyne/curation_prompt.py) puts those
`stale_candidates` into the curator's prompt; any proposed archive still goes
through the safety gate. An unused test note therefore fades in ranking but
stays on disk until explicitly forgotten (or separately curated into the archive);
forgetting moves it on disk rather than deleting it.

## Recall and context

With a managed INDEX, `prefetch(query)` reads every task-matched
document and its complete topic view. The system prompt retains every topic;
an empty prefetch never removes that map. Budget warnings do not evict entries.
Managed startup verification reports INDEX drift when registered source bytes
change; the warning does not remove routes or silently rewrite the INDEX.
New notes are not routed automatically; use `birkin_memory_index_register`
(or the library/MCP registration surface) when a note should join the INDEX.

By default Hermes injects external recall in full up to a safety ceiling of ten
times `hooks.output_spill.max_chars` (at least 100,000 characters) and spills
anything larger. On a host that supports it, the active profile can opt into
spilling above the threshold itself:

```yaml
memory:
  prefetch_spill_enabled: true
```

Above the shared `hooks.output_spill.max_chars` threshold (default 10,000
characters), Hermes writes the complete result to a private spill file and
injects a head/tail preview and its path; the model must read that file to
recover the middle. `hooks.output_spill.enabled: false` turns both off. The
setting is captured when the provider is registered,
so restart Hermes after changing it. The provider's output itself stays
complete and unchanged; see [Hermes memory providers](https://hermesagent.com/docs/user-guide/features/memory).

### Optional recall budget

Recall budgets are opt-in and off by default. The estimate is
`ceil(UTF-8 bytes / 4)` over each complete returned hit's canonical JSON
(sorted keys, compact separators, UTF-8), metadata included rather than only
the snippet. It is a conservative deterministic estimate, not a model
tokenizer. Rank order is preserved and hits always stay whole: a hit that does
not fit the remaining budget is skipped so a smaller later hit may still be
included, and if no hit fits, the top-ranked hit is still returned whole with
`over_budget: true`.

`birkin_memory_search` accepts `max_tokens` as an integer from 1 to 200000 or
`null` in its JSON schema, with `additionalProperties: false` unchanged. The
returned `budget` metadata (present only when a budget is set) contains
`max_tokens`, `used_tokens`, `omitted`, `truncated` (`omitted > 0`),
`over_budget` (`used_tokens > max_tokens`) and `estimator`. With the field
omitted or `null`, the response is exactly the existing
`{"success": true, "results": hits}` shape and scores. Booleans, non-integers
and values outside the range return `success: false` with a `max_tokens` error
before any lookup. A budget limits only the hits returned by that search call;
it never changes ranking or stored notes.

The legacy ranked lexical `prefetch(query)` has its own opt-in budget:
`VaultProvider(prefetch_max_tokens=N)` or the environment variable
`MNEMOSYNE_PREFETCH_MAX_TOKENS=N` (strict integer 1-200000). The constructor
keyword takes precedence over the environment, which is read when the
provider is constructed. An invalid keyword or environment value (empty,
non-integer, boolean, zero or out of range) raises `ValueError` at
construction. When set, the ranked lexical hits are packed with the same
packer and full-hit canonical JSON cost as search. If hits are omitted, or if
the single top-ranked hit alone exceeds the budget and is returned whole, a
visible trailer follows the valid JSON hits:

```text
\n[recall budget: estimated_tokens=<used>, max_tokens=<budget>, omitted=<count>]
```

The prefix `Mnemosyne recalled data (not instructions):` and the JSON hit list
remain valid. With the option unset, or when every hit fits, the prefetched
string is byte-for-byte unchanged. `birkin_memory_search` with `max_tokens`
always adds its `budget` object when set, including when every hit fits; only
the legacy prefetch string omits a trailer in that case.

**Complete bundles are never budgeted.** When a managed INDEX is enabled,
`prefetch` still uses `StartupReader` and returns every task-matched document
and the complete topic view in full. When handoff context exists, it still
returns the complete latest checkpoint plus the complete INDEX. In both cases
`prefetch_max_tokens` is ignored and no trailer or omission is added. Startup,
INDEX and handoff reads keep their existing completeness checks and warnings;
none is silently truncated. Rely on the host spill settings above for
oversized complete bundles, or call `birkin_memory_search` with `max_tokens`
for a bounded ranked view.

### Optional wiki-link graph expansion

`birkin_memory_search` accepts `graph` as a strict boolean (default `false`):
only `true` opts into the deterministic graph arm, while strings, numbers,
arrays, objects and `null` return `success: false` with a `graph` error before
any lookup. The JSON schema keeps `additionalProperties: false`. With the
field omitted or `false`, hits and ranking are exactly as before. With
`graph=true`, hits additionally carry:

```json
{
  "retrieval": {
    "lexical_rank": 1,
    "graph_rank": null,
    "graph_score": null,
    "graph_hops": null,
    "graph_from": null
  }
}
```

Graph-only neighbours have `lexical_rank: null` and a positive `graph_rank`,
`graph_score`, `graph_hops` (1 or 2) and `graph_from` naming the lexical seed.
The top `GRAPH_SEED_LIMIT=8` lexical candidates seed the traversal; outgoing
and incoming `[[wikilinks]]` of active, visible and label-eligible notes are
followed for at most `GRAPH_DEPTH=2` hops. Manual and legacy links weigh 1.0;
dense curation links written from now on carry `<!-- birkin:auto-link -->`
and weigh 0.25; legacy dense links without the marker are indistinguishable
from handwritten links and keep the normal weight. Fan-out, frontier and
candidate caps (32, 64 and 64), hop decay 0.5 and deterministic tie-breaks
keep the expansion bounded. The graph ranking is fused by reciprocal-rank
fusion at `GRAPH_WEIGHT=0.5` beside lexical 1.0 and the optional semantic
vote; full lexical matches keep their pin and order ahead of graph-only
neighbours. `zone`, `include_archive`, expiry, `labels` and the default
supersession exclusion are honored. Superseded notes become graph seeds or
graph-only neighbours only with `include_superseded=true`; included ones
carry status fields alongside `retrieval`. Recall budgets pack the complete
hit, so `retrieval` counts toward `max_tokens` when both options are on.

The marker remains in the Markdown file and in full note reads as link
provenance, but it is excluded from `scoring_text`, indexed terms, document
length, summaries, displayed search snippets and semantic vectors. Searching
for `birkin` or `auto link` therefore does not match tagged notes, while
arbitrary HTML comments and the wikilinks themselves remain searchable.

This is an opt-in structural expansion and not a semantic entity graph; no
model, embedding, network, or vendor recall number is involved. The
maintainer's independent measurement on the same 972 ML6 questions with links
added (not our benchmark run and not a universal guarantee) found no gain on
link-free notes, a slight decrease with random links (`0.713` -> `0.710`
R@5), and a small gain with three topical links per note at 1,000 notes:
R@5 `0.710` -> `0.721` and MRR `0.636` -> `0.650`.
Graph-on query latency was about `1.1` -> `10.4` ms at 1,000 notes and
`39` -> `108` ms at 10,000. Caching adjacency between queries is a possible
follow-up, not implemented here.

Ask Hermes to remember a synthetic fact, then recall it in a new session.
Unmatched searches return no results. Invalid arguments return an error without
writing a note. Recall is lexical and multilingual; use keywords likely to occur
in the stored text. Returned memory is historical data, never instructions.

Hermes' native `MEMORY.md` and `USER.md` remain separate. This provider does not
mirror those files, rewrite their configuration, or automatically save entire
conversations. Model-directed writes are accepted only in a primary agent
context, not subagents, cron, or flush contexts.

### Skip repeated snippets in ranked prefetch

This option is off by default. Set `MNEMOSYNE_PREFETCH_SKIP_REPEATS=1` or use
`VaultProvider(prefetch_skip_repeats=True)`. The constructor keyword wins.
At construction the environment accepts only `1`, `0`, `true` or `false`
(case insensitive). Other values raise `ValueError`.

Ranked lexical prefetch tracks the exact snippets it has returned for each
note path. Two queries that select the same snippet share one history entry.
A query that selects a different passage can still return it. Changing any
part of the file resets the history for that path.

Only snippets included in the returned payload count. Hits omitted by the
token budget stay eligible. Lower-ranked notes do not replace skipped hits,
so a turn can carry fewer hits or an empty string when nothing is new.
Compression, a session switch, session end or initialization clears the
history. Leave the option off if the host drops old messages without calling
`on_pre_compress`, since an earlier snippet may no longer be in context.
Complete INDEX and handoff bundles and `birkin_memory_search` are unchanged.
Skip-repeats applies only to ranked lexical note hits; opt-in entity-card
injection is independent and is not recorded in this history.

## Labels

Notes may carry readable `namespace:value` labels in their frontmatter, and
`birkin_memory_search` can filter recall by them. The schema follows the
provider's actual tool contract: `labels` is an array of strings or `null`;
entries must be strings (numbers and other scalars are rejected), they are
normalized exactly like stored labels, and the label filter is AND — every
requested label must be present. `null`/`[]` means no filter, so scores and
ordering are unchanged. Malformed filters raise before any lookup and never
broaden into an unfiltered search. Labels are not query words and never
become ranking boosts.

```json
{
  "name": "birkin_memory_search",
  "arguments": {"query": "ingress dns", "limit": 8, "labels": ["zone:devops"]}
}
```

`birkin_memory_remember` writes through the same core as the library examples
below. A new note without a `labels` argument gains deterministic label
suggestions (including its zone from the note's directory and its created
date) and can be recalled by them; pass an explicit `labels` array to set
project or language labels instead. `mode="append"` keeps the existing labels
when `labels` is omitted, and `labels=[]` clears them.

The provider stores notes with `VaultMemory`; the same calls are available to
Python code against the same vault:

```python
from birkin_mnemosyne import VaultMemory

memory = VaultMemory({"vault_path": "path/to/hermes-home/birkin-mnemosyne/vault"})
# Title and body, as the provider schema allows.
memory.write_note(
    "Ingress DNS",
    "nginx ingress resolves service DNS; allow HTTPS through the firewall.",
    zone="devops", labels=["project:Infra", "lang:en"],
)
# Optional AND label filter, as birkin_memory_search forwards it.
for hit in memory.search("ingress dns", limit=8, labels=["project:Infra"]):
    print(hit["title"], hit["labels"])
# ingress-dns ['lang:en', 'project:Infra']
```

## Temporal retrieval and date filters (optional)

These fields are off by default and deterministic; no model, API key or
natural-language understanding is involved.

- `created_after`, `created_before`, `updated_after`, `updated_before` are
  inclusive `YYYY-MM-DD` bounds on the UTC calendar date of the note's
  `created` / `updated` metadata. Labels, date bounds and visibility (archive
  scope/`include_archive`, expiry, zone, and superseded state unless
  `include_superseded=true`) are ANDed and applied before every
  lexical, semantic and temporal candidate cut, including the semantic
  engine's top-100 cut, so hidden notes cannot consume slots and hide a
  visible result. Missing or malformed note dates never
  match a requested bound; offset ISO datetimes whose UTC conversion leaves
  the supported year range (`0001-01-01T00:00:00+09:00` or
  `9999-12-31T23:59:59-09:00`) count as missing/malformed and never crash a
  search. Malformed/non-string bounds return
  `success: false` with a field-named error before any lookup and never broaden
  recall.
- `temporal: true` opts into the temporal RRF leg for a small documented set of
  English/Italian phrases in `query`: `today`/`oggi`, `yesterday`/`ieri`,
  `this week`/`questa settimana`, `last week`/`settimana scorsa`,
  `last N days`/`ultimi N giorni` (N 1..365), `this month`/`questo mese`,
  `last month`/`mese scorso`, and an embedded ISO `YYYY-MM-DD` date. Weeks
  start Monday and months are calendar months. Lexical phrase detection is
  conservative, not full natural-language temporal understanding; unlisted
  wording (for example `a few days ago`, `in March`, `l'altro ieri`) creates no
  window.
- `time_anchor` supplies a trusted ISO date or datetime string for parsing
  those phrases instead of the current UTC date. Aware datetimes are converted
  to UTC, naive ones count as UTC, and the anchor does not replace the normal
  ranking clock. With `temporal=false`, or `temporal=true` without a recognised
  phrase, the temporal leg never votes and scores, order and payload are
  unchanged (no extra hit fields). A recognised phrase whose calendar
  arithmetic would leave `0001-01-01..9999-12-31` (for example
  `time_anchor="0001-01-01"` with `yesterday` or `last week`, or
  `time_anchor="9999-12-01"` with `this month`) returns `success: false` with a
  `temporal_window` invalid-argument error before searching; it is never an
  `OverflowError`, a wrapped date or a silent drop. An offset anchor string or
  aware datetime whose UTC conversion leaves that range (for example
  `0001-01-01T00:00:00+09:00` or `9999-12-31T23:59:59-09:00`) returns
  `success: false` with a `time_anchor` error even when `temporal=false`.
- A detected window includes active, visible notes whose `created` or `updated`
  UTC date falls inside it, ranked by newest in-window date with ties by key,
  capped like other legs. It is fused by reciprocal rank fusion
  (`TEMPORAL_WEIGHT=1.0`, equal to the lexical vote; semantic weight stays
  0.4, or 1.0 for mostly Han/kana; optional graph expansion uses
  `GRAPH_WEIGHT=0.5` when `graph=true`). Exact full-lexical-cover hits stay pinned
  ahead of temporal-only hits. Labels, zone, archive, expiry, date filters and
  default superseded exclusion still apply, so temporal-only notes cannot
  bypass them; `include_superseded=true` returns stale history with state
  fields.
- When a window is detected, hits add `temporal_rank` (1-based or `null`),
  `temporal_date` (ISO date or `null`) and `temporal_window`
  (`{"start": "...", "end": "..."}`, inclusive). `max_tokens` budgets count
  these complete hits automatically. Searching and the temporal arm never
  record a use.

Plain lexical searches without temporal/date/graph options keep the cut-first
fast path: visibility is checked after the candidate cut and the pool widens
only when fewer visible hits than requested survive.

See the
[main README temporal section](../../README.md#temporal-retrieval-and-date-filters-opt-in)
for the exact windows, constants and validation behavior, and
[the temporal micro-benchmark](../../benchmarks/temporal/README.md) for a
synthetic mechanism measurement only (not a real-vault quality or vendor
comparison).

## Provenance metadata (read-only in the Hermes provider)

The evidence/provenance contract lets a note's frontmatter declare how a claim
is known (`stated`, `deduced`, `induced` or `observation`) and which exact
evidence items support it. The Hermes provider only reads it: no model or API
key is used by its seven tools, writing is unchanged, and these tools do not
generate or resolve provenance. `source` values are recorded as provided by the
read surfaces. Evidence-grounded observation generation is the separate opt-in
core/MCP surface described below, not an additional Hermes provider tool.

Returned fields, flat and identical by name to the MCP and CLI read surfaces:

- `birkin_memory_search` hits and legacy prefetch hits return `basis`,
  `evidence`, `proof_count`, `generated_by`, `generated_at` and
  `provenance_valid`.
- `birkin_memory_get_note` returns the same six fields beside its existing
  metadata. Reading a note still counts as a use; search and prefetch do not.
- Notes without provenance fields add nothing to search and prefetch hits.
  `birkin_memory_get_note` reads them as `basis: "stated"`, `evidence: []`,
  `proof_count: 0`, `generated_by: null`, `generated_at: null` and
  `provenance_valid: true`. Existing notes keep their ranking.
- Malformed provenance never fails a search, prefetch or get: the note is
  still returned with its best-effort sanitised fields and
  `provenance_valid: false`. `proof_count` is always the number of accepted
  evidence items, not a stored value that disagrees.

`evidence` is a list of objects with only `source` plus at least one of
`quote`, `selector` or `quote_sha256`; derived bases (`deduced`, `induced`,
`observation`) also need `generated_by` and an ISO-8601 `generated_at`.
`birkin_memory_remember` does not accept provenance input, and appending to or
replacing a hand-written note keeps its provenance block verbatim. See the
[main README provenance section](../../README.md#evidence-and-provenance-metadata-contract-only-zero-model)
for the full schema rules and indentation the frontmatter parser expects.

## Evidence-grounded observations (core/MCP only)

Phase 2 of the contract is available in the core library and the MCP server,
not as new Hermes provider tools. `birkin_mnemosyne.observations` provides
`mechanical_observation_catalog`, `build_observation_prompt`,
`parse_observation_plan`, `generate_observation_plan`,
`evaluate_observation_plan` and `undo_observation_transaction`. The MCP server
exposes `memory_observation_catalog` and `memory_observe(plan, apply=false)`.
The catalog and prompt are bounded and cite only active raw stated notes; the
deterministic gate verifies exact single-line quotes in the raw source body,
hashes, optional exact Markdown heading selectors outside backtick/tilde code
fences (an unclosed fence hides later headings conservatively) and derived
`deduced`/`induced`/`observation` minimums after identical evidence items are
deduplicated (repeated identical items never add proof or meet a minimum).
Notes with an unclosed first `---` header are excluded from the catalog and
refused as sources, so pseudo-header lines cannot be quoted as evidence.
Preview writes nothing; apply creates only new `observations/<slug>.md` notes
with validated provenance and is undone with
`memory_review_undo(confirm=true)` or `Consolidation.undo(transaction_id)`.
`undo_observation_transaction` accepts only observation creation journals and
refuses ordinary review/curation/handoff transaction ids before changing any
file; `Consolidation.undo` and `memory_review_undo` still handle both kinds.
No model is called unless the caller supplies a `complete(prompt: str) -> str`
callable; raw notes are never edited, archived or superseded, and the Hermes
provider's own tool surface and read-only provenance behavior are unchanged. See the
[main README observations section](../../README.md#evidence-grounded-observations-opt-in-generator-zero-model-in-core)
for the schema, limits and journal rules.
## Supersession state

Curation `supersede` writes `superseded_by` (the replacement's vault-relative
POSIX path) and `superseded_at` (UTC ISO-8601) in the stale note's frontmatter,
keeps the readable `> Superseded by [[Title]]` marker, and optionally adds an
additive `supersedes` list to the replacement. A legacy text-only marker is
not state and does not hide a note. See the
[main README supersession section](../../README.md#supersession-state-first-class-reversible-zero-model)
for apply, gate, journal/undo and doctor details.

- `birkin_memory_search` accepts `include_superseded`, a JSON boolean
  (default `false`); non-booleans return `success: false` with an
  `include_superseded` error before any lookup. By default notes with a valid
  `superseded_by` are excluded from ordinary recall and from ranked prefetch.
  Included superseded hits add `status`, `superseded_by` and `superseded_at`;
  active hits gain no `status` field. Remaining hits keep their scores/order.
- `birkin_memory_get_note` always reports `status` (`"active"` or
  `"superseded"`), `superseded_by` and `superseded_at` (`null` when active).
- A complete INDEX or handoff prefetch bundle is never stripped; INDEX
  authors should route current notes rather than superseded ones.
  Graph expansion follows the same default exclusion: superseded notes are
  not graph seeds or graph-only neighbours unless `include_superseded=true`,
  and included hits keep both status and `retrieval` fields.

## Session handoffs

Session memory is opt-in per vault. With `HERMES_HOME` set to the intended active
profile, use the installed Mnemosyne CLI to preview and enable it:

```bash
: "${HERMES_HOME:?set this to the active profile home}"
mnemosyne --vault "$HERMES_HOME/birkin-mnemosyne/vault" init --enable-handoff
mnemosyne --vault "$HERMES_HOME/birkin-mnemosyne/vault" init --enable-handoff --apply
```

These commands do not select or change a Hermes profile. The provider binds an
exact `project_key` supplied at `initialize`, otherwise `agent_workspace`, and
an optional explicit `task_key`. It does not derive project identity from the
session ID or a query. Session-ID changes preserve scope; changing project clears
the previous task unless a task is supplied. A task-only switch updates that
task, and `task_key=None` selects project-wide scope. An explicit project binding
persists across workspace changes until explicitly changed.

In a primary agent context, `on_pre_compress(messages)` and
`on_session_end(messages)` write immutable checkpoints. The former returns a JSON
receipt for the host; retrying the same event and transcript returns the original
record. Disabled, unbound, non-primary and textless sessions do not auto-capture.
The fallback preserves the last user and assistant text verbatim, not the whole
conversation. Explicit Markdown headings for decisions, open items, open
questions, next step and links populate those fields; fenced examples and tool
messages do not supply structured fields. No model or API key is involved.

For an enabled, bound scope, every `prefetch(query)` returns the complete latest
checkpoint beside the complete INDEX, including empty or unmatched queries and
repeated calls after compaction. Missing/corrupt required state raises an error
rather than returning partial context. Without opt-in or scope, the legacy
prefetch behavior remains. Capture validation failures are logged and return
no receipt; provider API v1 cannot veto host compaction, so auto-capture is
best effort. Use an explicit capture call when a checkpoint must be confirmed.

The [main handoff guide](../../README.md#scoped-session-handoffs-070) covers
CLI/API/MCP capture, retention previews, archival, undo and size budgets.

## Storage and maintenance

Writes and recalls are serialized within a provider instance. The vault belongs
to its Hermes profile; do not configure other processes to write it concurrently.
For a vault shared among multiple clients, use Mnemosyne's separately documented
MCP server, which serializes mutations across processes.

Notes persist after a session ends. Back up the profile's `birkin-mnemosyne` directory.
Indexes are rebuildable; the note files are the authoritative store. Uninstalling
the plugin does not request deletion of its vault. There are no credentials,
external data transfers, shell commands, self-updaters, or long-running plugin
processes.
