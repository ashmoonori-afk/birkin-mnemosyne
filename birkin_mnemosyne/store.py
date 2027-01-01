"""Memory stores: one interface, two places to keep what memory knows.

:class:`MemoryStore` is the seam between the five memory operations a host
calls (``remember``, ``recall``, ``correct``, ``forget``, ``stats``) and the
place the memories live:

- :class:`FileStore` is the existing vault: Markdown notes in zone folders,
  the index cache and the dynamics file beside them. Its operations go
  through the existing calls (:meth:`VaultMemory.write_note`,
  :meth:`Mnemosyne.search`, :func:`note_lifecycle.forget_note`,
  :meth:`Mnemosyne.stats`), which are unchanged.
- :class:`SqliteStore` keeps the same notes in one SQLite file: memories,
  their index terms, their use counts and their sources, plus an outbox in
  which every save, correction and removal stages its fact in the same
  transaction as the change. Standard library only.

Both stores write the same note bytes (:func:`memory._compose_note`), parse
them into the same index entries and rank with the same engine
(:class:`Mnemosyne`), so the same memories give the same ranked answers.
:func:`migrate` moves a vault into a SQLite file and reports counts.

Every memory has a source: the run and the person it came from and the scope
it belongs to (:class:`Source`). A save or a correction without one is
refused with :class:`SourceMissing` (``E_SOURCE_MISSING``) before anything is
written. Recall ranks with the stdlib core; the optional semantic leg is not
part of this seam.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import sqlite3
import threading
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import parse_qs, quote, urlencode

from . import frontmatter, supersession
from . import mnemosyne as _engine
from .curation import _snapshot
from .curation_contract import PLAN_VERSION
from .curation_gate import validate_clamp
from .label_frontmatter import provenance_text, scoring_text
from .memory import VaultMemory, _compose_note, _write_args
from .mnemosyne import (
    ARCHIVE_ZONE,
    MAX_ZONES,
    TYPE_ZONE,
    Mnemosyne,
    ReadOnlyMnemosyne,
    _entry_from_bytes,
    decayed_ema,
    default_dynamics,
    normalize_zone,
    potentiate,
    slug,
)
from .note_lifecycle import NoteLifecycleError, forget_note
from .vault_lock import VaultLock
from .vault_paths import archived_zone, checked_note_path

SCHEMA_VERSION = 1
SOURCE_PREFIX = "mnemosyne-source:"   # a note's `sources` entry for a Source


# -- errors -------------------------------------------------------------------

class StoreError(Exception):
    """A refused store operation; ``code`` names the refusal."""

    code = "E_STORE"

    def __init__(self, message: str) -> None:
        super().__init__(f"{self.code}: {message}")


class SourceMissing(StoreError, ValueError):
    """A memory without its run, person or scope; nothing was stored."""

    code = "E_SOURCE_MISSING"


class StoreLocked(StoreError):
    """Another process (or another open store) holds the file for writing."""

    code = "E_STORE_LOCKED"


class MemoryExists(StoreError, ValueError):
    """``remember`` of a title that already names a memory."""

    code = "E_MEMORY_EXISTS"


class MemoryNotFound(StoreError, LookupError):
    """``correct`` of a key that names no active memory."""

    code = "E_MEMORY_NOT_FOUND"


class StoreNotEmpty(StoreError):
    """``migrate`` into a SQLite file that already holds memories."""

    code = "E_STORE_NOT_EMPTY"


# -- values -------------------------------------------------------------------

@dataclass(frozen=True)
class Source:
    """Where a memory came from: the run and the person, and its scope."""

    run: str
    person: str
    scope: str

    def entry(self, at_ms: int) -> str:
        """The one-line ``sources`` entry a note keeps for this source."""
        return SOURCE_PREFIX + urlencode(
            [("run", self.run), ("person", self.person),
             ("scope", self.scope), ("at", str(at_ms))], quote_via=quote)


def parse_source_entry(entry: str) -> tuple[Source, int] | None:
    """``(source, at_ms)`` of a ``sources`` entry written by
    :meth:`Source.entry`; None for any other entry (a URL, a free note)."""
    if not entry.startswith(SOURCE_PREFIX):
        return None
    fields = parse_qs(entry[len(SOURCE_PREFIX):], keep_blank_values=True)
    try:
        (run,), (person,), (scope,), (at,) = (
            fields["run"], fields["person"], fields["scope"], fields["at"])
        source, at_ms = Source(run, person, scope), int(at)
    except (KeyError, ValueError):
        return None
    return (source, at_ms) if _complete(source) else None


@dataclass(frozen=True)
class Saved:
    """The key and the new version of a saved or corrected memory."""

    key: str
    version: int


@dataclass(frozen=True)
class OutboxFact:
    """One staged fact, in the order the changes were committed."""

    seq: int
    kind: str
    key: str
    at_ms: int
    fact: dict[str, Any]


@dataclass(frozen=True)
class MigrationReport:
    """What :func:`migrate` moved; ``refused`` lists notes left behind
    because they carry no source and no ``default_source`` was given."""

    memories: int
    terms: int
    uses: int
    zones: int
    sources: int
    facts: int
    refused: tuple[str, ...]


def _complete(source: object) -> bool:
    return (isinstance(source, Source)
            and all(isinstance(v, str) and v.strip()
                    for v in (source.run, source.person, source.scope)))


def _require_source(source: Source | None) -> Source:
    if not _complete(source):
        raise SourceMissing("a memory needs its source: a run, a person "
                            "and a scope; nothing was stored")
    assert isinstance(source, Source)
    return source


def _utc(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _ms(now: datetime) -> int:
    return round(now.timestamp() * 1000)


def _doc_meta(doc: bytes) -> dict[str, Any]:
    return frontmatter.parse(scoring_text(doc))[0]


def _doc_version(doc: bytes) -> int:
    try:
        return int(_doc_meta(doc).get("version") or 0)
    except (TypeError, ValueError):
        return 0


def _doc_sources(doc: bytes) -> list[str]:
    raw = _doc_meta(doc).get("sources")
    return [str(s) for s in raw] if isinstance(raw, list) else []


# -- the interface ------------------------------------------------------------

@runtime_checkable
class MemoryStore(Protocol):
    """The memory operations of a host, whatever keeps the memories."""

    def remember(self, title: str, body: str, *, source: Source | None,
                 note_type: str = "topic", tags: list[str] | None = None,
                 zone: str | None = None,
                 now: datetime | None = None) -> Saved:
        """Save a new memory; :class:`MemoryExists` if the title has one."""
        ...

    def recall(self, query: str, limit: int = 8, *, zone: str | None = None,
               include_archive: bool = False,
               expansions: Mapping[str, Any] | None = None,
               labels: Iterable[str] | None = None,
               now: datetime | None = None,
               temporal: bool = False,
               time_anchor: date | datetime | str | None = None,
               created_after: str | None = None,
               created_before: str | None = None,
               updated_after: str | None = None,
               updated_before: str | None = None,
               include_superseded: bool = False,
               graph: bool = False,
               ) -> list[dict[str, Any]]:
        """Ranked hits, exactly as :meth:`Mnemosyne.search` gives them."""
        ...

    def correct(self, key: str, body: str, *, source: Source | None,
                expected_version: int | None = None,
                now: datetime | None = None) -> Saved:
        """Replace the body of an active memory, adding the source."""
        ...

    def forget(self, key: str, *, source: Source | None,
               now: datetime | None = None) -> bool:
        """Archive a memory through the curation gate; False if refused."""
        ...

    def stats(self) -> dict[str, int]:
        """``notes``, ``zones``, ``terms`` and ``stale`` counts."""
        ...

    def close(self) -> None:
        """Release the store."""
        ...


# -- the existing file store --------------------------------------------------

class FileStore:
    """:class:`MemoryStore` over a vault directory, written by the existing
    calls. The source is kept as an entry of the note's ``sources`` list."""

    def __init__(self, vault: Path | str) -> None:
        self.vault = Path(vault)
        self._memory = VaultMemory({"vault_path": str(self.vault)})
        self._memory._dex = Mnemosyne(self.vault, semantic=False)
        self.dex: Mnemosyne = self._memory._dex

    def __enter__(self) -> FileStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def remember(self, title: str, body: str, *, source: Source | None,
                 note_type: str = "topic", tags: list[str] | None = None,
                 zone: str | None = None,
                 now: datetime | None = None) -> Saved:
        src = _require_source(source)
        when = _utc(now)
        note_type, title, tags, _, _ = _write_args(title, note_type, tags,
                                                   None, None)
        with VaultLock(self.vault).hold():
            if self.dex.resolve_rel(title) is not None:
                raise MemoryExists(f"a memory is already titled {title!r}")
            path = self._memory._write_note(
                title, body, note_type=note_type, tags=tags, zone=zone,
                source=src.entry(_ms(when)), now=when)
            key = self.dex.key_for_path(path)
            assert key is not None
            return Saved(key, _doc_version(path.read_bytes()))

    def recall(self, query: str, limit: int = 8, *, zone: str | None = None,
               include_archive: bool = False,
               expansions: Mapping[str, Any] | None = None,
               labels: Iterable[str] | None = None,
               now: datetime | None = None,
               temporal: bool = False,
               time_anchor: date | datetime | str | None = None,
               created_after: str | None = None,
               created_before: str | None = None,
               updated_after: str | None = None,
               updated_before: str | None = None,
               include_superseded: bool = False,
               graph: bool = False,
               ) -> list[dict[str, Any]]:
        return self.dex.search(query, limit=limit, zone=zone,
                               include_archive=include_archive, now=now,
                               expansions=expansions, labels=labels,
                               temporal=temporal, time_anchor=time_anchor,
                               created_after=created_after,
                               created_before=created_before,
                               updated_after=updated_after,
                               updated_before=updated_before,
                               include_superseded=include_superseded,
                               graph=graph)

    def correct(self, key: str, body: str, *, source: Source | None,
                expected_version: int | None = None,
                now: datetime | None = None) -> Saved:
        src = _require_source(source)
        when = _utc(now)
        with VaultLock(self.vault).hold():
            e = self.dex.entries().get(key)
            if e is None or archived_zone(e["zone"]):
                raise MemoryNotFound(f"no active memory {key!r}")
            path = checked_note_path(self.vault, e["rel"])
            self._memory._write_note(
                e["title"], body, note_type=e["type"],
                confidence=e["confidence"], source=src.entry(_ms(when)),
                expected_version=expected_version, now=when, path=path)
            return Saved(key, _doc_version(path.read_bytes()))

    def forget(self, key: str, *, source: Source | None,
               now: datetime | None = None) -> bool:
        _require_source(source)
        try:
            result = forget_note(self.dex, key, confirm=True)
        except NoteLifecycleError:   # already forgotten
            return False
        return bool(result.get("archived"))

    def stats(self) -> dict[str, int]:
        self.dex.refresh()
        return self.dex.stats()

    def close(self) -> None:
        self.dex.flush()


