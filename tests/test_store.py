"""The store seam: a SQLite file answers like the vault it replaces.

Parity runs the retrieval benchmark's fixed question set
(``benchmarks/retrieval``: 160 notes, 1,440 queries) against three stores
holding the same memories: the vault (:class:`FileStore`), a SQLite store
filled directly and a SQLite store migrated from the vault.
"""

from __future__ import annotations

import inspect
import json
import os
import random
import sqlite3
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

import birkin_mnemosyne
from birkin_mnemosyne import frontmatter, mnemosyne
from birkin_mnemosyne.label_frontmatter import scoring_text
from birkin_mnemosyne.memory import VaultMemory
from birkin_mnemosyne.mnemosyne import Mnemosyne, _entry_from_bytes
from birkin_mnemosyne.note_lifecycle import forget_note
from birkin_mnemosyne.store import (
    FileStore,
    MemoryExists,
    MemoryNotFound,
    MemoryStore,
    Source,
    SourceMissing,
    SqliteStore,
    StoreError,
    StoreLocked,
    StoreNotEmpty,
    migrate,
    parse_source_entry,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "retrieval"))

import retrieval_corpus as rc

REPO = Path(birkin_mnemosyne.__file__).resolve().parents[1]
T0 = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(days=3, hours=2)
ASKED_AT = T0 + timedelta(days=30)
TYPES = ("topic", "fact", "project", "person", "session")
SRC = Source("run-1", "person:ana", "org")
FIX = Source("run-2", "person:ben", "teams/support")
KILLS = 200


# -- the three stores ---------------------------------------------------------

def _fill(store: MemoryStore) -> list[str]:
    """The corpus in its fixed order, then corrections and removals at a
    later time, so use counts, zone counts and archived notes differ."""
    keys = []
    for i, note in enumerate(rc.corpus()):
        keys.append(store.remember(note.title, note.body, source=SRC,
                                   note_type=TYPES[i % len(TYPES)], now=T0).key)
    for key in keys[::7]:
        store.correct(key, f"Revised after review. {key}", source=FIX, now=T1)
    for key in keys[3::11]:
        store.forget(key, source=FIX, now=T1)
    return keys


