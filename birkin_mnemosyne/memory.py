"""Semantic memory as an Obsidian vault ("compile over retrieve").

Memory is a directory of Obsidian-compatible markdown notes — each with YAML
frontmatter and ``[[wikilinks]]`` — rather than an opaque vector store. This
keeps knowledge transparent and editable in a text editor.

Notes are slug-named files (so ``[[Title]]`` resolves by basename in
Obsidian) organized into nested **zone** directories — memory-palace
rooms; the vault root is the *inbox* and ``_archive`` is the soft-forget
zone. The ``type`` lives in frontmatter:
``person | project | preference | fact | topic | session``.

Retrieval is index-backed via :mod:`mnemosyne.mnemosyne` (BM25 + usage
dynamics + zone priority) plus ``[[wikilink]]`` graph traversal — no
embeddings, honoring the zero-dependency goal.

:class:`VaultMemory` is the ergonomic write/rezone/digest wrapper over the
mechanical :class:`~mnemosyne.mnemosyne.Mnemosyne` engine.
"""

from __future__ import annotations

import os
import re
import stat
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .mnemosyne import (AUTO_LINK_RE, IDENTITY_ZONE, MAX_ZONES, TYPE_ZONE,
                        WIKILINK_RE, Mnemosyne, expansion_weights,
                        normalize_zone)
from .atomic import atomic_write_bytes
from .evidence import (
    declared_provenance_fields,
    format_provenance,
    validate_provenance,
)
from .vault_paths import (
    OBSERVATION_ZONE,
    archived_zone,
    checked_note_path,
    hidden_or_cache,
)
from .mnemosyne import slug as _slug
from .mnemosyne import STEM_MARK as _STEM_MARK
from .mnemosyne import STEM_MIN as _STEM_MIN
from .mnemosyne import _script
from .mnemosyne import normalize_with_offsets as _normalize
from .mnemosyne import tokenize as _tokenize
from . import frontmatter, label_frontmatter, supersession
from .labels import LabelContext, read_labels, suggest_labels
from .label_values import normalize_labels, yaml_label_list
from .vault_lock import VaultLock
from .memory_index import MemoryIndex

VALID_TYPES = {"person", "project", "preference", "fact", "topic", "session"}
VALID_POLARITIES = {"positive", "negative"}
# Header fields a write composes itself; every other field is kept verbatim.
OWNED_FIELDS = frozenset((
    b"title", b"type", b"created", b"updated", b"confidence", b"polarity",
    b"version", b"sources", b"tags", b"labels", b"expires_at"))

# Per-slug write locks: two channel threads can write the same note concurrently
# (the gateway runs LLM turns outside its global lock), so serialize a note's
# read->check->write to stop lost updates / interleaved corruption.
_NOTE_LOCKS: dict[str, threading.Lock] = {}
_NOTE_LOCKS_GUARD = threading.Lock()


def _note_lock(slug: str) -> threading.Lock:
    with _NOTE_LOCKS_GUARD:
        lk = _NOTE_LOCKS.get(slug)
        if lk is None:
            lk = _NOTE_LOCKS[slug] = threading.Lock()
        return lk