# -- the SQLite store ----------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    rel TEXT NOT NULL UNIQUE,
    doc BLOB NOT NULL,
    title TEXT NOT NULL,
    zone TEXT NOT NULL,
    type TEXT NOT NULL,
    tags TEXT NOT NULL,
    labels TEXT NOT NULL,
    links TEXT NOT NULL,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    confidence REAL NOT NULL,
    polarity TEXT NOT NULL,
    expires_at TEXT,
    summary TEXT NOT NULL,
    doclen INTEGER NOT NULL,
    version INTEGER NOT NULL,
    source_run TEXT NOT NULL CHECK (trim(source_run) <> ''),
    source_person TEXT NOT NULL CHECK (trim(source_person) <> ''),
    scope TEXT NOT NULL CHECK (trim(scope) <> ''),
    created_ms INTEGER NOT NULL,
    changed_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS terms (
    memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    ord INTEGER NOT NULL,
    term TEXT NOT NULL,
    tf INTEGER NOT NULL CHECK (tf > 0),
    PRIMARY KEY (memory_id, ord),
    UNIQUE (memory_id, term)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS terms_by_term ON terms(term);
CREATE TABLE IF NOT EXISTS uses (
    memory_id INTEGER PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
    strength REAL,
    stability REAL,
    access_count INTEGER,
    last_access TEXT
);
CREATE TABLE IF NOT EXISTS zone_uses (
    zone TEXT PRIMARY KEY,
    ema REAL,
    last_hit TEXT
);
CREATE TABLE IF NOT EXISTS sources (
    memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    n INTEGER NOT NULL,
    entry TEXT NOT NULL,
    run TEXT,
    person TEXT,
    scope TEXT,
    at_ms INTEGER,
    PRIMARY KEY (memory_id, n)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS outbox (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('remember', 'correct', 'forget')),
    memory_key TEXT NOT NULL,
    at_ms INTEGER NOT NULL,
    fact TEXT NOT NULL
);
"""

_USE_FIELDS = ("strength", "stability", "access_count", "last_access")
_ENTRY_COLUMNS = ("id, key, rel, title, zone, type, tags, labels, links, "
                  "created, updated, confidence, polarity, expires_at, "
                  "summary, doclen, changed_ms, length(doc), doc")
_CONTENDED = frozenset(
    code for name in ("EAGAIN", "EWOULDBLOCK", "EACCES", "EDEADLK", "EDEADLOCK")
    if (code := getattr(errno, name, None)) is not None)

if os.name == "nt":
    import msvcrt

    def _try_lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _hold_writer_lock(path: Path) -> int:
    """Lock ``<file>-lock`` for as long as the store is open. The operating
    system drops the lock when the process ends, killed or not. Symlinks are
    resolved, so a symlink to the file shares its lock; a hard link does not."""
    path = path.resolve()
    fd = os.open(path.with_name(path.name + "-lock"),
                 os.O_RDWR | os.O_CREAT, 0o600)
    try:
        _try_lock(fd)
    except OSError as exc:
        os.close(fd)
        if exc.errno in _CONTENDED:
            raise StoreLocked(f"{path} is open for writing elsewhere") from exc
        raise
    return fd


class _SqliteEngine(Mnemosyne):
    """The ranking engine over rows of a :class:`SqliteStore`: the same
    search, stats and curation gate, with notes and use counts loaded from
    the SQLite file instead of the vault. Writes go through the store."""

    def __init__(self, store: SqliteStore) -> None:
        super().__init__(store.path.parent, semantic=False)
        self._store = store

    def _load(self) -> None:
        self._notes = self._store._read_entries()
        self._aliases = None
        self._postings = {}
        for s, e in self._notes.items():
            self._add_postings(s, e["terms"])
        self._recompute_avgdl()
        self._load_dynamics()

    def _load_dynamics(self, quarantine: bool = False) -> None:
        self._dyn = self._store._read_dynamics()

    def _save_index(self) -> None:
        self._index_dirty = False   # the rows are the index

    def refresh(self) -> None:
        with self._lock:
            if self._notes is None:
                self._load()
            self._scanned_at = _engine._clock()

    def rebuild(self) -> dict[str, int]:
        with self._lock:
            self._notes = None
            self.refresh()
            return self.stats()

    def _file_write(self, *_args: object, **_kwargs: object) -> Any:
        raise NotImplementedError("a SQLite store changes through SqliteStore")

    note_written = rezone = record_access = set_dynamics = _file_write

    def apply(self, key: str, entry: dict[str, Any],
              dyn: dict[str, Any] | None,
              zone_use: tuple[str, dict[str, Any]] | None) -> None:
        """Mirror one committed change in memory, as the file engine's
        ``note_written``/``rezone`` and ``record_access`` do."""
        with self._lock:
            assert self._notes is not None and self._dyn is not None
            old = self._notes.get(key)
            if old is not None:
                self._drop_postings(key)
            self._adjust_doclen(old.get("doclen", 0) if old else 0,
                                entry["doclen"], int(old is None))
            self._notes[key] = entry
            self._aliases = None
            self._add_postings(key, entry["terms"])
            if dyn is not None:
                self._dyn["notes"][key] = dyn
            if zone_use is not None:
                self._dyn["zones"][zone_use[0]] = zone_use[1]


class SqliteStore:
    """:class:`MemoryStore` in one SQLite file (WAL, full sync).

    Opening takes the file for writing until :meth:`close`: a second open,
    in this process or another, raises :class:`StoreLocked`. Other readers
    may open the file read-only with :mod:`sqlite3`, for instance to follow
    the outbox. Each operation is one transaction; a process killed during
    a write leaves the last committed state."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_fd: int | None = _hold_writer_lock(self.path)
        try:
            self._db = sqlite3.connect(str(self.path), isolation_level=None,
                                       check_same_thread=False)
            try:
                self._open_schema()
            except BaseException:
                self._db.close()
                raise
        except BaseException:
            self._release_lock()
            raise
        self._mutex = threading.RLock()
        self._engine = _SqliteEngine(self)

    def _open_schema(self) -> None:
        db = self._db
        # Checked before the journal mode, which SQLite writes into the file.
        tables = {name for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        if tables and not {"meta", "memories", "outbox"} <= tables:
            raise StoreError(f"{self.path} is a SQLite database of another "
                             "program; nothing was changed")
        mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            raise StoreError(f"{self.path}: WAL journal unavailable ({mode})")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        with self._txn():
            for statement in _SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            row = db.execute(
                "SELECT value FROM meta WHERE name = 'schema'").fetchone()
            if row is None:
                db.execute("INSERT INTO meta (name, value) VALUES "
                           "('schema', ?)", (str(SCHEMA_VERSION),))
            elif row[0] != str(SCHEMA_VERSION):
                raise StoreError(f"{self.path}: schema {row[0]}, this "
                                 f"library reads {SCHEMA_VERSION}")

    def __enter__(self) -> SqliteStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._lock_fd is None:
            return
        try:
            self._db.close()
        finally:
            self._release_lock()

    def _release_lock(self) -> None:
        fd, self._lock_fd = self._lock_fd, None
        if fd is not None:
            try:
                _unlock(fd)
            finally:
                os.close(fd)

    @contextlib.contextmanager
    def _txn(self) -> Iterator[sqlite3.Connection]:
        if self._lock_fd is None:
            raise StoreError(f"{self.path} is closed")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield self._db
            self._db.execute("COMMIT")
        except BaseException:
            if self._db.in_transaction:   # SQLite may have rolled back itself
                self._db.execute("ROLLBACK")
            raise

    # -- reads for the engine --------------------------------------------------

    def _read_entries(self) -> dict[str, dict[str, Any]]:
        notes: dict[str, dict[str, Any]] = {}
        by_id: dict[int, dict[str, int]] = {}
        with self._txn() as db:
            for (mid, key, rel, title, zone, kind, tags, labels, links,
                 created, updated, confidence, polarity, expires_at, summary,
                 doclen, changed_ms, size, doc) in db.execute(
                    f"SELECT {_ENTRY_COLUMNS} FROM memories ORDER BY id"):
                terms: dict[str, int] = {}
                by_id[mid] = terms
                raw_doc = bytes(doc)
                by, at = supersession.state_from_text(
                    raw_doc.decode("utf-8-sig", errors="replace"))
                notes[key] = {
                    "title": title, "rel": rel, "zone": zone, "type": kind,
                    "tags": json.loads(tags), "labels": json.loads(labels),
                    "links": json.loads(links), "created": created,
                    "updated": updated, "confidence": confidence,
                    "polarity": polarity, "expires_at": expires_at,
                    "auto_links": _engine.auto_link_targets(
                        provenance_text(raw_doc)),
                    "summary": summary, "mtime": changed_ms / 1000.0,
                    "size": size, "doclen": doclen, "terms": terms,
                    "superseded_by": by, "superseded_at": at}
            for mid, term, tf in db.execute(
                    "SELECT memory_id, term, tf FROM terms "
                    "ORDER BY memory_id, ord"):
                by_id[mid][term] = tf
        return notes

    def _read_dynamics(self) -> dict[str, Any]:
        dyn: dict[str, Any] = {"notes": {}, "zones": {}}
        with self._txn() as db:
            for key, *values in db.execute(
                    "SELECT m.key, u.strength, u.stability, u.access_count, "
                    "u.last_access FROM uses u JOIN memories m "
                    "ON m.id = u.memory_id ORDER BY m.id"):
                dyn["notes"][key] = {f: v for f, v in zip(_USE_FIELDS, values)
                                     if v is not None}
            for zone, ema, last_hit in db.execute(
                    "SELECT zone, ema, last_hit FROM zone_uses ORDER BY zone"):
                dyn["zones"][zone] = {k: v for k, v in
                                      (("ema", ema), ("last_hit", last_hit))
                                      if v is not None}
        return dyn

    # -- writes -----------------------------------------------------------------

    @staticmethod
    def _put_memory(db: sqlite3.Connection, mid: int | None, key: str,
                    doc: bytes, entry: dict[str, Any], *, source: Source,
                    created_ms: int, changed_ms: int) -> int:
        cols = {
            "key": key, "rel": entry["rel"], "doc": doc,
            "title": entry["title"], "zone": entry["zone"],
            "type": entry["type"],
            "tags": json.dumps(entry["tags"], ensure_ascii=False),
            "labels": json.dumps(entry["labels"], ensure_ascii=False),
            "links": json.dumps(entry["links"], ensure_ascii=False),
            "created": entry["created"], "updated": entry["updated"],
            "confidence": entry["confidence"], "polarity": entry["polarity"],
            "expires_at": entry["expires_at"], "summary": entry["summary"],
            "doclen": entry["doclen"], "version": _doc_version(doc),
            "source_run": source.run, "source_person": source.person,
            "scope": source.scope, "created_ms": created_ms,
            "changed_ms": changed_ms}
        if mid is None:
            names = ", ".join(cols)
            marks = ", ".join("?" for _ in cols)
            cur = db.execute(f"INSERT INTO memories ({names}) VALUES ({marks})",
                             tuple(cols.values()))
            assert cur.lastrowid is not None
            mid = cur.lastrowid
        else:
            sets = ", ".join(f"{c} = ?" for c in cols)
            db.execute(f"UPDATE memories SET {sets} WHERE id = ?",
                       (*cols.values(), mid))
            db.execute("DELETE FROM terms WHERE memory_id = ?", (mid,))
            db.execute("DELETE FROM sources WHERE memory_id = ?", (mid,))
        db.executemany(
            "INSERT INTO terms (memory_id, ord, term, tf) VALUES (?, ?, ?, ?)",
            [(mid, i, t, tf) for i, (t, tf) in enumerate(entry["terms"].items())])
        rows = []
        for n, text in enumerate(_doc_sources(doc)):
            parsed = parse_source_entry(text)
            src, at = parsed if parsed else (None, None)
            rows.append((mid, n, text, src and src.run, src and src.person,
                         src and src.scope, at))
        db.executemany(
            "INSERT INTO sources (memory_id, n, entry, run, person, scope, "
            "at_ms) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return mid

    @staticmethod
    def _put_use(db: sqlite3.Connection, mid: int,
                 dyn: Mapping[str, Any]) -> None:
        db.execute(
            "INSERT OR REPLACE INTO uses (memory_id, strength, stability, "
            "access_count, last_access) VALUES (?, ?, ?, ?, ?)",
            (mid, *(dyn.get(f) for f in _USE_FIELDS)))

    @staticmethod
    def _put_zone_use(db: sqlite3.Connection, zone: str,
                      use: Mapping[str, Any]) -> None:
        db.execute("INSERT OR REPLACE INTO zone_uses (zone, ema, last_hit) "
                   "VALUES (?, ?, ?)", (zone, use.get("ema"), use.get("last_hit")))

    @staticmethod
    def _stage(db: sqlite3.Connection, kind: str, key: str, at_ms: int,
               fact: dict[str, Any]) -> None:
        db.execute("INSERT INTO outbox (kind, memory_key, at_ms, fact) "
                   "VALUES (?, ?, ?, ?)",
                   (kind, key, at_ms, json.dumps(
                       {"kind": kind, "key": key, "at_ms": at_ms, **fact},
                       ensure_ascii=False, sort_keys=True)))

    def _used(self, key: str, entry: dict[str, Any], now: datetime
              ) -> tuple[dict[str, Any], tuple[str, dict[str, Any]]]:
        """The use counts after a write, as ``Mnemosyne.record_access``
        computes them: writing a memory is using it."""
        eng = self._engine
        assert eng._dyn is not None
        known = eng._dyn["notes"].get(key)
        dyn = potentiate(dict(known) if known else
                         default_dynamics(entry.get("created") or None), now)
        zone = entry["zone"]
        zs = eng._dyn["zones"].get(zone) or {}
        today = now.date()
        ema = decayed_ema(float(zs.get("ema", 0.0)), zs.get("last_hit"),
                          today) + 1.0
        return dyn, (zone, {"ema": ema, "last_hit": today.isoformat()})

    def _new_rel(self, title: str, note_type: str, zone: str | None) -> str:
        """The path a vault would give a new note (``_resolve_path``)."""
        notes = self._engine._notes or {}
        if zone is not None:
            z = normalize_zone(zone)
            existing = {e["zone"] for e in notes.values()
                        if e["zone"] and not archived_zone(e["zone"])}
            if z and z not in existing and len(existing) >= MAX_ZONES:
                raise ValueError(f"zone cap reached ({MAX_ZONES}); "
                                 "re-use an existing zone")
        else:
            z = TYPE_ZONE.get(note_type, "knowledge")
        s = slug(title)
        return f"{z}/{s}.md" if z else f"{s}.md"

    def remember(self, title: str, body: str, *, source: Source | None,
                 note_type: str = "topic", tags: list[str] | None = None,
                 zone: str | None = None,
                 now: datetime | None = None) -> Saved:
        src = _require_source(source)
        when = _utc(now)
        at = _ms(when)
        note_type, title, tags, _, _ = _write_args(title, note_type, tags,
                                                   None, None)
        with self._mutex:
            eng = self._engine
            eng.refresh()
            if eng._key(title) is not None:
                raise MemoryExists(f"a memory is already titled {title!r}")
            rel = self._new_rel(title, note_type, zone)
            key = rel.rsplit("/", 1)[-1][:-3]
            doc = _compose_note(
                None, rel=rel, title=title, body=body, note_type=note_type,
                given_type=note_type, tags=tags, label_replacement=None,
                links=None, confidence=0.7,
                source=src.entry(at), append=False, ttl_days=None,
                polarity=None, expected_version=None, evidence_required=False,
                index_topics=tuple, now=when)
            entry = _entry_from_bytes(doc, rel, at / 1000.0, len(doc))
            dyn, zone_use = self._used(key, entry, when)
            with self._txn() as db:
                mid = self._put_memory(db, None, key, doc, entry, source=src,
                                       created_ms=at, changed_ms=at)
                self._put_use(db, mid, dyn)
                self._put_zone_use(db, *zone_use)
                version = _doc_version(doc)
                self._stage(db, "remember", key, at, {
                    "version": version, "zone": entry["zone"],
                    "source_run": src.run, "source_person": src.person,
                    "scope": src.scope, "created_ms": at,
                    "sha256": hashlib.sha256(doc).hexdigest()})
            eng.apply(key, entry, dyn, zone_use)
            return Saved(key, version)

    def recall(self, query: str, limit: int = 8, *, zone: str | None = None,
               include_archive: bool = False,
               expansions: Mapping[str, Any] | None = None,
               labels: Iterable[str] | None = None,
               now: datetime | None = None,
               temporal: bool = False,
               time_anchor: date | datetime | str | None = None,
               created_after: str | None = None,
               created_before: str | None = None,
               updated_after: str | None = None,
               updated_before: str | None = None,
               include_superseded: bool = False,
               graph: bool = False,
               ) -> list[dict[str, Any]]:
        with self._mutex:
            return self._engine.search(
                query, limit=limit, zone=zone, include_archive=include_archive,
                now=now, expansions=expansions, labels=labels,
                temporal=temporal, time_anchor=time_anchor,
                created_after=created_after, created_before=created_before,
                updated_after=updated_after, updated_before=updated_before,
                include_superseded=include_superseded, graph=graph)

    def correct(self, key: str, body: str, *, source: Source | None,
                expected_version: int | None = None,
                now: datetime | None = None) -> Saved:
        src = _require_source(source)
        when = _utc(now)
        at = _ms(when)
        with self._mutex:
            eng = self._engine
            eng.refresh()
            assert eng._notes is not None
            e = eng._notes.get(key)
            if e is None or archived_zone(e["zone"]):
                raise MemoryNotFound(f"no active memory {key!r}")
            row = self._db.execute(
                "SELECT id, doc, source_run, source_person, scope, created_ms "
                "FROM memories WHERE key = ?", (key,)).fetchone()
            mid, old_doc, run, person, scope, created_ms = row
            note_type, title, _, _, _ = _write_args(e["title"], e["type"],
                                                    None, None, None)
            doc = _compose_note(
                bytes(old_doc), rel=e["rel"], title=title, body=body,
                note_type=note_type, given_type=e["type"], tags=None,
                label_replacement=None,
                links=None, confidence=e["confidence"],
                source=src.entry(at), append=False, ttl_days=None,
                polarity=None, expected_version=expected_version,
                evidence_required=False, index_topics=tuple, now=when)
            entry = _entry_from_bytes(doc, e["rel"], at / 1000.0, len(doc))
            dyn, zone_use = self._used(key, entry, when)
            with self._txn() as db:
                self._put_memory(db, mid, key, doc, entry,
                                 source=Source(run, person, scope),
                                 created_ms=created_ms, changed_ms=at)
                self._put_use(db, mid, dyn)
                self._put_zone_use(db, *zone_use)
                version = _doc_version(doc)
                self._stage(db, "correct", key, at, {
                    "version": version, "zone": entry["zone"],
                    "source_run": src.run, "source_person": src.person,
                    "scope": src.scope,
                    "sha256": hashlib.sha256(doc).hexdigest()})
            eng.apply(key, entry, dyn, zone_use)
            return Saved(key, version)

    def forget(self, key: str, *, source: Source | None,
               now: datetime | None = None) -> bool:
        src = _require_source(source)
        when = _utc(now)
        at = _ms(when)
        with self._mutex:
            eng = self._engine
            eng.refresh()
            assert eng._notes is not None
            e = eng._notes.get(key)
            if e is None or archived_zone(e["zone"]):
                return False
            plan = {"plan_version": PLAN_VERSION, "summary": "",
                    "ops": [{"op": "archive", "slug": key, "reason": ""}]}
            gate = validate_clamp(plan, eng, _snapshot(eng), now=when)
            if not any(o.get("op") == "archive" for o in gate.accepted):
                return False
            new_zone = f"{ARCHIVE_ZONE}/{e['zone']}" if e["zone"] else ARCHIVE_ZONE
            new_rel = f"{new_zone}/{e['rel'].rsplit('/', 1)[-1]}"
            if any(other["rel"] == new_rel for other in eng._notes.values()):
                return False   # a vault never overwrites the destination
            with self._txn() as db:
                doc = bytes(db.execute("SELECT doc FROM memories WHERE key = ?",
                                       (key,)).fetchone()[0])
                db.execute("UPDATE memories SET rel = ?, zone = ?, "
                           "changed_ms = ? WHERE key = ?",
                           (new_rel, new_zone, at, key))
                self._stage(db, "forget", key, at, {
                    "version": _doc_version(doc), "zone": new_zone,
                    "source_run": src.run, "source_person": src.person,
                    "scope": src.scope,
                    "sha256": hashlib.sha256(doc).hexdigest()})
            eng.apply(key, {**e, "rel": new_rel, "zone": new_zone,
                            "mtime": at / 1000.0}, None, None)
            return True

    def stats(self) -> dict[str, int]:
        with self._mutex:
            self._engine.refresh()
            return self._engine.stats()

    def outbox(self, after: int = 0, limit: int = 100) -> list[OutboxFact]:
        """Staged facts with ``seq > after``, oldest first."""
        with self._mutex:
            rows = self._db.execute(
                "SELECT seq, kind, memory_key, at_ms, fact FROM outbox "
                "WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit)).fetchall()
        return [OutboxFact(seq, kind, key, at_ms, json.loads(fact))
                for seq, kind, key, at_ms, fact in rows]

    # -- migration -----------------------------------------------------------------

    def _import(self, vault: Path, default_source: Source | None,
                now: datetime) -> MigrationReport:
        dex = ReadOnlyMnemosyne(vault, semantic=False)
        entries = dex.entries()   # the order the vault's index keeps
        assert dex._dyn is not None
        dyn = dex._dyn
        at = _ms(now)
        counts = {"memories": 0, "terms": 0, "uses": 0, "zones": 0,
                  "sources": 0, "facts": 0}
        refused: list[str] = []
        with self._mutex, self._txn() as db:
            if db.execute("SELECT 1 FROM memories LIMIT 1").fetchone():
                raise StoreNotEmpty(f"{self.path} already holds memories")
            for key, e in entries.items():
                path = checked_note_path(vault, e["rel"])
                doc = path.read_bytes()
                st = path.stat()
                entry = _entry_from_bytes(doc, e["rel"], st.st_mtime, st.st_size)
                found = [p for p in map(parse_source_entry, _doc_sources(doc))
                         if p is not None]
                if found:
                    src, created_ms = found[0]
                elif default_source is not None and _complete(default_source):
                    src, created_ms = default_source, round(st.st_mtime * 1000)
                else:
                    refused.append(key)
                    continue
                mid = self._put_memory(db, None, key, doc, entry, source=src,
                                       created_ms=created_ms,
                                       changed_ms=round(st.st_mtime * 1000))
                counts["memories"] += 1
                counts["terms"] += len(entry["terms"])
                counts["sources"] += len(_doc_sources(doc))
                use = dyn["notes"].get(key)
                if isinstance(use, dict):
                    self._put_use(db, mid, use)
                    counts["uses"] += 1
                self._stage(db, "remember", key, at, {
                    "version": _doc_version(doc), "zone": entry["zone"],
                    "source_run": src.run, "source_person": src.person,
                    "scope": src.scope, "created_ms": created_ms,
                    "via": "migrate",
                    "sha256": hashlib.sha256(doc).hexdigest()})
                counts["facts"] += 1
            for zone, use in dyn["zones"].items():
                if isinstance(use, dict):
                    self._put_zone_use(db, zone, use)
                    counts["zones"] += 1
            read = {e["rel"] for e in entries.values()}
            unread = sorted(rel for rel, _, _ in dex._scan().values()
                            if rel not in read)
            if unread:
                raise StoreError("nothing was migrated; these notes could not "
                                 f"be read or are new: {', '.join(unread)}")
        self._engine._notes = None   # load the rows on next use
        return MigrationReport(refused=tuple(refused), **counts)


def migrate(files_dir: Path | str, sqlite_path: Path | str, *,
            default_source: Source | None = None,
            now: datetime | None = None) -> MigrationReport:
    """Move the vault at ``files_dir`` into a new SQLite store at
    ``sqlite_path`` in one transaction: every note with its bytes, index
    terms, use counts and sources, and the zone use counts, in the order the
    vault's index keeps them. A note's source is the first ``sources`` entry
    written by :meth:`Source.entry`; a note without one takes
    ``default_source``, or is left behind and listed in ``refused``. Each
    moved memory stages one ``remember`` fact marked ``"via": "migrate"``.
    The vault is not changed: a ``sqlite_path`` inside it is refused. A note
    that cannot be read, or that appears meanwhile, stops the migration with
    :class:`StoreError`."""
    vault = Path(files_dir)
    if not vault.is_dir():
        raise FileNotFoundError(f"no vault at {vault}")
    if Path(sqlite_path).resolve().is_relative_to(vault.resolve()):
        raise StoreError(f"{sqlite_path} is inside the vault; "
                         "choose a destination outside it")
    with SqliteStore(sqlite_path) as store:
        return store._import(vault, default_source, _utc(now))


class ReadOnlySqliteStore:
    """A read-only observer of an initialized :class:`SqliteStore` file.

    It opens SQLite with ``mode=ro`` and ``PRAGMA query_only``, takes no
    ``<file>-lock``, and never creates a missing file or schema. ``stats``,
    ``outbox``, ``recall`` and ``read_doc`` read committed rows only, so they
    work while a writer holds the file. A missing, uninitialized, corrupt or
    wrong-version file raises :class:`StoreError`.
    """

    _REQUIRED_TABLES = frozenset({
        "meta", "memories", "terms", "uses", "zone_uses", "sources", "outbox",
    })

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).expanduser()
        self._db: sqlite3.Connection | None = None
        self._mutex = threading.RLock()
        if not self.path.exists():
            raise StoreError(f"store not found: {self.path} (nothing was created)")
        if not self.path.is_file():
            raise StoreError(f"{self.path} is not a SQLite store file")
        resolved = self.path.resolve()
        # A cleanly closed WAL store has no sidecars. `immutable=1` lets
        # SQLite read it without creating `-shm`/`-wal`; when a writer is open
        # (or sidecars remain), normal `mode=ro` follows the live WAL.
        sidecars = (resolved.with_name(resolved.name + "-wal"),
                    resolved.with_name(resolved.name + "-shm"))
        uri = resolved.as_uri() + (
            "?mode=ro&immutable=1" if not any(s.exists() for s in sidecars)
            else "?mode=ro")
        try:
            db = sqlite3.connect(uri, uri=True, isolation_level=None,
                                 check_same_thread=False)
        except sqlite3.Error as exc:
            raise StoreError(f"{self.path}: cannot open store read-only: "
                             f"{exc}") from exc
        try:
            db.execute("PRAGMA query_only = ON")
            tables = {name for (name,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            missing = sorted(self._REQUIRED_TABLES - tables)
            if missing:
                raise StoreError(
                    f"{self.path} is not an initialized Mnemosyne store "
                    f"(missing tables: {', '.join(missing)})")
            row = db.execute(
                "SELECT value FROM meta WHERE name = 'schema'").fetchone()
            if row is None:
                raise StoreError(
                    f"{self.path} is not an initialized Mnemosyne store "
                    "(no schema version)")
            if row[0] != str(SCHEMA_VERSION):
                raise StoreError(f"{self.path}: schema {row[0]}, this library "
                                 f"reads {SCHEMA_VERSION}")
        except sqlite3.Error as exc:
            db.close()
            raise StoreError(f"{self.path}: not a readable Mnemosyne store: "
                             f"{exc}") from exc
        except BaseException:
            db.close()
            raise
        self._db = db

    def __enter__(self) -> ReadOnlySqliteStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        with self._mutex:
            db, self._db = self._db, None
            if db is not None:
                db.close()

    def _connection(self) -> sqlite3.Connection:
        if self._db is None:
            raise StoreError(f"{self.path} is closed")
        return self._db

    @contextlib.contextmanager
    def _txn(self) -> Iterator[sqlite3.Connection]:
        """One read transaction, so multi-statement reads see one commit."""
        db = self._connection()
        if db.in_transaction:
            yield db
            return
        db.execute("BEGIN")
        try:
            yield db
        finally:
            if db.in_transaction:
                db.execute("ROLLBACK")

    # Reuse the writer's row readers against this read-only transaction.
    def _read_entries(self) -> dict[str, dict[str, Any]]:
        return SqliteStore._read_entries(self)  # type: ignore[arg-type]

    def _read_dynamics(self) -> dict[str, Any]:
        return SqliteStore._read_dynamics(self)  # type: ignore[arg-type]

    def stats(self) -> dict[str, int]:
        """Same counts as :meth:`SqliteStore.stats`, from a fresh read."""
        with self._mutex:
            try:
                with self._txn():
                    engine = _SqliteEngine(self)  # type: ignore[arg-type]
                    engine.refresh()
                    return engine.stats()
            except sqlite3.Error as exc:
                raise StoreError(f"{self.path}: cannot read store: "
                                 f"{exc}") from exc

    def outbox(self, after: int = 0, limit: int = 100) -> list[OutboxFact]:
        """Committed facts with ``seq > after``, oldest first."""
        with self._mutex:
            try:
                with self._txn() as db:
                    rows = db.execute(
                        "SELECT seq, kind, memory_key, at_ms, fact FROM outbox "
                        "WHERE seq > ? ORDER BY seq LIMIT ?",
                        (after, limit)).fetchall()
            except sqlite3.Error as exc:
                raise StoreError(f"{self.path}: cannot read outbox: "
                                 f"{exc}") from exc
        facts: list[OutboxFact] = []
        for seq, kind, key, at_ms, fact in rows:
            try:
                parsed = json.loads(fact)
            except (TypeError, ValueError) as exc:
                raise StoreError(f"{self.path}: corrupt outbox fact at seq "
                                 f"{seq}: {exc}") from exc
            if not isinstance(parsed, dict):
                raise StoreError(f"{self.path}: corrupt outbox fact at seq "
                                 f"{seq}: not a JSON object")
            facts.append(OutboxFact(seq, kind, key, at_ms, parsed))
        return facts

    def recall(self, query: str, limit: int = 8, *, zone: str | None = None,
               include_archive: bool = False,
               expansions: Mapping[str, Any] | None = None,
               labels: Iterable[str] | None = None,
               now: datetime | None = None,
               temporal: bool = False,
               time_anchor: date | datetime | str | None = None,
               created_after: str | None = None,
               created_before: str | None = None,
               updated_after: str | None = None,
               updated_before: str | None = None,
               include_superseded: bool = False,
               graph: bool = False,
               ) -> list[dict[str, Any]]:
        """Ranked hits with the same fields as :meth:`SqliteStore.recall`."""
        with self._mutex:
            try:
                with self._txn():
                    engine = _SqliteEngine(self)  # type: ignore[arg-type]
                    return engine.search(
                        query, limit=limit, zone=zone,
                        include_archive=include_archive, now=now,
                        expansions=expansions, labels=labels,
                        temporal=temporal, time_anchor=time_anchor,
                        created_after=created_after,
                        created_before=created_before,
                        updated_after=updated_after,
                        updated_before=updated_before,
                        include_superseded=include_superseded, graph=graph)
            except sqlite3.Error as exc:
                raise StoreError(f"{self.path}: cannot read store: "
                                 f"{exc}") from exc

    def read_doc(self, key: str) -> bytes | None:
        """The stored note bytes for ``key``, or None if no row has it."""
        with self._mutex:
            try:
                with self._txn() as db:
                    row = db.execute(
                        "SELECT doc FROM memories WHERE key = ?",
                        (key,)).fetchone()
            except sqlite3.Error as exc:
                raise StoreError(f"{self.path}: cannot read memory: "
                                 f"{exc}") from exc
        return None if row is None else bytes(row[0])
