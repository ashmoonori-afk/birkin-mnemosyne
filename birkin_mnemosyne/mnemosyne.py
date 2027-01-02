"""Mnemosyne — the mechanical memory engine (zones, index, decay, priority).

Named after the Greek goddess of memory. This is the LLM-free half of
the Mnemosyne memory palace:

- **Index** — a stat-fingerprinted inverted index over the Obsidian vault, so
  ``search``/``render``/``list_notes`` never re-read the whole vault (closes
  the second half of review finding M4). Only changed files are re-parsed.
- **Zones** — notes live in nested subdirectories of the vault
  (``vault/<zone/path>/note.md``, mempalace wing/room analog); the vault root is
  the *inbox*. ``_archive`` is the soft-forget zone (hermes curator's
  "archive, never delete").
- **BM25** — Okapi ranking over the index (k1/b as in mempalace's searcher),
  with a Unicode-aware tokenizer (NFKC + casefold, accent-folded Latin words,
  Hangul runs + bigrams, CJK unigrams + bigrams) and a small bonus for notes
  that match every script of a code-switched query. Limits: scripts whose
  words contain combining vowel signs (Devanagari, Thai) are split at those
  signs, because the stdlib ``re`` has no ``\\p{M}``; a TypeScript port
  should use ``[\\p{L}\\p{M}\\p{N}]`` with the ``u`` flag, iterate code points
  (astral Han), and emulate ``casefold`` (``ß`` -> ``ss``).
- **Dynamics** — per-note Ebbinghaus decay + Hebbian potentiation adapted
  from mempalace ``dynamics.py`` and — unlike mempalace — wired into ranking.
- **Zone priority** — per-zone EMA of accesses with daily decay; boosts
  retrieval and orders the prompt digest.

Judgment (which notes are truly related, where a note belongs, what to
archive) stays with Morpheus/the LLM; this module only produces mechanical
candidates and applies decisions.

Two sidecar files live next to the notes:

- ``.mnemosyne-index.json.z``  — CACHE (zlib JSON), rebuildable at any time.
- ``.mnemosyne-dynamics.json`` — STATE (usage); survives index rebuilds.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import logging
import math
import os
import re
import stat
import threading
import time
import unicodedata
import weakref
import zlib
from collections.abc import Iterable, Iterator, Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from . import frontmatter, graph_retrieval, supersession
from .graph_retrieval import (AUTO_LINK_MARKER as AUTO_LINK_MARKER,
                              AUTO_LINK_RE as AUTO_LINK_RE,
                              GRAPH_AUTO_WEIGHT as GRAPH_AUTO_WEIGHT,
                              GRAPH_DEPTH as GRAPH_DEPTH,
                              GRAPH_HOP_DECAY as GRAPH_HOP_DECAY,
                              GRAPH_MANUAL_WEIGHT as GRAPH_MANUAL_WEIGHT,
                              GRAPH_MAX_CANDIDATES as GRAPH_MAX_CANDIDATES,
                              GRAPH_MAX_FANOUT as GRAPH_MAX_FANOUT,
                              GRAPH_MAX_FRONTIER as GRAPH_MAX_FRONTIER,
                              GRAPH_SEED_LIMIT as GRAPH_SEED_LIMIT,
                              GRAPH_WEIGHT as GRAPH_WEIGHT,
                              GraphHit as GraphHit)
from .labels import read_labels
from .label_values import LabelError, normalize_labels
from .label_frontmatter import provenance_text, scoring_text
from .atomic import atomic_write, atomic_write_bytes
from .vault_lock import VaultLock
from .vault_paths import archived_zone, checked_note_path, hidden_or_cache
from .temporal import (
    TemporalWindow, anchor_date, detect_temporal_window, note_utc_date,
    parse_date_filter, parse_time_anchor, validate_temporal_flag,
)

if TYPE_CHECKING:
    from .semantic import SemanticIndex

log = logging.getLogger(__name__)

# -- constants (single tuning source; see design §8) -------------------------

K1, B = 1.5, 0.75                     # Okapi BM25 (mempalace searcher.py)
CAND = 32                             # BM25 candidates before re-ranking
FUSE_DEPTH = 100                      # per-leg ranks fed to RRF (semantic)
RRF_K = 5                             # reciprocal-rank-fusion constant (dev-tuned)
SEM_WEIGHT = 0.4                      # semantic vote in the fusion (dev-tuned) ...
SEM_WEIGHT_CJK = 1.0                  # ... and for queries written mostly in Han/kana
TEMPORAL_WEIGHT = 1.0                 # temporal vote in RRF: same weight as lexical
STRENGTH_STEP, STRENGTH_CAP = 0.25, 5.0
STABILITY_INIT, STABILITY_GROWTH, STABILITY_CAP = 7.0, 1.5, 365.0
EFF_FLOOR = 0.05                      # nothing fully vanishes (mempalace)
SPACING_HOURS = 1.0                   # Cepeda spacing gate (mempalace)
ZONE_EMA_DECAY = 0.9                  # per-day zone priority decay
W_DYN, W_ZONE = 0.3, 0.2              # ranking boost weights
STALE_EFF, STALE_DAYS = 0.1, 90       # hermes curator archive tier
MAX_ZONES = 24
RELATED_LIMIT = 5                     # A-MEM: keep top-k small
RELATED_QUERY_TERMS = 12
INDEX_VERSION = 7                     # 2-3: Unicode tokenizer, stems; 4: zlib; 5: labels; 6: supersession; 7: auto_links after 6 supersession
SCRIPT_BONUS = 0.5                    # per extra query script a note matches
STEM_PREFIX, STEM_MIN, STEM_MARK = 5, 6, "~"   # truncation stem of long words
INDEX_SAVE_INTERVAL = 2.0              # single-note changes save the index at most this often (s)
SCAN_TTL = 2.0                        # search() stats the vault at most this often (s)
# Search-time query expansion: the weight of a term the caller adds to a query,
# graded by its distance from the query's own words (which weigh 1.0). Dev-tuned.
EXPANSION_WEIGHTS = {"synonyms": 0.75, "keywords": 0.75,
                     "related": 0.4, "note_line": 0.4}

_clock = time.monotonic               # module-level so tests can drive the TTL

INDEX_FILE = ".mnemosyne-index.json.z"
LEGACY_INDEX_FILE = ".mnemosyne-index.json"   # pre-v4 cache, removed on save
DYNAMICS_FILE = ".mnemosyne-dynamics.json"
ARCHIVE_ZONE = "_archive"
# identity is the always-rendered "L0" zone; it never counts as stale.
IDENTITY_ZONE = "identity"

ZONE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")


def auto_link_targets(text: str) -> list[str]:
    """Wikilink targets written with the auto-link marker on their line.

    A target that also appears on an unmarked line (a hand-written link to
    the same place) is manual/unknown and is not listed as auto.  Legacy
    links written before the marker existed have no tag and therefore count
    as manual/unknown.
    """
    marked: set[str] = set()
    plain: set[str] = set()
    for line in text.splitlines():
        targets = WIKILINK_RE.findall(line)
        if not targets:
            continue
        if AUTO_LINK_RE.search(line):
            marked.update(targets)
        else:
            plain.update(targets)
    return sorted(marked - plain)


_CJK = ("\u3005\u3007\u3040-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff"
        "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003134f")
_HANGUL = "\uac00-\ud7a3"
# one match per run: (CJK run | Hangul run | any other letters/digits)
_CJK_CHAR = re.compile(f"[{_CJK}]")
_RUN_RE = re.compile(rf"([{_CJK}]+)|([{_HANGUL}]+)|([^\W_{_CJK}{_HANGUL}]+)")

# Mechanical default placement for *new* notes (mempalace FOLDER_ROOM_MAP
# analog); Morpheus refines placement nightly via memory_rezone.
TYPE_ZONE = {
    "person": "people", "project": "projects", "preference": "identity",
    "fact": "knowledge", "topic": "knowledge", "session": "journal",
}


def slug(title: str) -> str:
    """Filesystem/wikilink slug (single source; memory.py re-exports)."""
    # NFC so a decomposed title (macOS file names) and its composed form
    # name the same note; NFKC would change slugs of ordinary NFC titles.
    s = re.sub(r"[^\w\s-]", "", unicodedata.normalize("NFC", title).strip().lower())
    s = re.sub(r"[\s_-]+", "-", s).strip("-")
    return s or "note"


_WINDOWS_INVALID_CHARS = frozenset('<>:"|?*')


def normalize_zone(zone: str, *, allow_archive: bool = False) -> str:
    """Canonical zone name for ``write_note``, ``rezone`` and ``search``.

    ``""``/``"inbox"`` mean the vault root and come back as ``""``. A zone is
    the complete POSIX relative parent of its notes, so nested folders
    (``"projects/2024"``) and human-named folders with spaces or mixed case
    (``"Deep Work"``) are accepted with their spelling preserved; legacy
    valid one-component names keep the old canonical form (``"Projects"`` ->
    ``"projects"``). Rejected: absolute/drive/UNC/backslash paths, empty, dot
    and dot-dot components, hidden/cache components (``.obsidian``,
    ``node_modules``...), controls and Windows-invalid filename characters.
    Names are never slugged: anything unacceptable is refused instead of
    silently becoming another zone. The archive is refused unless
    ``allow_archive`` (``rezone`` and ``search`` may name it; ``write_note``
    may not: use forget/rezone)."""
    z = zone.strip()
    if z.casefold() in ("", "inbox"):
        return ""
    parts = z.split("/")
    if any(not p or p in (".", "..") for p in parts):
        raise ValueError(f"invalid zone name {zone!r} "
                         "(want a relative folder path or 'inbox')")
    if len(parts) == 1 and parts[0].casefold() == ARCHIVE_ZONE:
        if allow_archive:
            return ARCHIVE_ZONE
        raise ValueError("cannot write a new note into the archive zone "
                         f"{ARCHIVE_ZONE!r}; use forget or rezone")
    out: list[str] = []
    for p in parts:
        if ("\\" in p
                or any(ord(c) < 32 or ord(c) == 127 for c in p)
                or any(c in _WINDOWS_INVALID_CHARS for c in p)
                or p.endswith((" ", "."))):
            raise ValueError(f"invalid zone name {zone!r} "
                             "(want a relative folder path or 'inbox')")
        if hidden_or_cache(p):
            raise ValueError(f"invalid zone name {zone!r} "
                             "(want a relative folder path or 'inbox')")
        if p.casefold() == ARCHIVE_ZONE and not allow_archive:
            raise ValueError("cannot write a new note into the archive zone "
                             f"{ARCHIVE_ZONE!r}; use forget or rezone")
        out.append(p)
    if len(out) == 1:
        lowered = out[0].casefold()
        return lowered if ZONE_RE.fullmatch(lowered) else out[0]
    return "/".join(out)


# -- pure functions -----------------------------------------------------------

def _fold_char(c: str) -> str:
    """Strip accents from Latin letters only (é -> e, ệ -> e); other scripts
    keep their marks (kana voicing marks, Cyrillic й)."""
    if ord(c) >= 0x250 and not "\u1e00" <= c <= "\u1eff":
        return c
    base = "".join(x for x in unicodedata.normalize("NFD", c)
                   if not unicodedata.combining(x))
    return base if len(base) == 1 else c


_HALFWIDTH_VOICING = frozenset("\uff9e\uff9f")


def normalize_with_offsets(text: str) -> tuple[str, list[int]]:
    """``text`` normalised exactly like :func:`tokenize` sees it (NFKC,
    casefold, Latin accent folding) plus, for every normalised character,
    the index of the original character it came from (and ``len(text)`` as
    a final sentinel), so a match found in the normalised text can be cut
    out of the original. Works per base character + the marks that compose
    with it (combining marks, halfwidth voicing marks, Hangul medial/final
    jamo)."""
    if text.isascii():
        return text.lower(), list(range(len(text) + 1))
    out: list[str] = []
    offsets: list[int] = []
    i, n = 0, len(text)
    while i < n:
        j = i + 1
        while j < n and (unicodedata.combining(text[j])
                         or text[j] in _HALFWIDTH_VOICING
                         or "\u1160" <= text[j] <= "\u11ff"):
            j += 1
        cluster = unicodedata.normalize("NFKC", text[i:j]).casefold()
        if not cluster.isascii():
            cluster = "".join(map(_fold_char, cluster))
        out.append(cluster)
        offsets.extend([i] * len(cluster))
        i = j
    offsets.append(n)
    return "".join(out), offsets


def tokenize(text: str) -> list[str]:
    """NFKC + casefold, then per run of one script class:

    - Latin/Cyrillic/... words -> one accent-folded token (``azafrán`` ->
      ``azafran``, ``Straße`` -> ``strasse``), plus for words of 6+ letters
      a truncation stem of their first 5 letters (``verlangerung`` ->
      ``verla~``) so inflections and compounds meet (``verlängert``);
    - Hangul runs -> the run + character bigrams (Korean without a
      morphological analyzer, unchanged from v1);
    - Han/kana runs -> character unigrams + bigrams (Chinese/Japanese have no
      spaces; unigrams keep one-character words, bigrams keep precision).
    """
    toks: list[str] = []
    norm = unicodedata.normalize("NFKC", text).casefold()
    for cjk, hangul, word in _RUN_RE.findall(norm):
        if word:
            folded = word if word.isascii() else "".join(map(_fold_char, word))
            toks.append(folded)
            if len(folded) >= STEM_MIN and folded.isalpha():
                toks.append(folded[:STEM_PREFIX] + STEM_MARK)
        elif hangul:
            toks.append(hangul)
            toks.extend(hangul[i:i + 2] for i in range(len(hangul) - 1))
        else:
            toks.extend(cjk)
            toks.extend(cjk[i:i + 2] for i in range(len(cjk) - 1))
    return toks


def _script(token: str) -> str:
    """Script class used by the code-switch bonus: "hangul", "cjk" (Han and
    kana together - one Japanese phrase mixes both), "latin" for every other
    letter, and "" for digit-only tokens, which belong to no language."""
    c = token[0]
    if "\uac00" <= c <= "\ud7a3":
        return "hangul"
    if _CJK_CHAR.match(c):
        return "cjk"
    return "" if token.isdigit() else "latin"


def expansion_weights(expansions: Mapping[str, Any],
                      literal: Iterable[str]) -> dict[str, float]:
    """{token: weight} for the terms a caller adds to a query at search time.

    ``expansions`` maps a tier of ``EXPANSION_WEIGHTS`` to a string or a list
    (or tuple) of strings; a one-shot iterator is refused, because callers
    read the value more than once. A token already among the query's own tokens (``literal``) is
    left out, so an expansion never counts a query word twice, and a token
    given in several tiers keeps its highest weight. Raises ``ValueError``
    for an unknown tier or a value that is not text."""
    lit = set(literal)
    out: dict[str, float] = {}
    for tier, value in expansions.items():
        weight = EXPANSION_WEIGHTS.get(tier)
        if weight is None:
            raise ValueError(f"unknown expansion tier {tier!r} "
                             f"(want one of {sorted(EXPANSION_WEIGHTS)})")
        if value is None:
            continue
        parts = [value] if isinstance(value, str) else value
        if (not isinstance(parts, (list, tuple))
                or not all(isinstance(p, str) for p in parts)):
            raise ValueError(f"expansion tier {tier!r} must be a string or a "
                             "list of strings")
        for t in tokenize(" ".join(parts)):
            if t not in lit and weight > out.get(t, 0.0):
                out[t] = weight
    return out


def bm25_scores(terms: list[str], postings: dict[str, dict[str, int]],
                doclens: dict[str, int], avgdl: float,
                n_docs: int, weights: Mapping[str, float] | None = None,
                script_bonus: bool = True) -> dict[str, float]:
    """Okapi BM25 over an inverted index; returns {slug: score}.

    Queries that mix scripts get a coordination factor ``1 + SCRIPT_BONUS x
    (scripts matched - 1)``: in a code-switched query ("moving checklist
    手続き") the rare English words otherwise let English notes that match
    only them outrank the note that matches both halves. Single-script
    queries are plain BM25.

    ``weights`` scales single terms (a term it does not name weighs 1.0) and
    ``script_bonus=False`` leaves the coordination factor out; both exist for
    expansion terms, which must stay weaker than the query's own words.
    """
    scores: dict[str, float] = {}
    scripts: dict[str, set[str]] = {}
    avgdl = avgdl or 1.0
    uniq = list(dict.fromkeys(terms))       # unique, order-preserving
    for t in uniq:
        post = postings.get(t)
        if not post:
            continue
        df = len(post)
        idf = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
        if weights is not None:
            idf *= weights.get(t, 1.0)
        script = _script(t)
        for s, tf in post.items():
            dl = doclens.get(s, avgdl)
            denom = tf + K1 * (1 - B + B * dl / avgdl)
            scores[s] = scores.get(s, 0.0) + idf * tf * (K1 + 1) / denom
            if script:
                scripts.setdefault(s, set()).add(script)
    if script_bonus and len({_script(t) for t in uniq} - {""}) > 1:
        for s in scores:
            scores[s] *= 1 + SCRIPT_BONUS * max(0, len(scripts.get(s, ())) - 1)
    return scores


def _parse_dt(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def default_dynamics(created: str | None = None) -> dict[str, Any]:
    dt = _parse_dt(created) or datetime.now(timezone.utc)
    return {"strength": 1.0, "stability": STABILITY_INIT,
            "access_count": 0, "last_access": dt.isoformat()}


def effective_strength(dyn: dict[str, Any], now: datetime) -> float:
    """Ebbinghaus retention: ``strength · exp(−days/stability)``, floored.

    Unparseable ``last_access`` fails open (no decay) — a note must never
    become unreachable because of a corrupt timestamp.
    """
    strength = float(dyn.get("strength", 1.0))
    last = _parse_dt(dyn.get("last_access"))
    if last is None:
        return max(EFF_FLOOR, min(strength, STRENGTH_CAP))
    days = max(0.0, (now - last).total_seconds() / 86400.0)
    stability = max(1e-6, float(dyn.get("stability", STABILITY_INIT)))
    return max(EFF_FLOOR, strength * math.exp(-days / stability))


def potentiate(dyn: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Hebbian reinforcement on access; returns a NEW dict.

    Deviations from mempalace's +0.05/+0.1 additive constants are deliberate:
    those were tuned for edge co-occurrence, not note access. A personal
    vault sees few accesses, so strength moves in ~20 touches and stability
    grows multiplicatively (SM-2-style spaced repetition), gated on ≥1 h
    spacing (Cepeda effect) exactly like mempalace.
    """
    last = _parse_dt(dyn.get("last_access"))
    hours = ((now - last).total_seconds() / 3600.0) if last else SPACING_HOURS
    stability = float(dyn.get("stability", STABILITY_INIT))
    if hours >= SPACING_HOURS:
        stability = min(STABILITY_CAP, stability * STABILITY_GROWTH)
    return {
        "strength": min(STRENGTH_CAP,
                        float(dyn.get("strength", 1.0)) + STRENGTH_STEP),
        "stability": stability,
        "access_count": int(dyn.get("access_count", 0)) + 1,
        "last_access": now.isoformat(),
    }


def decayed_ema(ema: float, last_hit: str | None, today: date) -> float:
    """Zone EMA decayed lazily by ``0.9^days`` since it was last bumped."""
    if not last_hit:
        return float(ema)
    try:
        days = max(0, (today - date.fromisoformat(str(last_hit))).days)
    except ValueError:
        return float(ema)
    return float(ema) * (ZONE_EMA_DECAY ** days)


# -- note parsing -------------------------------------------------------------

def path_key(rel: str) -> str:
    """Index key of a file whose stem is taken by a newer same-stem file:
    its vault-relative path without ``.md`` (never equal to a bare stem)."""
    stem = rel[:-3] if rel.lower().endswith(".md") else rel
    return stem if "/" in stem else f"./{stem}"


def _note_entry(path: Path, rel: str) -> dict[str, Any] | None:
    """Parse one note file into an index entry (module-level for testability)."""
    try:
        raw = path.read_bytes()
        st = path.stat()
    except OSError:
        return None
    return _entry_from_bytes(raw, rel, st.st_mtime, st.st_size)


def _entry_from_bytes(raw: bytes, rel: str, mtime: float,
                      size: int) -> dict[str, Any]:
    """The index entry of one note document, wherever its bytes are kept
    (a vault file or a row of :class:`birkin_mnemosyne.store.SqliteStore`)."""
    text = scoring_text(raw)
    provenance = provenance_text(raw)
    meta, body = frontmatter.parse(text)
    try:
        labels = read_labels(raw)
    except LabelError:
        # Malformed label metadata must never break unfiltered recall nor
        # count as a matching label: the note is indexed with no labels.
        labels = ()
    title = str(meta.get("title") or Path(rel).stem)
    raw_tags = meta.get("tags")
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
    try:
        confidence = float(meta.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    terms: dict[str, int] = {}
    for tok in tokenize(" ".join([title, " ".join(tags), body])):
        terms[tok] = terms.get(tok, 0) + 1
    rel = rel.replace("\\", "/")
    zone = rel.rsplit("/", 1)[0] if "/" in rel else ""
    summary = ""
    for line in body.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            summary = line[:120]
            break
    superseded_by, superseded_at = supersession.state_from_meta(meta)
    return {
        "title": title, "rel": rel, "zone": zone,
        "type": str(meta.get("type", "topic")),
        "tags": tags, "labels": list(labels or ()),
        "links": sorted(set(WIKILINK_RE.findall(text))),
        "auto_links": auto_link_targets(provenance),
        "created": str(meta.get("created", "")),
        "updated": str(meta.get("updated", "")),
        "confidence": confidence,
        "polarity": str(meta.get("polarity") or "positive"),
        "expires_at": (str(meta["expires_at"])
                       if meta.get("expires_at") else None),
        "summary": summary,
        "superseded_by": superseded_by,
        "superseded_at": superseded_at,
        "mtime": mtime, "size": size,
        "doclen": _doc_length(terms), "terms": terms,
    }


def _doc_length(terms: dict[str, int]) -> int:
    """BM25 document length. Single Han/kana characters are left out: they
    repeat what the CJK bigrams already count, and letting them in inflates
    the average length every note is normalised against."""
    return sum(tf for t, tf in terms.items()
               if len(t) > 1 or _script(t) != "cjk")


def _label_ok(stored: Iterable[str] | None, wanted: frozenset[str]) -> bool:
    """True when an entry's stored labels carry every wanted label.

    ``_note_entry`` already stores malformed on-disk labels as no labels, and
    a stored value that fails normalization (e.g. from a hand-edited cache)
    is treated the same way: it can never count as a match. An empty
    ``wanted`` accepts every note, so callers with no filter are never
    re-ranked."""
    if not wanted:
        return True
    try:
        have = frozenset(normalize_labels(stored or ()))
    except LabelError:
        return False
    return have.issuperset(wanted)


def _encode_index(notes: dict[str, dict[str, Any]]) -> bytes:
    """The index cache: compact UTF-8 JSON, DEFLATE-compressed (zlib level 1).
    Measured at 10k notes: 15.8 MB of plain JSON becomes 3.3 MB; a
    delta+varint posting format reached 5.5 MB with slower saves and loads."""
    raw = json.dumps({"version": INDEX_VERSION, "notes": notes},
                     separators=(",", ":"), ensure_ascii=False)
    return zlib.compress(raw.encode("utf-8"), 1)


def _decode_index(blob: bytes) -> dict[str, dict[str, Any]]:
    data = json.loads(zlib.decompress(blob))
    if data.get("version") != INDEX_VERSION:
        return {}
    notes = data.get("notes")
    return notes if isinstance(notes, dict) else {}


def _shared_ranks(ranking: list[tuple[str, float]]) -> dict[str, int]:
    """1-based ranks of a best-first (slug, score) list; equal scores share
    the rank of the first of them, so identical notes stay tied after fusion
    (decay and zone priority then decide between them)."""
    ranks: dict[str, int] = {}
    prev: float | None = None
    rank = 0
    for i, (s, score) in enumerate(ranking, 1):
        if score != prev:
            rank, prev = i, score
        ranks[s] = rank
    return ranks


def _rrf(rankings: list[list[tuple[str, float]]], k: float | None = None,
         weights: list[float] | None = None) -> dict[str, float]:
    """Reciprocal-rank fusion of best-first (slug, score) lists; ``weights``
    scales each list's vote (default 1 each)."""
    k = RRF_K if k is None else k
    fused: dict[str, float] = {}
    for ranking, weight in zip(rankings, weights or [1.0] * len(rankings)):
        for s, rank in _shared_ranks(ranking).items():
            fused[s] = fused.get(s, 0.0) + weight / (k + rank)
    return fused


def _mostly_cjk(text: str) -> bool:
    """True when at least half of the query's letters are Han or kana."""
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and 2 * sum(
        1 for c in letters if _CJK_CHAR.match(c)) >= len(letters)


def _entry_expired(entry: dict[str, Any], today: date) -> bool:
    raw = entry.get("expires_at")
    if not raw:
        return False
    try:
        return date.fromisoformat(str(raw)) < today
    except ValueError:
        return False


def _entry_matches_date_bounds(
        entry: dict[str, Any], *,
        created_after: date | None, created_before: date | None,
        updated_after: date | None, updated_before: date | None) -> bool:
    """True when every requested inclusive date bound holds for one entry.

    Missing or malformed metadata never satisfies a requested bound. With
    no bound at all every entry passes without parsing its dates, so the
    default search does no extra work and cannot change its ranking."""
    if (created_after is None and created_before is None
            and updated_after is None and updated_before is None):
        return True
    created = note_utc_date(entry.get("created"))
    updated = note_utc_date(entry.get("updated"))
    if (created_after is not None
            and (created is None or created < created_after)):
        return False
    if (created_before is not None
            and (created is None or created > created_before)):
        return False
    if (updated_after is not None
            and (updated is None or updated < updated_after)):
        return False
    if (updated_before is not None
            and (updated is None or updated > updated_before)):
        return False
    return True


def _entry_in_scope(entry: dict[str, Any], *, zone: str | None,
                    include_archive: bool, expiry_today: date) -> bool:
    """Same visibility scope as :meth:`Mnemosyne.search` for one entry:
    expiry, archive scope/``include_archive`` and the optional zone filter."""
    if _entry_expired(entry, expiry_today):
        return False
    if zone is None:
        return not archived_zone(entry["zone"]) or include_archive
    try:
        normalized = normalize_zone(zone, allow_archive=True)
    except ValueError:
        normalized = None
    if normalized == ARCHIVE_ZONE:
        return archived_zone(entry["zone"])
    if normalized is None:
        return entry["zone"] == zone
    return entry["zone"] in {zone, normalized}


# -- engine -------------------------------------------------------------------

_live_instances: weakref.WeakSet[Mnemosyne] = weakref.WeakSet()


EXIT_LOCK_TIMEOUT = 1.0   # s an exit flush waits for an engine lock


def _flush_live_instances() -> None:
    """atexit hook: write every dirty instance's coalesced index; never
    raises and never hangs. Clean instances are skipped without touching
    their lock; a dirty one whose lock stays busy for ``EXIT_LOCK_TIMEOUT``
    (e.g. a daemon thread died holding it) is skipped, because the index is
    a cache that ``refresh()`` rebuilds from the note files."""
    for eng in list(_live_instances):
        try:
            if not eng._index_dirty:
                continue
            if not eng._lock.acquire(timeout=EXIT_LOCK_TIMEOUT):
                continue
            try:
                eng.flush()
            finally:
                eng._lock.release()
        except Exception:   # interpreter exit must stay quiet
            pass


atexit.register(_flush_live_instances)


class Mnemosyne:
    """Index + dynamics over one vault directory. Thread-safe via one RLock.

    Sidecar persistence is best-effort: the index is a rebuildable cache and
    dynamics are advisory telemetry, so a failed flush must never break a
    memory read/write (it self-heals on the next refresh). Single-note index
    changes are saved at most every ``INDEX_SAVE_INTERVAL`` seconds; a dirty
    index is written by the next save, ``flush()``, or at interpreter exit,
    and after a crash ``refresh()`` rebuilds the missing entries from files.
    """

    def __init__(self, vault: Path, semantic: bool | None = None):
        """``semantic``: None = the core ranking, unless
        ``MNEMOSYNE_SEMANTIC=1`` asks for the optional semantic mode; True =
        request it (warns and stays on the core when it is unavailable);
        False = core only."""
        self.vault = Path(vault)
        self._semantic_mode = semantic
        self._sem: SemanticIndex | Literal[False] | None = None
        self._lock = threading.RLock()
        self._notes: dict[str, dict[str, Any]] | None = None
        self._aliases: dict[str, str] | None = None   # slug(stem) -> stem, lazy
        self._dyn: dict[str, Any] | None = None
        self._postings: dict[str, dict[str, int]] = {}
        self._total_doclen: int = 0
        self._doc_count: int = 0
        self._avgdl = 0.0
        self._scanned_at: float | None = None   # _clock() of the last vault scan
        self._defer_depth = 0         # >0: index saves are batched
        self._index_dirty = False     # index changed since the last save
        self._last_index_save: float | None = None   # _clock() of that save
        _live_instances.add(self)

    # -- persistence --------------------------------------------------------

    @property
    def _index_path(self) -> Path:
        return self.vault / INDEX_FILE

    @property
    def _dyn_path(self) -> Path:
        return self.vault / DYNAMICS_FILE

    def _load(self) -> None:
        try:
            notes = _decode_index(self._index_path.read_bytes())
        except (OSError, ValueError, zlib.error, AttributeError):
            notes = {}   # missing, older or corrupt cache: refresh() rebuilds it
        self._notes = notes
        self._aliases = None
        self._postings = {}
        for s, e in notes.items():
            self._add_postings(s, e.get("terms") or {})
        self._recompute_avgdl()

        self._load_dynamics()

    def _load_dynamics(self, quarantine: bool = False) -> None:
        """(Re)read the dynamics file into ``self._dyn``.

        A missing or unreadable file is a clean start. A file that is not
        valid UTF-8 JSON of the expected shape is never silently replaced:
        with ``quarantine`` (callers about to write, under the vault lock) it
        is first renamed to ``.corrupt-<UTC timestamp>``; read-only loads just
        warn and leave the file for the next writer to preserve.
        """
        dyn: dict[str, Any] = {"notes": {}, "zones": {}}
        try:
            raw = json.loads(self._dyn_path.read_text(encoding="utf-8"))
        except OSError:
            raw = {}   # absent or unreadable: nothing to preserve
        except ValueError:   # JSONDecodeError and UnicodeDecodeError
            raw = None
        if isinstance(raw, dict) and all(
                isinstance(raw.get(k, {}), dict) for k in dyn):
            for k in dyn:
                dyn[k] = raw.get(k, {})
        elif quarantine:
            self._quarantine_dynamics()
        else:
            log.warning("ignoring corrupt dynamics file %s", self._dyn_path)
        self._dyn = dyn

    def _quarantine_dynamics(self) -> None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        target = self._dyn_path.with_name(f"{DYNAMICS_FILE}.corrupt-{stamp}")
        n = 0
        while target.exists():   # same-microsecond collision: stay unique
            n += 1
            target = target.with_name(f"{DYNAMICS_FILE}.corrupt-{stamp}-{n}")
        try:
            os.replace(self._dyn_path, target)
        except OSError as exc:
            log.warning("corrupt dynamics file %s could not be backed up: %s",
                        self._dyn_path, exc)
            return
        log.warning("corrupt dynamics file moved to %s; starting fresh", target)

    @contextlib.contextmanager
    def _dynamics_txn(self) -> Iterator[None]:
        """Vault lock (before the engine lock, as everywhere) around a
        read-modify-write of the dynamics file. Other processes may have
        written since we loaded, so re-read inside the lock; the caller then
        applies only its own change to that fresh state."""
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(VaultLock(self.vault).hold())
            except OSError:
                pass   # e.g. read-only vault: stay best-effort, never fail a read
            with self._lock:
                self._load_dynamics(quarantine=True)
                yield

    @contextlib.contextmanager
    def deferred_save(self) -> Iterator[None]:
        """Batch index persistence: saves requested inside the block are
        coalesced into one save on exit (also when the block raises)."""
        with self._lock:
            self._defer_depth += 1
        try:
            yield
        finally:
            with self._lock:
                self._defer_depth -= 1
                if self._defer_depth == 0 and self._index_dirty:
                    self._save_index()

    def _save_index(self) -> None:
        if self._defer_depth:
            self._index_dirty = True
            return
        self._last_index_save = _clock()
        try:
            atomic_write_bytes(self._index_path, _encode_index(self._notes or {}))
            (self.vault / LEGACY_INDEX_FILE).unlink(missing_ok=True)
            self._index_dirty = False
        except OSError:
            pass   # cache flush is best-effort; rebuilt on next load

    def _index_changed(self) -> None:
        """A single note changed: save now only if the last save is at least
        ``INDEX_SAVE_INTERVAL`` old, otherwise leave the index dirty. Caller
        holds the lock."""
        last = self._last_index_save
        if (not self._defer_depth and last is not None
                and _clock() - last < INDEX_SAVE_INTERVAL):
            self._index_dirty = True
            return
        self._save_index()

    def flush(self) -> None:
        """Write the index now if a coalesced change has not been saved yet."""
        with self._lock:
            if self._index_dirty:
                self._save_index()

    def _save_dynamics(self) -> None:
        try:
            atomic_write(self._dyn_path,
                         json.dumps(self._dyn, separators=(",", ":")))
        except OSError:
            pass   # losing one access event beats failing the user's turn

    # -- postings maintenance ------------------------------------------------

    def _add_postings(self, s: str, terms: dict[str, int]) -> None:
        for t, tf in terms.items():
            self._postings.setdefault(t, {})[s] = tf

    def _drop_postings(self, s: str) -> None:
        entry = (self._notes or {}).get(s)
        for t in (entry or {}).get("terms", {}):
            post = self._postings.get(t)
            if post:
                post.pop(s, None)
                if not post:
                    del self._postings[t]

    def _recompute_avgdl(self) -> None:
        notes = self._notes or {}
        self._total_doclen = sum(e.get("doclen", 0) for e in notes.values())
        self._doc_count = len(notes)
        self._avgdl = self._total_doclen / self._doc_count if self._doc_count else 0.0

    def _adjust_doclen(self, old_length: int, new_length: int,
                       count_delta: int) -> None:
        """Maintain exact integer totals after a successful index mutation.

        Load reconstructs totals from entries; the persisted cache is unchanged.
        Rezone changes no length and failed parsing changes no totals.
        """
        self._total_doclen += new_length - old_length
        self._doc_count += count_delta
        self._avgdl = self._total_doclen / self._doc_count if self._doc_count else 0.0

    # -- scanning / refreshing ------------------------------------------------

    def _scan(self) -> dict[str, tuple[str, float, int]]:
        """slug -> (rel, mtime, size) for every .md under the vault.

        Walks nested zone folders recursively, pruning hidden and
        dependency-cache entries (``hidden_or_cache``) at every depth and
        never following symlinks/reparse points. ``rel`` is the full POSIX
        path relative to the vault (``projects/active/note.md``). For duplicate
        stems, the newest file keeps the bare stem; every other file uses
        its path key. Ties select the lexicographically smallest relative
        path for the bare stem, with a warning describing both keys.
        Archives stay discoverable here; query-time filters decide visibility."""
        out: dict[str, tuple[str, float, int]] = {}
        by_stem: dict[str, list[tuple[str, float, int]]] = {}
        stack = [("", str(self.vault))]
        while stack:
            prefix, dirpath = stack.pop()
            try:
                entries = list(os.scandir(dirpath))
            except OSError:
                continue
            for e in entries:
                if hidden_or_cache(e.name):
                    continue
                try:
                    if os.name == "nt" and (
                        e.stat(follow_symlinks=False).st_file_attributes
                        & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    ):
                        continue
                    is_dir = e.is_dir(follow_symlinks=False)
                    is_file = e.is_file(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    stack.append((f"{prefix}/{e.name}" if prefix else e.name,
                                  e.path))
                    continue
                if not is_file or not e.name.lower().endswith(".md"):
                    continue
                rel = f"{prefix}/{e.name}" if prefix else e.name
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                by_stem.setdefault(e.name[:-3], []).append(
                    (rel, st.st_mtime, st.st_size))
        for s, files in by_stem.items():
            # The newest file keeps the bare stem; all others use path keys.
            files.sort(key=lambda f: (-f[1], f[0]))
            out[s] = files[0]
            for other in files[1:]:
                log.warning("duplicate slug %r: %r keeps the stem; %r is "
                            "indexed as %r", s, files[0][0], other[0],
                            path_key(other[0]))
                out[path_key(other[0])] = other
        return out

    def refresh(self) -> None:
        """Bring the index up to date by stat fingerprints; re-parse only
        changed files. Always scans: call it to see a note edited outside
        the library (e.g. in Obsidian) at once. ``search`` alone scans at
        most once per ``SCAN_TTL`` seconds, because the stat pass is most of
        a search at 10k notes (about 37 of 43 ms)."""
        with self._lock:
            if self._notes is None:
                self._load()
            assert self._notes is not None
            scan = self._scan()
            self._scanned_at = _clock()
            changed = False
            for s in [s for s in self._notes if s not in scan]:
                self._adjust_doclen(self._notes[s].get("doclen", 0), 0, -1)
                self._drop_postings(s)
                del self._notes[s]
                changed = True
            for s, (rel, mtime, size) in scan.items():
                e = self._notes.get(s)
                if (e and e.get("rel") == rel and e.get("mtime") == mtime
                        and e.get("size") == size):
                    continue
                entry = _note_entry(self.vault / rel, rel)
                if entry is None:
                    continue
                if e:
                    self._drop_postings(s)
                self._adjust_doclen(
                    e.get("doclen", 0) if e else 0, entry["doclen"], int(e is None))
                self._notes[s] = entry
                self._add_postings(s, entry["terms"])
                changed = True
            if changed:
                self._aliases = None
                self._save_index()

    def rebuild(self) -> dict[str, int]:
        """Discard the cache, rescan everything, return stats."""
        with self._lock:
            if self._dyn is None:
                self._load_dynamics()   # skip parsing the index we discard
            self._notes = {}
            self._aliases = None
            self._postings = {}
            self._total_doclen = self._doc_count = 0
            self._avgdl = 0.0
            self.refresh()
            return self.stats()

    def note_written(self, path: Path) -> None:
        """Targeted index update after the caller wrote one note file."""
        with self._lock:
            if self._notes is None:
                self._load()
            assert self._notes is not None
            try:
                rel = path.relative_to(self.vault).as_posix()
            except ValueError:
                return
            entry = _note_entry(path, rel)
            if entry is None:
                return
            s = path.stem
            old = self._notes.get(s)
            if old is not None and old["rel"] != rel:
                # A newer same-stem write re-keys both files.
                newer = entry["mtime"] > old["mtime"]
                tie = entry["mtime"] == old["mtime"] and rel < old["rel"]
                if newer or tie:
                    self.refresh()
                    return
                s = path_key(rel)
                old = self._notes.get(s)
            self._drop_postings(s)
            self._adjust_doclen(
                old.get("doclen", 0) if old else 0, entry["doclen"],
                int(old is None))
            self._notes[s] = entry
            self._aliases = None
            self._add_postings(s, entry["terms"])
            self._index_changed()

    # -- accessors -------------------------------------------------------------

    def entries(self) -> dict[str, dict[str, Any]]:
        """A snapshot copy of all index entries. Callers iterate this while
        other threads may refresh/rezone, so never hand out the live dict
        (entry dicts themselves are replaced, not mutated, on update)."""
        with self._lock:
            self.refresh()
            return dict(self._notes or {})

    def _alias_map(self) -> dict[str, str]:
        """slug(stem) -> stem for every note whose file stem is not already
        its own slug (hand-made ``My Note.md``, decomposed Unicode names).
        Collisions keep the newest file, like duplicate stems in ``_scan``.
        Built lazily; every index mutation resets it. Caller holds the lock."""
        if self._aliases is None:
            newest: dict[str, tuple[float, str]] = {}
            for stem, e in (self._notes or {}).items():
                a = slug(stem)
                cur = newest.get(a)
                if a != stem and (cur is None or e.get("mtime", 0.0) > cur[0]):
                    newest[a] = (e.get("mtime", 0.0), stem)
            self._aliases = {a: stem for a, (_, stem) in newest.items()}
        return self._aliases

    def _key(self, title_or_slug: str) -> str | None:
        """Index key for a key, title or slug. Caller holds the lock."""
        notes = self._notes or {}
        if title_or_slug in notes:
            return title_or_slug
        s = slug(title_or_slug)
        if s in notes:
            return s
        return self._alias_map().get(s)

    def key_for(self, title_or_slug: str) -> str | None:
        """The current stem or path key of the named note, or None.

        An exact key wins, then the title's slug, then a normalized key alias."""
        with self._lock:
            self.refresh()
            return self._key(title_or_slug)

    def key_for_path(self, path: Path) -> str | None:
        """Resolve an actual vault file after a write or move changes its key."""
        try:
            rel = path.relative_to(self.vault).as_posix()
        except ValueError:
            return None
        with self._lock:
            self.refresh()
            return next((key for key, entry in (self._notes or {}).items()
                         if entry["rel"] == rel), None)

    def note_meta(self, s: str) -> dict[str, Any] | None:
        with self._lock:
            self.refresh()
            k = self._key(s)
            e = (self._notes or {}).get(k) if k is not None else None
            return dict(e) if e else None

    def resolve_rel(self, s: str) -> str | None:
        with self._lock:
            self.refresh()
            k = self._key(s)
            e = (self._notes or {}).get(k) if k is not None else None
            return e["rel"] if e else None

    def dynamics_of(self, s: str) -> dict[str, Any]:
        with self._lock:
            if self._dyn is None:
                self._load()
            assert self._dyn is not None
            dyn = self._dyn["notes"].get(s)
            if dyn:
                return dict(dyn)
            e = (self._notes or {}).get(s) or {}
            return default_dynamics(e.get("created") or None)

    def set_dynamics(self, s: str, dyn: dict[str, Any]) -> None:
        """Overwrite one note's dynamics (maintenance/test seam)."""
        with self._dynamics_txn():
            assert self._dyn is not None
            self._dyn["notes"][s] = dict(dyn)
            self._save_dynamics()

    def effective_of(self, s: str, now: datetime | None = None) -> float:
        now = now or datetime.now(timezone.utc)
        return effective_strength(self.dynamics_of(s), now)

    # -- dynamics recording ------------------------------------------------------

    def record_access(self, s: str, now: datetime | None = None) -> None:
        """Potentiate a note + bump its zone EMA. Unknown slugs are a no-op."""
        now = now or datetime.now(timezone.utc)
        with self._dynamics_txn():
            if self._notes is None:
                self._load()
            assert self._notes is not None
            e = self._notes.get(s)
            if e is None:
                self.refresh()
                e = self._notes.get(s)
                if e is None:
                    return
            assert self._dyn is not None
            self._dyn["notes"][s] = potentiate(self.dynamics_of(s), now)
            z = e["zone"]
            zs = self._dyn["zones"].get(z) or {}
            today = now.date()
            ema = decayed_ema(float(zs.get("ema", 0.0)),
                              zs.get("last_hit"), today) + 1.0
            self._dyn["zones"][z] = {"ema": ema,
                                     "last_hit": today.isoformat()}
            self._save_dynamics()

    def zone_priorities(self, today: date | None = None) -> dict[str, float]:
        """Normalized [0,1] priority per zone present in the vault."""
        # Default matches every caller (UTC-derived), so an argless call can't
        # silently diverge from the rest of the dynamics system.
        today = today or datetime.now(timezone.utc).date()
        with self._lock:
            if self._notes is None:
                self._load()
            assert self._notes is not None and self._dyn is not None
            zones = {e["zone"] for e in self._notes.values()}
            raw: dict[str, float] = {}
            for z in zones:
                zs = self._dyn["zones"].get(z) or {}
                raw[z] = decayed_ema(float(zs.get("ema", 0.0)),
                                     zs.get("last_hit"), today)
            mx = max(raw.values(), default=0.0)
            return {z: (v / mx if mx > 0 else 0.0) for z, v in raw.items()}

    # -- retrieval ------------------------------------------------------------

    def _semantic_index(self) -> SemanticIndex | None:
        """The SemanticIndex, or None when disabled/unavailable (decided once)."""
        if self._sem is None:
            from . import semantic

            want = self._semantic_mode
            if want is None:           # opt-in: the default is the core ranking
                want = bool(semantic.enabled_by_env())
            if not want:
                self._sem = False
            elif not semantic.available():
                log.warning("semantic search requested but the [semantic] "
                            "extra is not installed; using BM25 only")
                self._sem = False
            else:
                self._sem = semantic.SemanticIndex(self.vault)
        return self._sem or None

    def _semantic_ranking(
            self, query: str, wanted: frozenset[str] | None = None, *,
            created_after: date | None = None,
            created_before: date | None = None,
            updated_after: date | None = None,
            updated_before: date | None = None,
            zone: str | None = None,
            include_archive: bool = False,
            include_superseded: bool = False,
    ) -> list[tuple[str, float]]:
        """Top ``FUSE_DEPTH`` semantic candidates that satisfy the same
        eligibility/visibility rules as the lexical arm, applied BEFORE the
        semantic cut: labels, inclusive date bounds, archive/expiry scope, the
        optional zone filter and superseded exclusion unless
        ``include_superseded`` is set. The vector cache is retained in full and
        the engine ranks every indexed note so a hidden or filtered-out note
        can never consume one of the ``FUSE_DEPTH`` semantic slots."""
        sem = self._semantic_index()
        if sem is None:
            return []
        try:
            entries = self.entries()
            sem.sync(entries)
            expiry_today = date.today()
            date_filters = (
                created_after is not None or created_before is not None
                or updated_after is not None or updated_before is not None)

            def allowed(s: str) -> bool:
                entry = entries.get(s)
                if entry is None:
                    return False
                if wanted and not _label_ok(entry.get("labels"), wanted):
                    return False
                if date_filters and not _entry_matches_date_bounds(
                        entry, created_after=created_after,
                        created_before=created_before,
                        updated_after=updated_after,
                        updated_before=updated_before):
                    return False
                if (not include_superseded
                        and supersession.is_superseded(entry)):
                    return False
                return _entry_in_scope(
                    entry, zone=zone, include_archive=include_archive,
                    expiry_today=expiry_today)

            ranked: list[tuple[str, float]] = sem.search(query, len(entries))
            return [(s, score) for s, score in ranked
                    if allowed(s)][:FUSE_DEPTH]
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            # model download/load or encoding failed: keep serving BM25
            log.warning("semantic search disabled for this session: %s", exc)
            self._sem = False
            return []

    def _covering(self, query: str, terms: list[str],
                  bm_list: list[tuple[str, float]]) -> list[str]:
        """Notes of the lexical leg that match every original unit of the
        query, best first. Stems, and the single characters of a longer
        Han/kana run, are derived from other units, so they do not count; a
        Han/kana character that stands alone in the query does."""
        norm = unicodedata.normalize("NFKC", query).casefold()
        alone = {cjk for cjk, _, _ in _RUN_RE.findall(norm) if len(cjk) == 1}
        posts = [self._postings.get(t, {}) for t in set(terms)
                 if not t.endswith(STEM_MARK)
                 and (len(t) > 1 or _script(t) != "cjk" or t in alone)]
        if not posts:
            return []
        return [s for s, _ in bm_list if all(s in post for post in posts)]

    def search(self, query: str, limit: int = 8, zone: str | None = None,
               include_archive: bool = False,
               now: datetime | None = None,
               expansions: Mapping[str, Any] | None = None,
               labels: Iterable[str] | None = None,
               temporal: bool = False,
               time_anchor: date | datetime | str | None = None,
               created_after: str | None = None,
               created_before: str | None = None,
               updated_after: str | None = None,
               updated_before: str | None = None,
               include_superseded: bool = False,
               graph: bool = False
               ) -> list[dict[str, Any]]:
        """BM25 × (1 + W_DYN·eff/cap + W_ZONE·zone priority), index-only.

        ``expansions`` widens the query at search time without touching the
        index: a caller that can paraphrase (the host model) passes
        ``{"synonyms": [...], "keywords": [...], "related": [...],
        "note_line": "..."}`` and each added term scores as BM25 scaled by its
        tier's ``EXPANSION_WEIGHTS``, below the query's own words. A note that
        holds every original unit of the query stays ahead of the notes only
        an expansion found. ``None`` ranks exactly as before.

        With the semantic leg active, the score is a reciprocal-rank fusion
        of two rankings (top ``FUSE_DEPTH`` of each): the lexical one above,
        boosts included, and the semantic one weighted by ``SEM_WEIGHT``
        (``SEM_WEIGHT_CJK`` for queries written mostly in Han/kana). Notes
        that contain every original unit of the query keep their lexical
        order ahead of everything else, so an exact keyword lookup returns
        what the core returns.

        The vault is re-scanned for outside edits at most once per
        ``SCAN_TTL`` seconds; notes written through the library are indexed
        by ``note_written`` and never wait. ``refresh()`` forces a scan.

        ``labels`` further restricts candidate eligibility to notes whose
        stored labels hold every requested label (AND), applied before any
        candidate cut. The request is normalised exactly like stored labels;
        a malformed request raises :class:`LabelError` before any lookup and
        never broadens into an unfiltered search. ``None`` or an empty
        request leaves scoring and ordering untouched.

        ``created_after`` / ``created_before`` / ``updated_after`` /
        ``updated_before`` are optional inclusive bounds (``YYYY-MM-DD``)
        on the UTC calendar date of the note's ``created`` / ``updated``
        metadata. They are eligibility filters (AND with labels, zone,
        archive and expiry), applied before any candidate cut; a note whose
        relevant date field is missing or malformed never matches a requested
        bound. A non-string or malformed bound raises ``ValueError`` before
        any index refresh or lookup, and no bound leaves scores and ordering
        exactly as before. Bounds alone do not activate the temporal arm and
        never change how eligible notes are scored or tied. Labels, date
        bounds and visibility (archive scope/``include_archive``, expiry and
        the zone filter) are applied to lexical, semantic and temporal
        candidates BEFORE each leg's candidate cut, including the semantic
        engine's top ``FUSE_DEPTH`` slice, so hidden notes can never consume a
        slot and hide a visible result.

        ``temporal=True`` opts into a deterministic temporal retrieval arm,
        fused as another RRF leg (``TEMPORAL_WEIGHT``) beside the lexical and
        optional semantic legs. A small set of English/Italian expressions in
        ``query`` relative to ``time_anchor`` (date, datetime or ISO string;
        default: UTC date of ``now``) defines an inclusive window, e.g.
        ``today``/``oggi``, ``yesterday``/``ieri``, ``this week``/``questa
        settimana``, ``last week``/``settimana scorsa``, ``last N days``/
        ``ultimi N giorni`` (N in 1..365), ``this month``/``questo mese``,
        ``last month``/``mese scorso`` and an embedded ISO ``YYYY-MM-DD``.
        Only active, visible and eligible notes whose ``created`` or
        ``updated`` UTC date falls in the window form the temporal leg, ranked
        by the newest such event date (ties by key, capped at ``FUSE_DEPTH``).
        Notes that hold every original query unit keep their lexical order
        pinned ahead of temporal-only or semantic-only hits. With
        ``temporal=False``, with no detected window, or with no candidate the
        temporal vote never changes scores or ordering. When a window is
        detected, every hit also carries ``temporal_rank`` (1-based int or None),
        ``temporal_date`` (ISO date or None) and ``temporal_window``
        ({``start``, ``end``}); when inactive those fields are absent. An
        invalid ``temporal`` (not a ``bool``) or ``time_anchor`` raises
        ``ValueError`` before any refresh. A recognised phrase whose calendar
        arithmetic leaves ``0001-01-01..9999-12-31`` for the anchor raises
        ``ValueError`` before any refresh/lookup (never an ``OverflowError``,
        wrapped date or silent drop). This is phrase recognition, not
        natural-language understanding: no unlisted wording invents a window.

        Notes whose frontmatter declares a valid ``superseded_by`` path are
        historical state: ordinary recall excludes them, and
        ``include_superseded=True`` returns them tagged with ``status``,
        ``superseded_by`` and ``superseded_at``. Superseded notes are excluded
        from the lexical, semantic and temporal legs before every candidate
        cut, like the other visibility and eligibility rules; active hits keep
        their existing payload. Scores are computed over the full corpus as
        before.

        ``graph=True`` adds the deterministic wiki-link expansion arm (see
        :mod:`birkin_mnemosyne.graph_retrieval`): the top lexical seeds are
        followed through outgoing and incoming links of active, visible,
        eligible notes up to two hops, manual links weigh 1.0 and links
        marked auto-generated by dense curation 0.25. The graph ranking is
        fused by reciprocal rank fusion with weight ``GRAPH_WEIGHT`` (0.5)
        beside the lexical arm (1.0), the optional semantic arm and the
        optional temporal arm; a graph-only hit therefore has a positive RRF
        score rather than zero. Notes holding every original unit of the query
        stay first, in lexical order. No lexical seed (or no reached neighbour)
        means the graph arm contributes nothing. With ``graph=False`` (the
        default) scores, order and payloads are exactly unchanged. With graph
        requested each hit carries ``retrieval`` with ``lexical_rank``,
        ``graph_rank``, ``graph_score``, ``graph_hops`` and ``graph_from``.
        The graph never bypasses zone/archive, expiry, label eligibility, date
        bounds or the default supersession exclusion; with
        ``include_superseded=True`` superseded notes may also seed and be
        reached as graph neighbours (still carrying their status fields). It
        never writes to the vault.
        """
        # A malformed label request is rejected before refresh or any other
        # index/cache lookup, so a refused search has no side effects; an
        # empty request normalises to no restriction and leaves ranking
        # untouched.
        temporal = validate_temporal_flag(temporal)
        if type(graph) is not bool:
            raise ValueError("graph must be a boolean")
        anchor_given = parse_time_anchor(time_anchor)
        created_after_date = parse_date_filter(created_after, "created_after")
        created_before_date = parse_date_filter(created_before, "created_before")
        updated_after_date = parse_date_filter(updated_after, "updated_after")
        updated_before_date = parse_date_filter(updated_before, "updated_before")
        date_filters = bool(
            created_after_date is not None or created_before_date is not None
            or updated_after_date is not None or updated_before_date is not None)
        wanted = (frozenset(normalize_labels(labels))
                  if labels is not None else None)
        now = now or datetime.now(timezone.utc)
        # A window whose calendar arithmetic leaves dates 0001-01-01..9999-12-31
        # raises ValueError here, before any refresh or lookup side effect.
        window: TemporalWindow | None = (
            detect_temporal_window(query, anchor_date(anchor_given, now))
            if temporal else None)
        temporal_active = window is not None
        with self._lock:
            if (self._notes is None or self._scanned_at is None
                    or _clock() - self._scanned_at >= SCAN_TTL):
                self.refresh()
        terms = tokenize(query)
        added = expansion_weights(expansions, terms) if expansions else {}
        sem_ranked = []
        if query.strip():
            # Retain the full vector cache, then apply labels, date bounds and
            # the archive/expiry/zone visibility scope before the semantic cut.
            semantic = self._semantic_ranking
            if getattr(semantic, "__func__", None) is Mnemosyne._semantic_ranking:
                sem_ranked = semantic(
                    query, wanted,
                    created_after=created_after_date,
                    created_before=created_before_date,
                    updated_after=updated_after_date,
                    updated_before=updated_before_date,
                    zone=zone, include_archive=include_archive,
                    include_superseded=include_superseded)
            else:
                # A test or host may replace this private seam with a legacy
                # one-argument callable; its returned ranking is still cut and
                # filtered by the current snapshot below.
                sem_ranked = semantic(query)
        with self._lock:
            notes = self._notes or {}
            if not notes or not (terms or sem_ranked or temporal_active):
                return []

            def eligible(s: str) -> bool:
                """Candidate eligibility: every wanted label must resolve and
                every requested date bound must hold (missing/malformed dates
                never match a requested bound). With no filter every note
                stays eligible, so scoring and ordering never change."""
                entry = notes[s]
                if wanted and not _label_ok(entry.get("labels"), wanted):
                    return False
                if not date_filters:
                    return True
                return _entry_matches_date_bounds(
                    entry, created_after=created_after_date,
                    created_before=created_before_date,
                    updated_after=updated_after_date,
                    updated_before=updated_before_date)
            doclens = {s: e.get("doclen", 0) for s, e in notes.items()}
            literal = bm25_scores(terms, self._postings, doclens,
                                  self._avgdl, len(notes))
            pri = self.zone_priorities(today=now.date())
            # TTL is a user-facing calendar date -> LOCAL today, matching
            # memory._is_expired (render/list/purge) so no path disagrees.
            expiry_today = date.today()

            def boost(s: str) -> float:
                eff = effective_strength(self.dynamics_of(s), now)
                return (1 + W_DYN * eff / STRENGTH_CAP
                        + W_ZONE * pri.get(notes[s]["zone"], 0.0))

            # Precompute the zone scope once (main's plain-path shape); the
            # per-candidate check stays cheap for the post-cut visibility pass.
            want_zones = {zone}
            archive_scope = False
            if zone is not None:
                try:
                    nz = normalize_zone(zone, allow_archive=True)
                except ValueError:
                    nz = None
                if nz == ARCHIVE_ZONE:
                    archive_scope = True
                elif nz is not None:
                    want_zones.add(nz)

            def visible(s: str) -> bool:
                entry = notes[s]
                if _entry_expired(entry, expiry_today):
                    return False
                if archive_scope:
                    return archived_zone(entry["zone"])
                if zone is not None:
                    return entry["zone"] in want_zones
                return not archived_zone(entry["zone"]) or include_archive

            def included(s: str) -> bool:
                return include_superseded or not supersession.is_superseded(notes[s])

            def searchable(s: str) -> bool:
                """Visible AND eligible: applied before every candidate cut so
                archived, expired, out-of-zone or filtered notes can never
                consume a lexical, semantic or temporal candidate slot."""
                return visible(s) and eligible(s) and included(s)

            # The semantic ranking was cut after applying these filters to its
            # own snapshot; guard the current snapshot too (and keep legacy
            # one-argument test seams in line with the same rules).
            sem_ranked = [(s, v) for s, v in sem_ranked
                          if s in notes and searchable(s)]

            # Temporal leg: active, visible and eligible notes with created or
            # updated UTC date inside the detected inclusive window. Each
            # note's temporal event date is its newest in-window date; newest
            # first, ties by key, capped like every other leg.
            temporal_ranked: list[tuple[str, float]] = []
            temporal_meta: dict[str, tuple[int, str]] = {}
            if temporal_active:
                assert window is not None
                in_window: list[tuple[str, date]] = []
                for s, e in notes.items():
                    if not searchable(s):
                        continue
                    dates = [
                        d for d in (note_utc_date(e.get("created")),
                                    note_utc_date(e.get("updated")))
                        if d is not None and window.start <= d <= window.end]
                    if dates:
                        in_window.append((s, max(dates)))
                in_window.sort(key=lambda sd: (-sd[1].toordinal(), sd[0]))
                for i, (s, d) in enumerate(in_window[:FUSE_DEPTH]):
                    # Strictly decreasing scores give each deterministic
                    # temporal position its own RRF rank (ties already broke
                    # by key in the sort above).
                    temporal_ranked.append((s, -float(i)))
                    temporal_meta[s] = (i + 1, d.isoformat())

            if not (terms or sem_ranked or temporal_ranked):
                return []
            hybrid = bool(sem_ranked or temporal_ranked)

            def graph_allowed(s: str) -> bool:
                # The same pre-cut visibility/eligibility rules as every other
                # leg: labels, date bounds, archive/expiry/zone scope and
                # supersession exclusion unless include_superseded is set.
                return searchable(s)

            def lexical_order(lexical: dict[str, float]
                              ) -> list[tuple[str, float]]:
                # The lexical leg is ranked the way the core ranks (usage and
                # zone boosts included) and nothing multiplies the fused score:
                # reciprocal ranks sit so close together (1/6 vs 1/7) that a
                # boost applied after fusion would reorder them at will. The
                # leg is cut AFTER label eligibility, so a label-restricted
                # search can reach a note the unfiltered top-k cut drops.
                top = sorted(((s, v) for s, v in lexical.items()
                              if searchable(s)),
                             key=lambda kv: kv[1], reverse=True)[:FUSE_DEPTH]
                # equal scores fall back to the newer note, as in the core
                return sorted(((s, v * boost(s)) for s, v in top),
                              key=lambda kv: (kv[1], notes[kv[0]]["updated"]),
                              reverse=True)

            graph_cache: dict[tuple[str, ...], list[GraphHit]] = {}

            def graph_for(bm_list: list[tuple[str, float]]) -> list[GraphHit]:
                if not graph:
                    return []
                key = tuple(s for s, _ in bm_list)
                cached = graph_cache.get(key)
                if cached is None:
                    cached = graph_retrieval.expand_graph(
                        notes, bm_list, resolve=self._key,
                        allowed=graph_allowed,
                        include_superseded=include_superseded)
                    graph_cache[key] = cached
                return cached

            def fuse(lexical: dict[str, float]) -> tuple[
                    dict[str, float], dict[str, int], list[str],
                    list[GraphHit]]:
                """(fused scores, lexical ranks, full-cover notes, graph
                hits) for one lexical scoring."""
                bm_list = lexical_order(lexical)
                graph_hits = graph_for(bm_list)
                graph_list = [(h.slug, h.score) for h in graph_hits]
                rankings = [bm_list]
                weights = [1.0]
                if sem_ranked:
                    rankings.append([(s, v) for s, v in sem_ranked
                                     if s in notes])
                    weights.append(SEM_WEIGHT_CJK if _mostly_cjk(query)
                                   else SEM_WEIGHT)
                if graph_list:
                    rankings.append(graph_list)
                    weights.append(graph_retrieval.GRAPH_WEIGHT)
                if temporal_ranked:
                    rankings.append(temporal_ranked)
                    weights.append(TEMPORAL_WEIGHT)
                fused = _rrf(rankings, weights=weights)
                # notes that hold every original unit of the query stay first,
                # in lexical order; fusion orders everything after them
                covering = self._covering(query, terms, bm_list)
                top_fused = max(fused.values(), default=0.0)
                for i, s in enumerate(covering):
                    fused[s] = top_fused + len(covering) - i
                return fused, _shared_ranks(bm_list), covering, graph_hits

            # Notes that hold every original unit of the query ("full") take
            # no expansion score and keep the score the core gives them, so an
            # exact keyword lookup returns what it returns without expansions.
            base = literal
            full: list[str] = []
            if added:
                full = self._covering(query, terms, sorted(
                    ((s, v) for s, v in literal.items() if searchable(s)),
                    key=lambda kv: kv[1], reverse=True)[:FUSE_DEPTH])
                base = dict(literal)
                for s, v in bm25_scores(list(added), self._postings, doclens,
                                        self._avgdl, len(notes), weights=added,
                                        script_bonus=False).items():
                    if s not in full:
                        base[s] = base.get(s, 0.0) + v
            bm_order: dict[str, int] = {}
            main_graph_hits: list[GraphHit] = []
            lexical_ranks: dict[str, int] = {}
            graph_used = False
            if hybrid:
                base, bm_order, _, main_graph_hits = fuse(base)
                graph_used = True
                lexical_ranks = bm_order
                if added:
                    core, _, full, _ = fuse(literal)
                    for s in full:
                        base[s] = core[s]
            elif graph:
                main_bm = lexical_order(base)
                main_graph_hits = graph_for(main_bm)
                lexical_ranks = _shared_ranks(main_bm)
                if main_graph_hits:
                    base, bm_order, covering, main_graph_hits = fuse(base)
                    graph_used = True
                    lexical_ranks = bm_order
                    if added:
                        core, _, full, _ = fuse(literal)
                        for s in full:
                            base[s] = core[s]
                    else:
                        full = covering
            graph_hit_map = {h.slug: h for h in main_graph_hits}
            graph_ranks = (_shared_ranks([(h.slug, h.score)
                                          for h in main_graph_hits])
                           if main_graph_hits else {})
            # Only a note this search can return is moved to the front: a full
            # match in another zone, archived or expired must not take a
            # candidate slot from a note the core would have returned.
            pinned = frozenset(s for s in full if searchable(s))
            unranked = len(bm_order) + 1
            # Plain lexical fast path (no temporal request, date bounds,
            # semantic/graph leg or expansions): match main's cost by cutting
            # the cheap label/supersession-eligible pool first and asking the
            # more expensive visibility scope only about candidates after the
            # cut. Main's safety net is preserved by widening in CAND-sized
            # batches if that cut yields fewer visible notes than asked for;
            # hidden archived/expired/out-of-zone notes then cannot hide a
            # visible one, while normal queries make visibility calls only on
            # the first batch. Temporal/date/semantic/graph paths below keep
            # their full pre-cut visibility and eligibility filtering.
            if (not temporal and not date_filters and not hybrid
                    and not graph and not added):
                pool = {s: v for s, v in base.items()
                        if eligible(s) and included(s)}
                ordered = sorted(pool.items(), key=lambda kv: (
                    kv[0] not in pinned, -kv[1],
                    bm_order.get(kv[0], unranked)))
                need = min(limit, CAND)
                fast_hits: list[dict[str, Any]] = []
                visible_count = 0
                for start in range(0, len(ordered), CAND):
                    for s, bm in ordered[start:start + CAND]:
                        if not visible(s):
                            continue
                        entry = notes[s]
                        score = bm * boost(s)
                        fast_hit = {
                            "slug": s, "title": entry["title"],
                            "zone": entry["zone"], "rel": entry["rel"],
                            "type": entry["type"],
                            "labels": entry.get("labels", []),
                            "summary": entry["summary"],
                            "links": entry["links"],
                            "polarity": entry["polarity"],
                            "score": score, "updated": entry["updated"]}
                        fast_hit.update(supersession.declared_state_fields(entry))
                        fast_hits.append(fast_hit)
                        visible_count += 1
                    if visible_count >= need:
                        break
                fast_hits.sort(key=lambda h: (
                    h["slug"] in pinned, h["score"],
                    -bm_order.get(h["slug"], unranked), h["updated"]),
                    reverse=True)
                return fast_hits[:limit]
            # fused ties (a note first in one leg only) go to BM25's pick
            pool = {s: v for s, v in base.items() if searchable(s)}
            cands = sorted(pool.items(), key=lambda kv: (
                kv[0] not in pinned, -kv[1],
                bm_order.get(kv[0], unranked)))[:CAND]
            hits: list[dict[str, Any]] = []
            for s, bm in cands:
                if not visible(s):
                    continue
                e = notes[s]
                score = bm if graph_used else bm * boost(s)
                hit = {"slug": s, "title": e["title"], "zone": e["zone"],
                       "rel": e["rel"], "type": e["type"],
                       "labels": e.get("labels", []),
                       "summary": e["summary"], "links": e["links"],
                       "polarity": e["polarity"], "score": score,
                       "updated": e["updated"]}
                if graph:
                    graph_hit = graph_hit_map.get(s)
                    hit["retrieval"] = {
                        "lexical_rank": lexical_ranks.get(s),
                        "graph_rank": graph_ranks.get(s),
                        "graph_score": (graph_hit.score
                                        if graph_hit is not None else None),
                        "graph_hops": (graph_hit.hops
                                       if graph_hit is not None else None),
                        "graph_from": (graph_hit.seed
                                       if graph_hit is not None else None),
                    }
                hit.update(supersession.declared_state_fields(e))
                if temporal_active:
                    assert window is not None
                    meta = temporal_meta.get(s)
                    hit["temporal_rank"] = meta[0] if meta is not None else None
                    hit["temporal_date"] = meta[1] if meta is not None else None
                    hit["temporal_window"] = window.as_dict()
                hits.append(hit)
            hits.sort(key=lambda h: (h["slug"] in pinned, h["score"],
                                     -bm_order.get(h["slug"], unranked),
                                     h["updated"]), reverse=True)
            return hits[:limit]

    def related(self, s: str, limit: int = RELATED_LIMIT) -> list[dict[str, Any]]:
        """Mechanical link candidates for one note (A-MEM step 1): BM25 with
        the note's own top terms, excluding itself and already-linked notes.
        The LLM (Morpheus) judges which candidates become real links."""
        e = self.note_meta(s)
        if e is None:
            return []
        top_terms = [t for t, _ in sorted(((t, n) for t, n in e.get("terms", {}).items()
                                           if not t.endswith(STEM_MARK)),
                                          key=lambda kv: kv[1], reverse=True)
                     [:RELATED_QUERY_TERMS]]
        linked = {slug(t) for t in e.get("links", [])} | {s}
        hits = self.search(" ".join(top_terms), limit=limit + len(linked))
        return [h for h in hits if h["slug"] not in linked][:limit]

    def stale(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Notes past the archive tier (eff < STALE_EFF and unused >
        STALE_DAYS). ``identity`` never goes stale (it is the always-rendered
        L0 and render does not count as access); ``_archive`` already is."""
        now = now or datetime.now(timezone.utc)
        today = now.date()
        out: list[dict[str, Any]] = []
        for s, e in self.entries().items():
            if e["zone"] == IDENTITY_ZONE or archived_zone(e["zone"]):
                continue
            if _entry_expired(e, today):
                continue
            dyn = self.dynamics_of(s)
            last = _parse_dt(dyn.get("last_access"))
            if last is None:
                continue
            days = (now - last).total_seconds() / 86400.0
            eff = effective_strength(dyn, now)
            if eff < STALE_EFF and days > STALE_DAYS:
                out.append({"slug": s, "title": e["title"], "zone": e["zone"],
                            "last_access": dyn.get("last_access", ""),
                            "eff": eff})
        out.sort(key=lambda x: x["last_access"])
        return out

    # -- placement ------------------------------------------------------------

    def rezone(self, s: str, zone: str, *, dry_run: bool = False) -> Path:
        """Move a note into another zone directory and update the index.

        ``zone`` may be a normal zone (nested or human-named folder paths
        included), ``"_archive"``, or ``""``/``"inbox"`` for the vault root.
        Rezoning to ``"_archive"`` keeps the note's complete original
        relative subpath (``knowledge/note.md`` -> ``_archive/knowledge/
        note.md``); any other zone is the complete new parent. Raises
        ValueError on unknown notes, invalid names, the zone cap, or a
        destination file that already exists (it is never overwritten).
        ``dry_run=True`` runs these same checks and returns the destination
        without moving a file or changing its index entry."""
        z = normalize_zone(str(zone), allow_archive=True)
        with VaultLock(self.vault).hold(), self._lock:
            self.refresh()
            assert self._notes is not None
            s = self._key(s) or s
            e = self._notes.get(s)
            if e is None:
                raise ValueError(f"no note with slug {s!r}")
            if z == ARCHIVE_ZONE:
                # archive root: keep the note's whole relative subpath; an
                # already-archived note stays where it is
                if archived_zone(e["zone"]):
                    new_zone = e["zone"]
                elif e["zone"]:
                    new_zone = f"{ARCHIVE_ZONE}/{e['zone']}"
                else:
                    new_zone = ARCHIVE_ZONE
            else:
                new_zone = z
            existing = {en["zone"] for en in self._notes.values()
                        if en["zone"] and not archived_zone(en["zone"])}
            if (new_zone and not archived_zone(new_zone)
                    and new_zone not in existing
                    and len(existing) >= MAX_ZONES):
                raise ValueError(f"zone cap reached ({MAX_ZONES}); "
                                 "re-use an existing zone")
            old = checked_note_path(self.vault, str(e["rel"]))
            rel = f"{new_zone}/{old.name}" if new_zone else old.name
            new = checked_note_path(self.vault, rel)
            # Never overwrite another file, including a same-stem note.
            if old != new and new.exists() and not (
                    old.exists() and os.path.samefile(old, new)):
                raise ValueError(
                    f"cannot move {e['rel']} to {rel}: destination "
                    "already exists; merge or rename one of them first")
            if dry_run:
                return new
            if old != new:
                new.parent.mkdir(parents=True, exist_ok=True)
                os.replace(old, new)
            try:
                st = new.stat()
                mtime, size = st.st_mtime, st.st_size
            except OSError:
                mtime, size = e["mtime"], e["size"]
            self._notes[s] = {**e, "rel": rel, "zone": new_zone,
                              "mtime": mtime, "size": size}
            self._aliases = None
            with self.deferred_save():
                self.refresh()
                self._index_changed()
            return new

    # -- stats ------------------------------------------------------------------

    def stats(self) -> dict[str, int]:
        with self._lock:
            notes = self._notes or {}
            zones = {e["zone"] or "inbox" for e in notes.values()}
            return {"notes": len(notes), "zones": len(zones),
                    "terms": len(self._postings), "stale": len(self.stale())}


class ReadOnlyMnemosyne(Mnemosyne):
    """The engine without its index cache file: the scan stays in memory."""

    def _save_index(self) -> None:
        self._index_dirty = False