class VersionMismatchError(ValueError):
    """Raised by write_note when expected_version does not match the on-disk
    version (optimistic concurrency control — no stale-snapshot overwrites)."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _vault_dir(cfg):
    cfg = cfg or {}
    # Honor both keys: the documented "vault_path" and the legacy "vault"
    # fallback (dropping it silently sent a configured vault to ./vault).
    raw = cfg.get("vault_path") or cfg.get("vault")
    d = Path(raw).expanduser() if raw else Path("vault")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _iter_note_files(vault: Path) -> Iterator[Path]:
    """Yield every .md under the vault (recursively), the same set
    :meth:`Mnemosyne._scan` indexes -- nested zone folders included, while
    hidden and dependency-cache entries (``.trash/``, ``.obsidian/``,
    ``node_modules/``) are skipped at every depth and symlinks/reparse points
    are never followed, so the cold fallbacks agree with the indexed vault."""
    stack = [str(vault)]
    while stack:
        dirpath = stack.pop()
        try:
            entries = sorted(os.scandir(dirpath), key=lambda e: e.name)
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
            except OSError:
                continue
            if is_dir:
                stack.append(e.path)
            else:
                try:
                    is_file = e.is_file(follow_symlinks=False)
                except OSError:
                    continue
                if is_file and e.name.lower().endswith(".md"):
                    yield Path(e.path)


class VaultMemory:
    def __init__(self, cfg: dict[str, Any] | None = None):
        self.cfg = cfg or {}
        self.vault = _vault_dir(self.cfg)
        self._dex: Mnemosyne | None = None

    @property
    def dex(self) -> Mnemosyne:
        """The mechanical index/dynamics engine (lazy; see mnemosyne.py)."""
        if self._dex is None:
            self._dex = Mnemosyne(self.vault)
        return self._dex

    # -- low-level note IO -------------------------------------------------

    def _resolve_path(self, title: str, note_type: str = "topic",
                      zone: str | None = None) -> Path:
        """Existing notes stay where they live; new notes are placed by the
        explicit ``zone`` or the mechanical type→zone map (Morpheus refines
        placement nightly via memory_rezone)."""
        s = _slug(title)
        rel = self.dex.resolve_rel(title)
        if rel:
            return checked_note_path(self.vault, rel)
        if zone is not None:
            z = normalize_zone(zone)
            existing = {e["zone"] for e in self.dex.entries().values()
                        if e["zone"] and not archived_zone(e["zone"])}
            if z and z not in existing and len(existing) >= MAX_ZONES:
                raise ValueError(f"zone cap reached ({MAX_ZONES}); "
                                 "re-use an existing zone")
        else:
            z = TYPE_ZONE.get(note_type, "knowledge")
        return checked_note_path(self.vault, f"{z}/{s}.md" if z else f"{s}.md")

    def _find_note(self, title: str) -> Path | None:
        s = _slug(title)
        rel = self.dex.resolve_rel(title)
        if rel and (self.vault / rel).is_file() \
                and not (self.vault / rel).is_symlink():
            return self.vault / rel
        p = self.vault / f"{s}.md"
        if p.is_file() and not p.is_symlink():
            return p
        for f in _iter_note_files(self.vault):   # index cold/missing fallback
            if _slug(f.stem) == s:
                return f
        return None

    def get_note(self, title: str) -> str | None:
        p = self._find_note(title)
        if p is None:
            return None
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        key = self.dex.key_for_path(p)
        if key is not None:
            self.dex.record_access(key)   # reading a note = using it
        return text

    def list_notes(self) -> list[dict[str, Any]]:
        notes: list[dict[str, Any]] = []
        for entry in self.dex.entries().values():
            if archived_zone(entry["zone"]):
                continue   # soft-forgotten; reachable via zone="_archive"
            if _is_expired(entry):
                continue   # TTL: drop expired notes from the index/router
            notes.append({
                "title": entry["title"],
                "type": entry["type"],
                "updated": entry["updated"],
                "confidence": entry["confidence"],
                "polarity": entry["polarity"],
                "zone": entry["zone"] or "inbox",
                "labels": entry.get("labels", []),
                "path": self.vault / entry["rel"],
                **supersession.declared_state_fields(entry),
            })
        return notes

    def purge_expired(self) -> int:
        """Delete notes whose ``expires_at`` is in the past; return the count.

        TTL notes are otherwise only *hidden* from search/render, so the vault
        grows without bound. Call this from the nightly maintenance routine — not
        on every read, since a read should not silently delete a user's files."""
        with VaultLock(self.vault).hold():
            return self._purge_expired()

    def _purge_expired(self) -> int:
        removed = 0
        for f in _iter_note_files(self.vault):
            try:
                meta, _ = frontmatter.parse(
                    f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if _is_expired(meta):
                try:
                    f.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    def write_note(self, title: str, body: str, *, note_type: str = "topic",
                   tags: list[str] | None = None, labels: list[str] | None = None,
                   links: list[str] | None = None,
                   confidence: float = 0.7, source: str | None = None,
                   append: bool = False, ttl_days: int | None = None,
                   polarity: str | None = None, zone: str | None = None,
                   expected_version: int | None = None) -> Path:
        """Create or update a note.

        ``zone`` places a **new** note in a specific palace zone directory
        (``"inbox"``/``""`` = vault root); existing notes never move here —
        use :meth:`rezone`. Without it, the type→zone map decides.

        Memory-OS controls:
        - ``ttl_days`` — auto-expire from the index/search/render after N days.
        - ``polarity`` — ``"positive"`` (default) or ``"negative"`` (a known
          failure; surfaced with a re-verify hint in the prompt digest).
        - ``expected_version`` — optimistic lock; raise
          :class:`VersionMismatchError` if it does not match the on-disk version.
        - **Evidence gate** — a brand-new note requires at least one ``source``.
        - ``labels`` — ``None`` keeps the note's existing labels verbatim
          (spelling and order, including an explicit ``[]``) or infers
          deterministic suggestions when the note has no labels field yet;
          an explicit list replaces them (``[]`` clears). Malformed explicit
          values or malformed on-disk label metadata raise
          :class:`birkin_mnemosyne.label_values.LabelError` before any write.
        """
        return self._write_note(
            title, body, note_type=note_type, tags=tags, labels=labels,
            links=links, confidence=confidence, source=source, append=append,
            ttl_days=ttl_days, polarity=polarity, zone=zone,
            expected_version=expected_version)

    def _write_note(self, title: str, body: str, *, note_type: str = "topic",
                    tags: list[str] | None = None,
                    labels: list[str] | None = None,
                    links: list[str] | None = None,
                    confidence: float = 0.7, source: str | None = None,
                    append: bool = False, ttl_days: int | None = None,
                    polarity: str | None = None, zone: str | None = None,
                    expected_version: int | None = None,
                    now: datetime | None = None,
                    path: Path | None = None) -> Path:
        """:meth:`write_note` with two seams for the store layer: ``now``
        dates the write and its recorded use (default: the clock), and
        ``path`` names the note file instead of resolving it from ``title``."""
        given_type = note_type
        note_type, title, tags, source, label_replacement = _write_args(
            title, note_type, tags, source, labels)
        # Serialize the read->check->write for this note so concurrent writers
        # can't both pass the version check and clobber each other (lost update),
        # and so the file is never half-written under a reader. Path resolution
        # happens INSIDE the lock: rezone() takes the same lock, so a move can't
        # slip between resolve and write (stale path -> duplicate note).
        with VaultLock(self.vault).hold(), _note_lock(_slug(title)):
            p = path if path is not None else self._resolve_path(title, note_type, zone)
            rel = p.relative_to(self.vault).as_posix()

            def index_topics() -> tuple[str, ...]:
                return tuple(sorted({
                    entry.trigger for entry in MemoryIndex(self.vault).read().entries
                    if entry.document == rel
                }))

            data = _compose_note(
                p.read_bytes() if p.is_file() else None, rel=rel,
                title=title, body=body, note_type=note_type,
                given_type=given_type, tags=tags,
                label_replacement=label_replacement, links=links,
                confidence=confidence, source=source, append=append,
                ttl_days=ttl_days, polarity=polarity,
                expected_version=expected_version,
                evidence_required=bool(self.cfg.get("evidence_required")),
                index_topics=index_topics, now=now)
            atomic_write_bytes(p, data)
            self.dex.note_written(p)
            key = self.dex.key_for_path(p)
            assert key is not None
            self.dex.record_access(key, now)   # writing = using
            return p

    def search(self, query: str, limit: int = 8,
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
        """Index-backed search (BM25 × dynamics × zone priority). Reads only
        the top ``limit`` note files for snippets — never the whole vault.
        ``expansions``: see :meth:`Mnemosyne.search`. ``labels`` (forwarded
        to the engine) restricts candidate notes to those carrying every
        requested label (AND) before any candidate cut; ``None``/empty
        preserves scores and ordering. ``temporal``, ``time_anchor`` and the
        ``created_*``/``updated_*`` bounds are forwarded unchanged to
        :meth:`Mnemosyne.search`; see there for the deterministic windows,
        inclusive date bounds and explainability fields. When a temporal
        window is active, hits also carry ``temporal_rank``,
        ``temporal_date`` and ``temporal_window``; otherwise the payload is
        exactly as before. ``include_superseded`` is forwarded to
        the engine: by default notes carrying supersession state are excluded;
        when included they carry status/superseded_by/superseded_at.  Active
        hits keep their existing payload. Provenance fields remain
        declared-only (#121). ``graph=True`` opts into deterministic
        wiki-link expansion as in :meth:`Mnemosyne.search`; with it each hit
        also carries the engine's ``retrieval`` explanation. The default
        ``False`` keeps the payload and ordering unchanged."""
        if type(graph) is not bool:
            raise ValueError("graph must be a boolean")
        # Use the SAME tokenizer the index/BM25 use (Hangul bigrams included),
        # so the snippet locator finds the tokens that actually matched — a
        # plain whitespace split misses every Korean bigram hit.
        terms = _tokenize(query)
        if expansions:
            terms += list(expansion_weights(expansions, terms))
        out: list[dict[str, Any]] = []
        for h in self.dex.search(
                query, limit=limit, expansions=expansions, labels=labels,
                temporal=temporal, time_anchor=time_anchor,
                created_after=created_after, created_before=created_before,
                updated_after=updated_after, updated_before=updated_before,
                include_superseded=include_superseded, graph=graph):
            body = h["summary"]
            text = ""
            try:
                text = (self.vault / h["rel"]).read_text(encoding="utf-8",
                                                         errors="replace")
                _, parsed = frontmatter.parse(text)
                body = parsed or body
            except OSError:
                pass
            # related capped at 3 (top-k link policy: beyond a note's closest
            # neighbors, extra links are injection dead weight)
            hit: dict[str, Any] = {
                "title": h["slug"],
                "snippet": _snippet(body, terms),
                "zone": h["zone"] or "inbox",
                "related": [_slug(t) for t in h["links"][:3]],
                "labels": h.get("labels", []),
                **declared_provenance_fields(text),
                **supersession.declared_state_fields(h)}
            if "retrieval" in h:
                hit["retrieval"] = h["retrieval"]
            if "temporal_rank" in h:
                hit["temporal_rank"] = h["temporal_rank"]
                hit["temporal_date"] = h["temporal_date"]
                hit["temporal_window"] = h["temporal_window"]
            out.append(hit)
        return out

    def neighbors(self, title: str) -> list[str]:
        """Titles linked from a note (outgoing ``[[wikilinks]]``)."""
        text = self.get_note(title) or ""
        return sorted(set(WIKILINK_RE.findall(text)))

    def near_duplicates(self, title: str, body: str,
                        limit: int = 3) -> list[tuple[str, float]]:
        """Mechanical near-duplicate candidates for a note being written:
        token-set cosine between the new text and each BM25 candidate's
        indexed ``terms`` (already in the index — no extra I/O, no model).

        The *recall* is instant and mechanical; the *judgment* (merge /
        supersede) is left to the caller or a nightly curator. Returns
        ``[(slug, similarity)]`` highest first, excluding the note's own slug
        so re-writing a note never flags itself. Adopted from TencentDB Agent
        Memory's write-time candidate recall (see the birkin project's
        docs/tdai-comparison.md); useful before ``write_note`` to catch a
        duplicate or to suggest a link.
        """
        import math
        new_tokens = set(_tokenize(f"{title} {body}"))
        if not new_tokens:
            return []
        self_slug = self.dex.key_for(title) or _slug(title)
        entries = self.dex.entries()
        out: list[tuple[str, float]] = []
        seen: set[str] = set()
        for h in self.dex.search(f"{title} {body[:400]}", limit=limit + 2):
            slug = h["slug"]
            if slug == self_slug or slug in seen:
                continue
            seen.add(slug)
            terms = set((entries.get(slug) or {}).get("terms", {}))
            if not terms:
                continue
            sim = len(new_tokens & terms) / math.sqrt(len(new_tokens)
                                                      * len(terms))
            out.append((slug, round(sim, 3)))
        out.sort(key=lambda t: -t[1])
        return out[:limit]

    def add_link(self, from_title: str, to_title: str) -> bool:
        # One lock and one path: the note that is read is the note written.
        with VaultLock(self.vault).hold():
            path = self._find_note(from_title)
            text = self.get_note(from_title)
            if path is None or text is None:
                return False
            if f"[[{to_title}]]" in text:
                return True
            meta, body = frontmatter.parse(text)
            body = body.rstrip()
            if "## Related" in body:
                body += f" · [[{to_title}]]"
            else:
                body += f"\n\n## Related\n[[{to_title}]]"
            try:
                confidence = float(meta.get("confidence", 0.7) or 0.7)
            except (TypeError, ValueError):
                confidence = 0.7
            # rewrite preserving frontmatter (tags/expiry are kept by _write_note)
            self._write_note(
                str(meta.get("title") or path.stem), body,
                note_type=str(meta.get("type", "topic")), confidence=confidence,
                path=checked_note_path(
                    self.vault, path.relative_to(self.vault).as_posix()))
            return True

    # -- palace maintenance --------------------------------------------------

    def rezone(self, title: str, zone: str) -> Path:
        """Move a note to another zone (Morpheus's placement instrument)."""
        with VaultLock(self.vault).hold(), _note_lock(_slug(title)):
            return self.dex.rezone(title, zone)

    def reindex(self) -> dict[str, int]:
        """Force-rebuild the vault index; returns stats (force rebuild)."""
        return self.dex.rebuild()

    # -- prompt digest -----------------------------------------------------

    def render(self, limit: int = 10) -> str:
        """Zone-aware digest for the system prompt: identity first, then
        zones by priority (effective strength orders notes inside a zone),
        inbox last as a standing filing nudge. ``_archive`` is excluded.

        The digest is a map, not the territory — beyond identity + the
        hottest notes, agents reach for search anyway, and each digest line
        costs every turn.
        """
        index_context = MemoryIndex(self.vault).render()
        dex = self.dex
        now = datetime.now(timezone.utc)
        by_zone: dict[str, list[tuple[float, dict[str, Any]]]] = {}
        for s, e in dex.entries().items():
            if archived_zone(e["zone"]) or _is_expired(e) \
                    or supersession.is_superseded(e):
                continue
            by_zone.setdefault(e["zone"], []).append(
                (dex.effective_of(s, now), e))
        if not by_zone:
            return index_context
        pri = dex.zone_priorities(today=now.date())
        mid = sorted((z for z in by_zone if z not in ("", IDENTITY_ZONE)),
                     key=lambda z: (-pri.get(z, 0.0), z))
        order = ([IDENTITY_ZONE] if IDENTITY_ZONE in by_zone else []) \
            + mid + ([""] if "" in by_zone else [])
        total = sum(len(v) for v in by_zone.values())
        lines = [f"Vault: {self.vault} ({total} notes). "
                 f"Use memory_search / memory_get_note for details."]
        left = limit
        for z in order:
            if left <= 0:
                break
            group = sorted(by_zone[z],
                           key=lambda t: (t[0], t[1]["updated"]),
                           reverse=True)
            cap = min(left, 5) if z == IDENTITY_ZONE else left
            lines.append(f"[{z or 'inbox'}]")
            for _eff, e in group[:cap]:
                tag = (" ⚠ known failure — re-verify"
                       if e.get("polarity") == "negative" else "")
                lines.append(
                    f"- [[{e['title']}]] ({e['type']}){tag}: {e['summary']}")
                left -= 1
                if left <= 0:
                    break
        return index_context + ("\n" if index_context else "") + "\n".join(lines)

# -- module helpers --------------------------------------------------------

def _write_args(title: str, note_type: str, tags: list[str] | None,
                source: str | None, labels: list[str] | None
                ) -> tuple[str, str, list[str] | None, str | None,
                           tuple[str, ...] | None]:
    """The boundary checks of a note write, before any lock or read:
    ``(note_type, title, tags, source, label_replacement)``."""
    note_type = note_type if note_type in VALID_TYPES else "topic"
    # Header-bound strings must stay on one line (a stray newline could
    # close the frontmatter early and reset the version counter).
    title = _one_line(title)
    if tags is not None:   # None = keep the note's tags; [] = clear them
        tags = [_one_line(t) for t in tags]
    source = _one_line(source) if source else source
    # Explicit labels are validated at the boundary before any write: a
    # malformed list must never partially update a note.
    label_replacement = (normalize_labels(labels)
                         if labels is not None else None)
    return note_type, title, tags, source, label_replacement


def _compose_note(old_bytes: bytes | None, *, rel: str, title: str, body: str,
                  note_type: str, given_type: str, tags: list[str] | None,
                  label_replacement: tuple[str, ...] | None,
                  links: list[str] | None, confidence: float,
                  source: str | None, append: bool, ttl_days: int | None,
                  polarity: str | None, expected_version: int | None,
                  evidence_required: bool,
                  index_topics: Callable[[], tuple[str, ...]],
                  now: datetime | None,
                  provenance_fields: str = "") -> bytes:
    """The bytes of a note after one write, from its previous bytes (None for
    a new note) and the arguments of :meth:`VaultMemory.write_note`, already
    passed through :func:`_write_args`; ``given_type`` is the type before
    that, so an update can keep a type of the user's own. Pure apart from the
    clock (``now`` None) and ``index_topics``, which is called only when labels are
    suggested; every store writes the bytes this returns."""
    today = date.today() if now is None else now.date()
    created = today.isoformat()
    if provenance_fields and old_bytes is not None:
        raise ValueError(
            "provenance_fields are accepted only when composing a new note")
    sources: list[str] = []
    existing_body = ""
    existing_polarity: str | None = None
    existing_version = 0
    existing_tags: list[str] = []
    existing_labels: tuple[str, ...] | None = None
    existing_label_line: str | None = None
    existing_expiry: str | None = None
    other_fields = ""
    if old_bytes is not None:
        # Raw bytes keep the label field's exact values; read_labels
        # rejects malformed label metadata before any rewrite.
        old = old_bytes.decode("utf-8-sig")
        meta, old_body = frontmatter.parse(old, strict=True)
        existing_labels = read_labels(old_bytes)
        if existing_labels is not None and label_replacement is None:
            scan = label_frontmatter.inspect(old_bytes)
            assert scan.labels_index is not None
            existing_label_line = scan.lines[scan.labels_index].decode("utf-8")
        other_fields = label_frontmatter.other_fields(old_bytes, OWNED_FIELDS)
        if given_type == meta.get("type"):
            note_type = given_type
        created = str(meta.get("created") or created)
        sources = _listed(meta.get("sources"))
        existing_body = old_body.strip()
        existing_polarity = str(meta.get("polarity") or "") or None
        existing_tags = _listed(meta.get("tags"))
        existing_expiry = str(meta.get("expires_at") or "") or None
        try:
            existing_version = int(meta.get("version") or 0)
        except (TypeError, ValueError):
            existing_version = 0

    if expected_version is not None and int(expected_version) != existing_version:
        raise VersionMismatchError(
            f"expected version {expected_version}, on-disk {existing_version}")

    if source and source not in sources:
        sources.append(source)

    # Evidence-gated writes (opt-in via `evidence_required: true` in config):
    # a new note with no prior sources and none provided is refused.
    if not sources and evidence_required:
        raise ValueError(
            "memory writes require at least one `source` for a new note "
            "(evidence_required is enabled in config)")

    if polarity is not None and polarity not in VALID_POLARITIES:
        raise ValueError(
            f"polarity must be one of {sorted(VALID_POLARITIES)}, got {polarity!r}")
    pol = polarity or existing_polarity or "positive"
    if pol not in VALID_POLARITIES:   # defensive — bad on-disk value
        pol = "positive"

    body = body.strip()
    if append and existing_body:
        body = existing_body + "\n\n" + body

    # Ensure linked notes appear as wikilinks in a Related section.
    links = links or []
    if links:
        related = " · ".join(f"[[{link}]]" for link in links)
        if "## Related" not in body:
            body += f"\n\n## Related\n{related}"

    # Omitted ``tags``/``ttl_days`` keep what the note already has; an
    # explicit ``tags=[]`` clears the tags and an explicit ``ttl_days``
    # sets a new expiry (``0`` removes it).
    expires_at = existing_expiry if ttl_days is None else None
    if ttl_days is not None and int(ttl_days) > 0:
        expires_at = (today + timedelta(days=int(ttl_days))).isoformat()
    note_tags = existing_tags if tags is None else tags

    # Labels: an explicit list replaces (validated above); None keeps
    # the existing user-owned field verbatim — spelling, order and an
    # explicit [] included; a note with no labels field yet gets
    # deterministic suggestions inferred from the completed note text,
    # its relative path and the exact INDEX routes bound to that path.
    # Suggestions never feed tags, title, body or any scoring text.
    updated = (_now_iso() if now is None
               else now.astimezone(timezone.utc).isoformat())[:10]
    if label_replacement is not None:
        label_values = label_replacement
    elif existing_labels is not None:
        label_values = existing_labels
    else:
        probe = _compose_frontmatter(
            title=title, note_type=note_type, created=created,
            updated=updated, confidence=confidence, sources=sources,
            tags=note_tags, expires_at=expires_at, polarity=pol,
            version=existing_version + 1, other_fields=other_fields) + body + "\n"
        label_values = suggest_labels(
            probe.encode("utf-8"),
            LabelContext(path=rel, index_topics=index_topics()))
    labels_line = (
        existing_label_line if existing_label_line is not None
        else f"labels: {yaml_label_list(label_values)}\n"
    )
    fm = _compose_frontmatter(
        title=title, note_type=note_type, created=created,
        updated=updated, confidence=confidence,
        sources=sources, tags=note_tags, expires_at=expires_at,
        polarity=pol, version=existing_version + 1,
        labels_line=labels_line,
        other_fields=other_fields + provenance_fields)
    return (fm + body + "\n").encode("utf-8")


_LINE_BREAKS_RE = re.compile(r"[\x00-\x1f\x7f-\x85\u2028\u2029]+")


def _one_line(value: object) -> str:
    """Collapse newlines/control characters to one space."""
    return _LINE_BREAKS_RE.sub(" ", str(value)).strip()


def _listed(value: object) -> list[str]:
    """The items of a list field; one plain value (``tags: work``) is one item."""
    if value in (None, "", {}):
        return []
    return [_one_line(v) for v in (value if isinstance(value, list) else [value])]


def _yaml_str(value: object) -> str:
    """Double-quoted scalar escaping ONLY ``\\`` and ``"``. Any other
    backslash sequence stays literal, so notes written before quoting existed
    (``"D:\\notes\\todo"``) keep their exact text. Line breaks are removed
    earlier by :func:`_one_line`."""
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _compose_frontmatter(*, title: str, note_type: str, created: str,
                         updated: str, confidence: float,
                         sources: list[str], tags: list[str],
                         expires_at: str | None = None,
                         polarity: str = "positive",
                         version: int = 1,
                         labels_line: str = "",
                         other_fields: str = "") -> str:
    src = ", ".join(_yaml_str(s) for s in sources)
    tg = ", ".join(_yaml_str(t) for t in tags)
    ttl_line = f"expires_at: {expires_at}\n" if expires_at else ""
    return (
        "---\n"
        f"title: {_yaml_str(title)}\n"
        f"type: {note_type}\n"
        f"created: {created}\n"
        f"updated: {updated}\n"
        f"confidence: {confidence}\n"
        f"polarity: {polarity}\n"
        f"version: {int(version)}\n"
        f"sources: [{src}]\n"
        f"tags: [{tg}]\n"
        + labels_line
        + ttl_line
        + other_fields
        + "---\n\n"
    )


def compose_observation_note(*, title: str, body: str,
                             provenance: Mapping[str, Any],
                             now: datetime | None = None) -> bytes:
    """Render bytes for a NEW derived note in the reserved observations zone.

    This is the dedicated safe write composition for evidence-grounded
    observations: the basis must be derived (``deduced``, ``induced`` or
    ``observation``), provenance must pass :func:`validate_provenance`, and
    the note is always a valid ``topic`` note under ``observations/`` with
    empty tags and labels. It returns bytes and performs no I/O; callers
    create exclusively (never overwrite) and journal the creation. Existing
    notes and :meth:`VaultMemory.write_note` are untouched.
    """
    fields = validate_provenance(provenance)
    if fields["basis"] not in ("deduced", "induced", "observation"):
        raise ValueError("observation notes require a derived basis")
    if fields["generated_by"] is None or fields["generated_at"] is None:
        raise ValueError(
            "observation notes require generated_by and generated_at")
    title_clean = _one_line(title)
    if not re.search(r"\w", title_clean):
        raise ValueError("title must contain at least one letter or digit")
    body_clean = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body_clean:
        raise ValueError("observation body must not be empty")
    rel = f"{OBSERVATION_ZONE}/{_slug(title_clean)}.md"
    return _compose_note(
        None, rel=rel, title=title_clean, body=body_clean,
        note_type="topic", given_type="topic", tags=[],
        label_replacement=(), links=None, confidence=0.7,
        source=None, append=False, ttl_days=None, polarity=None,
        expected_version=None, evidence_required=False,
        index_topics=lambda: (), now=now,
        provenance_fields=format_provenance(fields))


def _is_expired(meta: dict[str, Any]) -> bool:
    """True if ``meta['expires_at']`` is a date strictly in the past."""
    raw = meta.get("expires_at")
    if not raw:
        return False
    try:
        return date.fromisoformat(str(raw)) < date.today()
    except ValueError:
        return False


def _word_char(c: str) -> bool:
    """A letter/digit of a non-CJK word, as tokenize() groups them."""
    return c.isalnum() and _script(c) not in ("cjk", "hangul")


def _stem_word_at(low: str, i: int) -> bool:
    """True when a word starts at ``i`` that tokenize() would stem (alphabetic,
    at least STEM_MIN letters)."""
    if i and _word_char(low[i - 1]):
        return False
    j = i
    while j < len(low) and _word_char(low[j]):
        j += 1
    word = low[i:j]
    return word.isalpha() and len(word) >= _STEM_MIN


def _snippet(text: str, terms: list[str] | str, width: int = 240) -> str:
    """Best multi-term window: the ``width``-char span containing the most
    DISTINCT query terms (earliest on ties); falls back to the head.

    A single-term/100-char snippet routinely missed the passage that made a
    note relevant, pushing agents to fetch whole notes — the dominant
    context-token cost. A denser snippet is the cheap fix: pay ~240 chars in
    the search result, save a full-note read.
    """
    # Link-provenance markers stay in the raw note but never appear in a
    # displayed snippet as if they were note content.
    text = AUTO_LINK_RE.sub("", text)
    if isinstance(terms, str):
        terms = [terms]
    low, offsets = _normalize(text)
    hits: list[tuple[int, str]] = []              # (position, term)
    for term in {t for t in terms if t}:
        # a truncation stem ("verla~") matches the start of a word
        stem = term.endswith(_STEM_MARK)
        needle = term[:-len(_STEM_MARK)] if stem else term
        start = 0
        while True:
            i = low.find(needle, start)
            if i < 0:
                break
            if not stem or _stem_word_at(low, i):
                hits.append((i, needle))
            start = i + 1
    if not hits:
        return text.strip()[:width]
    hits.sort()
    from collections import Counter
    inwin: Counter = Counter()
    best_start, best_end, best_distinct = hits[0][0], hits[0][0] + len(hits[0][1]), 1
    j = 0
    for i, (pos, term) in enumerate(hits):
        inwin[term] += 1
        while hits[j][0] < pos - width:
            inwin[hits[j][1]] -= 1
            if not inwin[hits[j][1]]:
                del inwin[hits[j][1]]
            j += 1
        if len(inwin) > best_distinct:
            best_distinct, best_start, best_end = len(inwin), hits[j][0], pos + len(term)
    # extend (don't shift) the slice so the boundary hit that made this window
    # best isn't cut off the right edge
    start = max(0, best_start - width // 8)
    end = min(len(low), max(best_start + width, best_end))
    return text[offsets[start]:offsets[end]].replace("\n", " ").strip()