@pytest.fixture(scope="module")
def stores(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("stores")
    files = FileStore(root / "vault")
    _fill(files)
    files.close()
    with SqliteStore(root / "direct" / "memory.db") as direct:
        _fill(direct)
    report = migrate(root / "vault", root / "migrated" / "memory.db", now=T1)
    assert report.refused == () and report.memories == len(rc.corpus())
    return {"files": root / "vault", "direct": root / "direct" / "memory.db",
            "migrated": root / "migrated" / "memory.db"}


def _ranked(store: MemoryStore, query: str, k: int) -> list[tuple[str, float]]:
    return [(h["slug"], h["score"])
            for h in store.recall(query, limit=k, now=ASKED_AT)]


def test_both_stores_are_memory_stores(tmp_path: Path) -> None:
    with SqliteStore(tmp_path / "memory.db") as store:
        assert isinstance(store, MemoryStore)
    assert isinstance(FileStore(tmp_path / "vault"), MemoryStore)


def test_parity_on_the_fixed_question_set(stores: dict[str, Path]) -> None:
    questions = rc.queries()
    assert len(questions) == 1440
    files = FileStore(stores["files"])
    with SqliteStore(stores["direct"]) as direct, \
            SqliteStore(stores["migrated"]) as migrated:
        differ = []
        answered = 0
        for n, q in enumerate(questions):
            k = 10 + len(q.siblings)
            want = _ranked(files, q.text, k)
            answered += bool(want)
            for name, store in (("direct", direct), ("migrated", migrated)):
                if _ranked(store, q.text, k) != want:
                    differ.append((n, name, q.text))
        assert differ == []
        assert answered > len(questions) * 0.9
        assert files.stats() == direct.stats() == migrated.stats()
        # archived memories answer only when asked for
        for store in (files, direct, migrated):
            assert store.recall("Revised after review", limit=200,
                                include_archive=True, now=ASKED_AT)


def _dump(path: Path) -> dict[str, Any]:
    db = sqlite3.connect(path)
    try:
        cols = [r[1] for r in db.execute("PRAGMA table_info(memories)")
                if r[1] not in ("id", "changed_ms")]
        memories = {row[0]: row for row in db.execute(
            f"SELECT {', '.join(cols)} FROM memories")}

        def by_key(sql: str) -> dict[str, list[tuple[Any, ...]]]:
            out: dict[str, list[tuple[Any, ...]]] = {}
            for key, *rest in db.execute(sql):
                out.setdefault(key, []).append(tuple(rest))
            return out

        return {
            "memories": memories,
            "terms": by_key("SELECT m.key, t.ord, t.term, t.tf FROM terms t "
                            "JOIN memories m ON m.id = t.memory_id "
                            "ORDER BY m.key, t.ord"),
            "uses": by_key("SELECT m.key, u.strength, u.stability, "
                           "u.access_count, u.last_access FROM uses u "
                           "JOIN memories m ON m.id = u.memory_id"),
            "sources": by_key("SELECT m.key, s.n, s.entry, s.run, s.person, "
                              "s.scope, s.at_ms FROM sources s JOIN memories m "
                              "ON m.id = s.memory_id ORDER BY m.key, s.n"),
            "zones": sorted(db.execute("SELECT * FROM zone_uses")),
        }
    finally:
        db.close()


def test_migrated_store_equals_a_store_filled_directly(
        stores: dict[str, Path]) -> None:
    direct, migrated = _dump(stores["direct"]), _dump(stores["migrated"])
    assert direct["memories"].keys() == migrated["memories"].keys()
    for part in ("memories", "terms", "uses", "sources", "zones"):
        assert direct[part] == migrated[part], part
    assert len(direct["memories"]) == 160
    assert len(direct["uses"]) == 160


def test_migrate_keeps_the_vault_order_and_stages_one_fact_each(
        stores: dict[str, Path]) -> None:
    order = list(Mnemosyne(stores["files"], semantic=False).entries())
    db = sqlite3.connect(stores["migrated"])
    try:
        assert [k for (k,) in db.execute(
            "SELECT key FROM memories ORDER BY id")] == order
        facts = [json.loads(f) for (f,) in db.execute(
            "SELECT fact FROM outbox ORDER BY seq")]
    finally:
        db.close()
    assert [f["key"] for f in facts] == order
    assert {f["kind"] for f in facts} == {"remember"}
    assert {f["via"] for f in facts} == {"migrate"}


def test_outbox_stages_every_change(stores: dict[str, Path]) -> None:
    with SqliteStore(stores["direct"]) as store:
        facts = store.outbox(limit=10_000)
    kinds = [f.kind for f in facts]
    assert kinds.count("remember") == 160
    assert kinds.count("correct") == len(range(0, 160, 7))
    assert kinds.count("forget") >= 1
    assert [f.seq for f in facts] == sorted(f.seq for f in facts)
    assert all(f.fact["source_run"] and f.fact["source_person"]
               and f.fact["scope"] for f in facts)
    assert all(f.fact["version"] >= 1 and len(f.fact["sha256"]) == 64
               for f in facts)


# -- sources --------------------------------------------------------------------

MISSING = (None, Source("", "person:ana", "org"), Source("run-1", " ", "org"),
           Source("run-1", "person:ana", ""))


@pytest.mark.parametrize("source", MISSING)
def test_memory_without_a_source_is_refused(tmp_path: Path,
                                            source: Source | None) -> None:
    files = FileStore(tmp_path / "vault")
    with SqliteStore(tmp_path / "memory.db") as sqlite:
        for store in (files, sqlite):
            with pytest.raises(SourceMissing) as err:
                store.remember("Unsourced", "no origin", source=source)
            assert err.value.code == "E_SOURCE_MISSING"
            assert str(err.value).startswith("E_SOURCE_MISSING")
            assert store.stats()["notes"] == 0
        assert sqlite.outbox() == []
    assert not list((tmp_path / "vault").rglob("*.md"))
    db = sqlite3.connect(tmp_path / "memory.db")
    try:
        assert db.execute("SELECT count(*) FROM memories").fetchone() == (0,)
    finally:
        db.close()


def test_correction_and_removal_without_a_source_change_nothing(
        tmp_path: Path) -> None:
    files = FileStore(tmp_path / "vault")
    with SqliteStore(tmp_path / "memory.db") as sqlite:
        for store in (files, sqlite):
            key = store.remember("Sourced", "kept as written", source=SRC,
                                 now=T0).key
            with pytest.raises(SourceMissing):
                store.correct(key, "changed", source=None)
            with pytest.raises(SourceMissing):
                store.forget(key, source=Source("run", "", "org"))
            assert [h["slug"] for h in store.recall("kept written",
                                                    now=T1)] == [key]
        assert [f.kind for f in sqlite.outbox()] == ["remember"]


def test_a_row_without_a_source_cannot_be_written(tmp_path: Path) -> None:
    SqliteStore(tmp_path / "memory.db").close()
    db = sqlite3.connect(tmp_path / "memory.db")
    try:
        cols = [r[1] for r in db.execute("PRAGMA table_info(memories)")
                if r[1] != "id"]
        row = {c: "x" for c in cols}
        row.update(doc=b"", confidence=0.5, doclen=0, version=1,
                   created_ms=0, changed_ms=0, source_person="  ")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(f"INSERT INTO memories ({', '.join(row)}) VALUES "
                       f"({', '.join('?' for _ in row)})", tuple(row.values()))
    finally:
        db.close()


def test_source_entries_round_trip_through_the_note() -> None:
    odd = Source('run "7", [b]', "person:한국어\nx", "teams/a&b=c")
    entry = odd.entry(1234)
    assert "\n" not in entry and '"' not in entry
    meta, _ = frontmatter.parse(f'---\nsources: ["{entry}", "https://e.x"]\n---\n')
    assert parse_source_entry(meta["sources"][0]) == (odd, 1234)
    assert parse_source_entry(meta["sources"][1]) is None
    assert parse_source_entry("mnemosyne-source:run=a&person=b") is None


def test_migrate_leaves_unsourced_notes_unless_given_a_default(
        tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    mem = VaultMemory({"vault_path": str(vault)})
    mem.write_note("Legacy note", "written before sources", note_type="fact")
    mem.write_note("Cited note", "has a link", source="https://example.org/a")
    (vault / "Hand note.md").write_text("A note without a header.\n",
                                        encoding="utf-8")
    report = migrate(vault, tmp_path / "a.db")
    assert report.memories == 0
    assert sorted(report.refused) == ["Hand note", "cited-note", "legacy-note"]
    report = migrate(vault, tmp_path / "b.db", default_source=FIX)
    assert report.refused == () and report.memories == 3
    assert report.sources == 1   # the link stays a source entry of its note
    files = FileStore(vault)
    with SqliteStore(tmp_path / "b.db") as store:
        hits = store.recall("note", now=T1)
        assert {(h["slug"], h["title"]) for h in hits} == {
            ("cited-note", "Cited note"), ("legacy-note", "Legacy note"),
            ("Hand note", "Hand note")}
        assert hits == files.recall("note", now=T1)
    with pytest.raises(StoreNotEmpty):
        migrate(vault, tmp_path / "b.db", default_source=FIX)


def test_migrate_writes_nothing_into_the_vault(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "knowledge").mkdir(parents=True)
    (vault / "knowledge" / "hand-made.md").write_text("Plain.\n", encoding="utf-8")
    (vault / ".mnemosyne-index.json").write_text("{}", encoding="utf-8")   # old cache

    def snapshot() -> dict[str, Any]:
        return {p.relative_to(vault).as_posix():
                (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in vault.rglob("*")}

    before = snapshot()
    assert migrate(vault, tmp_path / "memory.db", default_source=FIX).memories == 1
    assert snapshot() == before


def test_migrate_stops_at_a_note_it_cannot_read(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    for name in ("open", "held"):
        (vault / f"{name}.md").write_text(f"{name}\n", encoding="utf-8")
    parse = mnemosyne._note_entry
    monkeypatch.setattr(mnemosyne, "_note_entry", lambda path, rel: (
        None if rel == "held.md" else parse(path, rel)))
    with pytest.raises(StoreError, match=r"held\.md"):
        migrate(vault, tmp_path / "memory.db", default_source=FIX)
    with SqliteStore(tmp_path / "memory.db") as store:
        assert store.stats()["notes"] == 0


# -- one transaction per change -------------------------------------------------

class _CommitFailsOnce:
    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db
        self._failed = False

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        if sql == "COMMIT" and not self._failed:
            self._failed = True
            raise sqlite3.OperationalError("disk I/O error")
        return self._db.execute(sql, *args)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._db, name)


def test_a_failed_commit_leaves_the_store_usable(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with SqliteStore(tmp_path / "memory.db") as store:
        assert store.stats()["notes"] == 0   # load first: the write is the next commit
        monkeypatch.setattr(store, "_db", _CommitFailsOnce(store._db))
        with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
            store.remember("Lost", "never stored", source=SRC, now=T0)
        key = store.remember("Kept", "stored", source=SRC, now=T0).key
        assert [f.key for f in store.outbox()] == [key]
        assert store.stats()["notes"] == 1


def test_a_change_and_its_fact_commit_together(tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch
                                               ) -> None:
    with SqliteStore(tmp_path / "memory.db") as store:
        key = store.remember("Kept", "first words", source=SRC, now=T0).key

        def refuse(*_args: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(SqliteStore, "_stage", staticmethod(refuse))
        with pytest.raises(OSError):
            store.remember("Lost", "never stored", source=SRC, now=T1)
        with pytest.raises(OSError):
            store.correct(key, "never stored", source=FIX, now=T1)
        monkeypatch.undo()
        assert store.stats()["notes"] == 1
        assert store.recall("never stored", now=T1) == []
        assert [f.kind for f in store.outbox()] == ["remember"]
    with SqliteStore(tmp_path / "memory.db") as store:
        assert store.recall("never stored", now=T1) == []
        assert store.correct(key, "second words", source=FIX,
                             expected_version=1, now=T1).version == 2


def test_both_stores_refuse_the_same_operations(tmp_path: Path) -> None:
    files = FileStore(tmp_path / "vault")
    with SqliteStore(tmp_path / "memory.db") as sqlite:
        for store in (files, sqlite):
            store.remember("Taste", "likes tea", source=SRC,
                           note_type="preference", now=T0)
            store.remember("Other", "plain fact", source=SRC, now=T0)
            with pytest.raises(MemoryExists):
                store.remember("Taste", "again", source=SRC, now=T0)
            with pytest.raises(MemoryNotFound):
                store.correct("missing", "x", source=SRC, now=T0)
            assert store.forget("taste", source=SRC, now=T1) is False  # protected
            assert store.forget("missing", source=SRC, now=T1) is False
            assert store.forget("other", source=SRC, now=T1) is True
            assert store.forget("other", source=SRC, now=T1) is False
            with pytest.raises(MemoryNotFound):
                store.correct("other", "x", source=SRC, now=T1)


# -- crashes and writers ----------------------------------------------------------

_WRITER = textwrap.dedent("""
    import random, sys
    from datetime import datetime, timezone
    from birkin_mnemosyne.store import Source, SqliteStore

    store = SqliteStore(sys.argv[1])
    seed = int(sys.argv[2])
    rng = random.Random(seed)
    src = Source(f"run-{seed}", "person:kill", "org")
    words = "alpha beta gamma delta ingress dns cache 메모리 기억 記憶".split()
    print("ready", flush=True)
    i = 0
    while True:
        i += 1
        body = " ".join(rng.choice(words) for _ in range(rng.randint(3, 30)))
        live = [k for (k,) in store._db.execute(
            "SELECT key FROM memories WHERE zone NOT LIKE '\\\\_archive%' "
            "ESCAPE '\\\\'")]
        op = rng.random()
        if i == 1 or op < 0.6 or len(live) < 3:
            store.remember(f"kill {seed} {i}", body, source=src)
        elif op < 0.9:
            store.correct(rng.choice(live), body, source=src)
        else:
            store.forget(rng.choice(live), source=src)
        if i == 1:
            print("wrote", flush=True)
""")


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(REPO)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    return env


def _check(store: SqliteStore, after: int) -> int:
    """The file is whole and every change committed with its fact; rows
    touched since ``after`` still match their note bytes. Returns the last
    staged seq."""
    db = store._db
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    bad = db.execute("""
        SELECT m.key FROM memories m
        WHERE (SELECT count(*) FROM outbox o WHERE o.memory_key = m.key
               AND o.kind = 'remember') <> 1
           OR (SELECT count(*) FROM outbox o WHERE o.memory_key = m.key
               AND o.kind = 'correct') <> m.version - 1
           OR (SELECT count(*) FROM outbox o WHERE o.memory_key = m.key
               AND o.kind = 'forget') <> (m.zone LIKE '\\_archive%' ESCAPE '\\')
           OR NOT EXISTS (SELECT 1 FROM uses u WHERE u.memory_id = m.id)
           OR NOT EXISTS (SELECT 1 FROM sources s WHERE s.memory_id = m.id)
    """).fetchall()
    assert bad == []
    orphans = db.execute("SELECT count(*) FROM outbox o WHERE NOT EXISTS "
                         "(SELECT 1 FROM memories m WHERE m.key = o.memory_key)")
    assert orphans.fetchone() == (0,)
    touched = {k for (k,) in db.execute(
        "SELECT DISTINCT memory_key FROM outbox WHERE seq > ?", (after,))}
    entries = store._engine.entries()
    for key in touched:
        doc, rel, version = db.execute(
            "SELECT doc, rel, version FROM memories WHERE key = ?",
            (key,)).fetchone()
        fresh = _entry_from_bytes(bytes(doc), rel, 0.0, len(doc))
        kept = dict(entries[key])
        assert {k: v for k, v in kept.items() if k != "mtime"} == {
            k: v for k, v in fresh.items() if k != "mtime"}
        meta = frontmatter.parse(scoring_text(bytes(doc)))[0]
        assert int(meta["version"]) == version
        assert [e for (e,) in db.execute(
            "SELECT s.entry FROM sources s JOIN memories m ON m.id = s.memory_id "
            "WHERE m.key = ? ORDER BY s.n", (key,))] == meta["sources"]
    assert store.stats()["notes"] == len(entries)
    (last,) = db.execute("SELECT coalesce(max(seq), 0) FROM outbox").fetchone()
    return int(last)


def _reopen(path: Path) -> SqliteStore:
    """Open after a kill; Windows may drop a dead process's lock a moment
    after the process is gone."""
    deadline = time.monotonic() + 5
    while True:
        try:
            return SqliteStore(path)
        except StoreLocked:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.02)


def test_store_survives_kills_during_writes(tmp_path: Path) -> None:
    db_path = tmp_path / "people" / "p1" / "memory.db"
    script = tmp_path / "writer.py"
    script.write_text(_WRITER, encoding="utf-8")
    rng = random.Random(30)
    env = _child_env()
    seq = 0
    wrote = 0
    for n in range(KILLS):
        proc = subprocess.Popen(
            [sys.executable, str(script), str(db_path), str(n)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        try:
            assert proc.stdout is not None
            line = proc.stdout.readline()
            assert line.strip() == b"ready", proc.stderr.read() if proc.stderr else b""
            if n % 2:   # every other kill falls after a commit, however slow the machine
                assert proc.stdout.readline().strip() == b"wrote"
            time.sleep(rng.uniform(0.0, 0.03))
        finally:
            proc.kill()
            _, err = proc.communicate()
        assert proc.returncode != 0
        assert b"Traceback" not in err, err.decode(errors="replace")
        with _reopen(db_path) as store:
            last = _check(store, seq)
        wrote += last > seq
        seq = last
    assert wrote >= KILLS // 2


_HOLDER = textwrap.dedent("""
    import sys
    from birkin_mnemosyne.store import SqliteStore, StoreLocked

    try:
        store = SqliteStore(sys.argv[1])
    except StoreLocked as exc:
        print(exc.code, flush=True)
        sys.exit(3)
    print("holding", flush=True)
    sys.stdin.read()
    store.close()
""")


def test_two_processes_cannot_open_one_file_for_writing(tmp_path: Path) -> None:
    db_path = tmp_path / "org" / "memory.db"
    script = tmp_path / "holder.py"
    script.write_text(_HOLDER, encoding="utf-8")
    holder = subprocess.Popen([sys.executable, str(script), str(db_path)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              env=_child_env())
    try:
        assert holder.stdout is not None and holder.stdin is not None
        assert holder.stdout.readline().strip() == b"holding"
        with pytest.raises(StoreLocked) as err:
            SqliteStore(db_path)
        assert err.value.code == "E_STORE_LOCKED"
        assert str(db_path) in str(err.value)
    finally:
        holder.communicate(b"", timeout=30)
    assert holder.returncode == 0
    with SqliteStore(db_path) as store:
        # this process now holds it: a second open here and another
        # process are both refused
        with pytest.raises(StoreLocked):
            SqliteStore(db_path)
        other = subprocess.run([sys.executable, str(script), str(db_path)],
                               input=b"", capture_output=True, env=_child_env(),
                               timeout=60, check=False)
        assert other.returncode == 3
        assert other.stdout.strip() == b"E_STORE_LOCKED"
        store.remember("Still mine", "the holder can write", source=SRC)
    with SqliteStore(db_path) as store:
        assert store.stats()["notes"] == 1


def test_a_closed_store_refuses_writes(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "memory.db")
    store.close()
    store.close()
    with pytest.raises(Exception, match="closed"):
        store.remember("Late", "after close", source=SRC)


# -- the public calls ----------------------------------------------------------------

def test_the_public_calls_are_unchanged() -> None:
    assert str(inspect.signature(VaultMemory.write_note)) == (
        "(self, title: 'str', body: 'str', *, note_type: 'str' = 'topic', "
        "tags: 'list[str] | None' = None, labels: 'list[str] | None' = None, "
        "links: 'list[str] | None' = None, confidence: 'float' = 0.7, "
        "source: 'str | None' = None, append: 'bool' = False, "
        "ttl_days: 'int | None' = None, polarity: 'str | None' = None, "
        "zone: 'str | None' = None, expected_version: 'int | None' = None"
        ") -> 'Path'")
    assert str(inspect.signature(Mnemosyne.search)) == (
        "(self, query: 'str', limit: 'int' = 8, zone: 'str | None' = None, "
        "include_archive: 'bool' = False, now: 'datetime | None' = None, "
        "expansions: 'Mapping[str, Any] | None' = None, "
        "labels: 'Iterable[str] | None' = None, temporal: 'bool' = False, "
        "time_anchor: 'date | datetime | str | None' = None, "
        "created_after: 'str | None' = None, created_before: 'str | None' = None, "
        "updated_after: 'str | None' = None, updated_before: 'str | None' = None, "
        "include_superseded: 'bool' = False, "
        "graph: 'bool' = False) -> 'list[dict[str, Any]]'")
    assert str(inspect.signature(Mnemosyne.stats)) == (
        "(self) -> 'dict[str, int]'")
    assert str(inspect.signature(forget_note)) == (
        "(dex: 'Mnemosyne', key: 'str', *, reason: 'str' = '', "
        "confirm: 'bool' = False) -> 'MutationResult'")


def test_write_note_still_writes_what_it_wrote(tmp_path: Path) -> None:
    """``write_note`` now composes through the shared helper; its bytes are
    the ones a vault always got (fixed clock, so the dates are known)."""
    mem = VaultMemory({"vault_path": str(tmp_path)})
    path = mem._write_note("Pinned bytes", "Body text.", source="s1",
                           tags=["a"], now=T0)
    assert path.read_text(encoding="utf-8") == (
        '---\ntitle: "Pinned bytes"\ntype: topic\ncreated: 2026-01-01\n'
        "updated: 2026-01-01\nconfidence: 0.7\npolarity: positive\n"
        'version: 1\nsources: ["s1"]\ntags: ["a"]\n'
        'labels: ["date:2026-01-01", "type:topic", "zone:knowledge"]\n'
        "---\n\nBody text.\n")
    mem._write_note("Pinned bytes", "More.", append=True, now=T1)
    meta, body = frontmatter.parse(path.read_text(encoding="utf-8"))
    assert meta["version"] == 2 and meta["created"] == "2026-01-01"
    assert meta["updated"] == "2026-01-04" and body.strip() == "Body text.\n\nMore."


def test_a_reader_follows_the_outbox_while_the_writer_is_open(
        tmp_path: Path) -> None:
    path = tmp_path / "org" / "memory.db"
    with SqliteStore(path) as store:
        store.remember("First", "one", source=SRC, now=T0)
        reader = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        try:
            seen = reader.execute("SELECT seq, kind FROM outbox").fetchall()
            store.remember("Second", "two", source=SRC, now=T0)
            after = reader.execute("SELECT seq, kind FROM outbox WHERE seq > ?",
                                   (seen[-1][0],)).fetchall()
            with pytest.raises(sqlite3.OperationalError):
                reader.execute("DELETE FROM outbox")
        finally:
            reader.close()
    assert seen == [(1, "remember")] and after == [(2, "remember")]


def test_a_symlink_to_the_file_shares_its_writer_lock(tmp_path: Path) -> None:
    alias = tmp_path / "alias.db"
    try:
        alias.symlink_to(tmp_path / "memory.db")
    except OSError:
        pytest.skip("symlinks unavailable")
    with SqliteStore(tmp_path / "memory.db"):
        with pytest.raises(StoreLocked):
            SqliteStore(alias)
