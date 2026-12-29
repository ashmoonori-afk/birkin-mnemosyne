"""The SQLite store reached from ``mnemosyne store ...``.

The read-only commands are proved through real CLI subprocesses, including
while a ``SqliteStore`` writer is open in this process. Migration is checked
against the library report and the unchanged vault.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from test_cli_vault_resolution import run_cli

from birkin_mnemosyne.memory import VaultMemory
from birkin_mnemosyne.store import (
    FileStore,
    ReadOnlySqliteStore,
    Source,
    SqliteStore,
    StoreError,
    StoreNotEmpty,
    migrate,
)

T0 = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(days=3)
SRC = Source("run-42", "person:ana", "org")
ALT = Source("run-7", "person:ben", "teams/support")


def _snapshot(root: Path) -> dict[str, tuple[int, bytes | None]]:
    return {
        path.relative_to(root).as_posix():
            (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
        for path in sorted(root.rglob("*"))
    }


def _seeded_vault(root: Path, *, unsourced: bool = False) -> Path:
    vault = root / "vault"
    with FileStore(vault) as files:
        files.remember("Ingress DNS", "external-dns writes the records.",
                       source=SRC, zone="devops", now=T0)
        files.remember("Release checklist",
                       "Run the release checklist before deploy.",
                       source=SRC, note_type="project", now=T0)
    if unsourced:
        (vault / "legacy.md").write_text(
            "A hand note without a header.\n", encoding="utf-8")
    return vault


def _rows(db: Path, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
    connection = sqlite3.connect(db)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def _execute(db: Path, sql: str, params: tuple[Any, ...] = ()) -> None:
    connection = sqlite3.connect(db)
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


def _outbox_json(fact: Any) -> dict[str, Any]:
    return {"seq": fact.seq, "kind": fact.kind, "key": fact.key,
            "at_ms": fact.at_ms, "fact": fact.fact}


def _json(result: Any, code: int = 0) -> Any:
    assert result.returncode == code, result.stderr
    return json.loads(result.stdout)


def test_cli_migrate_reports_fields_refused_and_default_source(
        tmp_path: Path) -> None:
    vault = _seeded_vault(tmp_path, unsourced=True)
    before = _snapshot(vault)
    refused_db = tmp_path / "refused.db"

    result = run_cli("store", "migrate", str(vault), str(refused_db),
                     cwd=tmp_path)

    assert result.returncode == 1, result.stderr
    payload = json.loads(result.stdout)
    assert set(payload) == {"memories", "terms", "uses", "zones", "sources",
                            "facts", "refused", "database"}
    assert payload["memories"] == 2 and payload["facts"] == 2
    assert payload["sources"] == 2 and payload["refused"] == ["legacy"]
    assert payload["terms"] > 0 and payload["uses"] >= 0
    assert payload["zones"] >= 1
    assert payload["database"] == str(refused_db.resolve())
    assert _snapshot(vault) == before

    # stats and outbox of the migrated store agree with the library writer.
    with SqliteStore(refused_db) as store:
        stats = store.stats()
        facts = store.outbox(limit=1000)
    assert stats["notes"] == 2
    stat_result = run_cli("store", "stats", str(refused_db), cwd=tmp_path)
    assert _json(stat_result) == stats
    outbox_result = run_cli("store", "outbox", str(refused_db), cwd=tmp_path)
    printed = _json(outbox_result)
    assert printed == [_outbox_json(fact) for fact in facts]
    assert all(fact["kind"] == "remember" and fact["fact"]["via"] == "migrate"
               for fact in printed)
    assert "legacy" not in {fact["key"] for fact in printed}

    full_db = tmp_path / "full.db"
    full = run_cli("store", "migrate", str(vault), str(full_db),
                   "--default-source", "run-42:person:ana:org", cwd=tmp_path)
    full_payload = _json(full)
    assert full_payload["refused"] == [] and full_payload["memories"] == 3
    assert full_payload["facts"] == 3 and full_payload["sources"] == 2
    assert _snapshot(vault) == before
    row, = _rows(full_db, "SELECT source_run, source_person, scope FROM "
                          "memories WHERE key = 'legacy'")
    assert row == (SRC.run, SRC.person, SRC.scope)


def test_cli_migrate_can_fill_an_empty_store_but_refuses_a_non_empty_one(
        tmp_path: Path) -> None:
    vault = _seeded_vault(tmp_path)
    db = tmp_path / "memory.db"
    with SqliteStore(db):
        pass   # an initialized store that holds no memories

    first = run_cli("store", "migrate", str(vault), str(db), cwd=tmp_path)
    assert _json(first)["memories"] == 2

    with ReadOnlySqliteStore(db) as reader:
        stats_before = reader.stats()
        facts_before = reader.outbox(limit=1000)
    refused = run_cli("store", "migrate", str(vault), str(db), cwd=tmp_path)
    assert refused.returncode == 2
    assert b"E_STORE_NOT_EMPTY" in refused.stderr
    assert b"already holds memories" in refused.stderr
    assert refused.stdout == b""
    with ReadOnlySqliteStore(db) as reader:
        assert reader.stats() == stats_before
        assert reader.outbox(limit=1000) == facts_before

    garbage = tmp_path / "garbage.db"
    garbage.write_bytes(b"this is not a sqlite database")
    broken = run_cli("store", "migrate", str(vault), str(garbage),
                     cwd=tmp_path)
    assert broken.returncode == 2
    assert b"E_STORE" in broken.stderr
    assert garbage.read_bytes() == b"this is not a sqlite database"


def test_cli_migrate_missing_vault_and_bad_default_source_write_nothing(
        tmp_path: Path) -> None:
    vault = _seeded_vault(tmp_path)
    before = _snapshot(vault)
    missing = tmp_path / "missing-vault"
    destination = tmp_path / "out" / "memory.db"

    result = run_cli("store", "migrate", str(missing), str(destination),
                     cwd=tmp_path)
    assert result.returncode == 2
    assert b"no vault at" in result.stderr
    assert str(missing).encode("utf-8") in result.stderr
    assert not missing.exists() and not destination.parent.exists()

    for number, bad in enumerate(("no-colons", "run:person:", " :person:scope",
                                  "run::scope", "run:person:org:")):
        dest = tmp_path / "bad" / f"{number}.db"
        refused = run_cli("store", "migrate", str(vault), str(dest),
                          "--default-source", bad, cwd=tmp_path)
        assert refused.returncode == 2, (bad, refused.stdout, refused.stderr)
        assert b"--default-source" in refused.stderr
        assert b"RUN:PERSON:SCOPE" in refused.stderr
        assert not dest.parent.exists() and not dest.exists()
    assert _snapshot(vault) == before


def test_cli_stats_and_outbox_match_the_writer_on_empty_and_fresh_stores(
        tmp_path: Path) -> None:
    empty_db = tmp_path / "empty.db"
    with SqliteStore(empty_db) as store:
        empty_stats = store.stats()
        empty_facts = store.outbox()
    assert empty_stats == {"notes": 0, "zones": 0, "terms": 0, "stale": 0}
    assert empty_facts == []
    assert _json(run_cli("store", "stats", str(empty_db), cwd=tmp_path)) == \
        empty_stats
    assert _json(run_cli("store", "outbox", str(empty_db), cwd=tmp_path)) == []

    fresh_db = tmp_path / "fresh.db"
    with SqliteStore(fresh_db) as store:
        store.remember("Alpha", "alpha body", source=SRC, now=T0)
        store.remember("Beta", "beta body", source=SRC, now=T0)
        expected_stats = store.stats()
        expected_facts = store.outbox(limit=1000)
    assert expected_stats["notes"] == 2
    assert _json(run_cli("store", "stats", str(fresh_db), cwd=tmp_path)) == \
        expected_stats
    printed = _json(run_cli("store", "outbox", str(fresh_db), cwd=tmp_path))
    assert printed == [_outbox_json(fact) for fact in expected_facts]
    assert set(printed[0]) == {"seq", "kind", "key", "at_ms", "fact"}


def test_cli_outbox_after_limit_order_and_invalid_bounds(tmp_path: Path) -> None:
    db = tmp_path / "memory.db"
    with SqliteStore(db) as store:
        alpha = store.remember("Alpha", "alpha body", source=SRC, now=T0)
        store.remember("Beta", "beta body", source=SRC, now=T0)
        store.correct(alpha.key, "alpha revised", source=ALT, now=T1)
        store.remember("Gamma", "gamma body", source=SRC, now=T1)
        expected = store.outbox(limit=1000)
    assert [fact.seq for fact in expected] == [1, 2, 3, 4]
    assert [fact.kind for fact in expected] == [
        "remember", "remember", "correct", "remember"]

    default = _json(run_cli("store", "outbox", str(db), cwd=tmp_path))
    assert default == [_outbox_json(fact) for fact in expected]

    middle = _json(run_cli("store", "outbox", str(db), "--after", "2",
                           "--limit", "2", cwd=tmp_path))
    assert [fact["seq"] for fact in middle] == [3, 4]
    assert [fact["kind"] for fact in middle] == ["correct", "remember"]
    assert middle[0]["key"] == "alpha" and middle[0]["fact"]["version"] == 2

    tail = _json(run_cli("store", "outbox", str(db), "--after", "2",
                         cwd=tmp_path))
    assert [fact["seq"] for fact in tail] == [3, 4]
    assert _json(run_cli("store", "outbox", str(db), "--after", "4",
                         cwd=tmp_path)) == []
    one = _json(run_cli("store", "outbox", str(db), "--limit", "1",
                        cwd=tmp_path))
    assert [fact["seq"] for fact in one] == [1]

    for flag, value, message in (
        ("--after", "-1", b"--after must be 0 or more"),
        ("--limit", "0", b"--limit must be 1 or more"),
        ("--limit", "-3", b"--limit must be 1 or more"),
    ):
        bad = run_cli("store", "outbox", str(db), flag, value, cwd=tmp_path)
        assert bad.returncode == 2 and message in bad.stderr
    not_int = run_cli("store", "outbox", str(db), "--after", "abc",
                      cwd=tmp_path)
    assert not_int.returncode == 2


def test_cli_read_only_commands_leave_a_closed_store_unchanged(
        tmp_path: Path) -> None:
    db = tmp_path / "memory.db"
    with SqliteStore(db) as store:
        store.remember("Ingress DNS", "external-dns writes the records.",
                       source=SRC, zone="devops", now=T0)
    for suffix in ("-wal", "-shm"):
        assert not db.with_name(db.name + suffix).exists()
    before = _snapshot(tmp_path)

    for arguments in (("stats", str(db)), ("outbox", str(db)),
                      ("search", str(db), "external-dns")):
        result = run_cli("store", *arguments, cwd=tmp_path)
        assert result.returncode == 0, (arguments, result.stderr)
        assert result.stdout.strip()

    assert _snapshot(tmp_path) == before
    for suffix in ("-wal", "-shm"):
        assert not db.with_name(db.name + suffix).exists()


def test_cli_missing_corrupt_uninitialized_and_wrong_schema_databases_exit_two(
        tmp_path: Path) -> None:
    missing = tmp_path / "absent" / "memory.db"
    for tail in (("stats", str(missing)), ("outbox", str(missing)),
                 ("search", str(missing), "query")):
        result = run_cli("store", *tail, cwd=tmp_path)
        assert result.returncode == 2
        assert b"store not found" in result.stderr
        assert not missing.parent.exists()

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is not a sqlite database")
    before_corrupt = _snapshot(tmp_path)
    for tail in (("stats", str(corrupt)), ("outbox", str(corrupt)),
                 ("search", str(corrupt), "query")):
        result = run_cli("store", *tail, cwd=tmp_path)
        assert result.returncode == 2
        assert b"not a readable Mnemosyne store" in result.stderr
    assert _snapshot(tmp_path) == before_corrupt

    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    before_empty = _snapshot(tmp_path)
    result = run_cli("store", "stats", str(empty), cwd=tmp_path)
    assert result.returncode == 2
    assert b"not an initialized Mnemosyne store" in result.stderr
    assert _snapshot(tmp_path) == before_empty

    foreign = tmp_path / "foreign.db"
    connection = sqlite3.connect(foreign)
    try:
        connection.execute("CREATE TABLE other (x INTEGER)")
        connection.commit()
    finally:
        connection.close()
    before_foreign = _snapshot(tmp_path)
    result = run_cli("store", "stats", str(foreign), cwd=tmp_path)
    assert result.returncode == 2
    assert b"not an initialized Mnemosyne store" in result.stderr
    assert b"missing tables" in result.stderr
    assert _snapshot(tmp_path) == before_foreign

    wrong = tmp_path / "wrong.db"
    with SqliteStore(wrong) as store:
        store.remember("Note", "body", source=SRC, now=T0)
    _execute(wrong, "UPDATE meta SET value = '999' WHERE name = 'schema'")
    before_wrong = _snapshot(tmp_path)
    result = run_cli("store", "stats", str(wrong), cwd=tmp_path)
    assert result.returncode == 2
    assert b"schema 999" in result.stderr and b"reads 1" in result.stderr
    assert _snapshot(tmp_path) == before_wrong


def test_cli_read_only_commands_work_while_a_writer_is_open(
        tmp_path: Path) -> None:
    db = tmp_path / "memory.db"
    with SqliteStore(db) as writer:
        writer.remember("First memory", "alpha ingress dns", source=SRC, now=T0)
        with ReadOnlySqliteStore(db) as reader:
            assert reader.stats() == writer.stats()
            assert [fact.key for fact in reader.outbox()] == ["first-memory"]

        stat_result = run_cli("store", "stats", str(db), cwd=tmp_path)
        assert _json(stat_result) == writer.stats()
        outbox_result = run_cli("store", "outbox", str(db), "--limit", "10",
                                cwd=tmp_path)
        assert [fact["key"] for fact in _json(outbox_result)] == \
            ["first-memory"]

        writer.remember("Second memory", "beta ingress dns", source=ALT,
                        now=T1)
        with ReadOnlySqliteStore(db) as reader:
            assert reader.stats() == writer.stats()
            assert reader.stats()["notes"] == 2
            facts = reader.outbox()
            assert [fact.key for fact in facts] == [
                "first-memory", "second-memory"]
            hits = reader.recall("ingress", limit=8)
        assert [hit["slug"] for hit in hits] == [
            hit["slug"] for hit in writer.recall("ingress", limit=8)]

        search_result = run_cli("store", "search", str(db), "ingress",
                                cwd=tmp_path)
        found = {hit["slug"] for hit in _json(search_result)["results"]}
        assert found >= {"first-memory", "second-memory"}
        later_stat = run_cli("store", "stats", str(db), cwd=tmp_path)
        assert _json(later_stat) == writer.stats()

        writer.remember("Third memory", "gamma ingress dns", source=SRC, now=T1)
    with SqliteStore(db) as reopened:
        assert reopened.stats()["notes"] == 3


def test_cli_search_returns_mcp_shaped_hits_and_validates_limit(
        tmp_path: Path) -> None:
    db = tmp_path / "memory.db"
    with SqliteStore(db) as store:
        store.remember("Ingress DNS",
                       "nginx ingress resolves service dns; allow HTTPS "
                       "through the firewall.", source=SRC, zone="devops",
                       now=T0)
        store.remember("Release checklist",
                       "Run the release checklist before deploy; ingress "
                       "stays unchanged.", source=SRC, note_type="project",
                       now=T0)
        expected = [hit["slug"] for hit in store.recall("ingress", limit=8)]

    result = run_cli("store", "search", str(db), "ingress", cwd=tmp_path)
    payload = _json(result)
    assert set(payload) == {"results"}
    results = payload["results"]
    assert [hit["slug"] for hit in results] == expected
    truth = {"slug", "title", "zone", "type", "polarity", "updated", "labels",
             "snippet", "related"}
    assert all(set(hit) == truth for hit in results)
    hit = next(item for item in results if item["slug"] == "ingress-dns")
    assert hit["title"] == "Ingress DNS" and hit["zone"] == "devops"
    assert hit["type"] == "topic" and "ingress" in hit["snippet"].lower()

    limited = _json(run_cli("store", "search", str(db), "ingress",
                            "--limit", "1", cwd=tmp_path))["results"]
    assert len(limited) == 1 and limited[0]["slug"] == expected[0]
    assert _json(run_cli("store", "search", str(db), "zzzznotfound",
                         cwd=tmp_path)) == {"results": []}
    for bad in ("0", "51"):
        refused = run_cli("store", "search", str(db), "ingress", "--limit",
                          bad, cwd=tmp_path)
        assert refused.returncode == 2
        assert b"--limit must be between 1 and 50" in refused.stderr


def test_library_readonly_store_matches_writer_and_validates_files(
        tmp_path: Path) -> None:
    db = tmp_path / "memory.db"
    with SqliteStore(db) as writer:
        writer.remember("First", "alpha ingress dns", source=SRC, now=T0)
        writer.remember("Second", "beta ingress dns", source=ALT, now=T1)
        expected_stats = writer.stats()
        expected_facts = writer.outbox(limit=1000)
        expected_hits = [
            hit["slug"] for hit in writer.recall("ingress", limit=8)]

    with ReadOnlySqliteStore(db) as reader:
        assert reader.stats() == expected_stats
        assert reader.outbox(limit=1000) == expected_facts
        assert [hit["slug"] for hit in reader.recall("ingress", limit=8)] == \
            expected_hits
        doc = reader.read_doc(expected_hits[0])
        assert doc is not None and b"ingress" in doc
        assert reader.read_doc("no-such-key") is None
    reader.close()
    with pytest.raises(StoreError, match="closed"):
        reader.stats()

    missing = tmp_path / "missing.db"
    with pytest.raises(StoreError, match="store not found"):
        ReadOnlySqliteStore(missing)
    assert not missing.exists()
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a database")
    with pytest.raises(StoreError, match="not a readable Mnemosyne store"):
        ReadOnlySqliteStore(corrupt)
    assert corrupt.read_bytes() == b"not a database"
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    with pytest.raises(StoreError, match="not an initialized Mnemosyne store"):
        ReadOnlySqliteStore(empty)
    assert empty.read_bytes() == b""


def test_library_migrate_reports_refused_then_applies_with_default_source(
        tmp_path: Path) -> None:
    vault = _seeded_vault(tmp_path, unsourced=True)
    before = _snapshot(vault)
    db = tmp_path / "a.db"
    report = migrate(vault, db)
    assert report.memories == 2 and report.facts == 2 and report.sources == 2
    assert report.refused == ("legacy",)
    assert report.terms > 0 and report.uses >= 0 and report.zones >= 1
    assert _snapshot(vault) == before
    with ReadOnlySqliteStore(db) as reader:
        assert reader.stats()["notes"] == 2
        assert {fact.key for fact in reader.outbox()} == {
            "ingress-dns", "release-checklist"}

    default = Source("run-9", "person:cli", "org")
    db2 = tmp_path / "b.db"
    applied = migrate(vault, db2, default_source=default)
    assert applied.refused == () and applied.memories == 3
    assert applied.facts == 3 and applied.sources == 2
    assert _snapshot(vault) == before
    row, = _rows(db2, "SELECT source_run, source_person, scope FROM memories "
                      "WHERE key = 'legacy'")
    assert row == (default.run, default.person, default.scope)
    with ReadOnlySqliteStore(db2) as reader:
        stats_before = reader.stats()
        facts_before = reader.outbox(limit=1000)
    with pytest.raises(StoreNotEmpty) as err:
        migrate(vault, db2, default_source=default)
    assert err.value.code == "E_STORE_NOT_EMPTY"
    with ReadOnlySqliteStore(db2) as reader:
        assert reader.stats() == stats_before
        assert reader.outbox(limit=1000) == facts_before

    missing = tmp_path / "missing-vault"
    never = tmp_path / "never.db"
    with pytest.raises(FileNotFoundError, match="no vault at"):
        migrate(missing, never)
    assert not missing.exists() and not never.exists()


def test_existing_cli_commands_and_help_still_work(tmp_path: Path) -> None:
    help_result = run_cli("--help", cwd=tmp_path)
    assert help_result.returncode == 0, help_result.stderr
    top_help = help_result.stdout.decode("utf-8")
    for name in ("store", "handoff", "doctor", "search", "list", "show",
                 "init"):
        assert name in top_help
    store_help = run_cli("store", "--help", cwd=tmp_path)
    assert store_help.returncode == 0, store_help.stderr
    store_text = store_help.stdout.decode("utf-8")
    for name in ("migrate", "stats", "outbox", "search"):
        assert name in store_text

    vault = tmp_path / "vault"
    memory = VaultMemory({"vault_path": str(vault)})
    memory.write_note("Vault note", "vault body about approval.", zone="inbox")
    memory.dex.flush()
    found = run_cli("search", "approval", "--vault", str(vault), cwd=tmp_path)
    assert [hit["slug"] for hit in _json(found)["results"]] == ["vault-note"]
    listed = _json(run_cli("list", "--vault", str(vault), cwd=tmp_path))
    assert [note["slug"] for note in listed["notes"]] == ["vault-note"]


def test_cli_migrate_refuses_a_destination_inside_the_vault(
        tmp_path: Path) -> None:
    vault = _seeded_vault(tmp_path)
    (vault / "draft.md").touch()
    before = _snapshot(vault)

    result = run_cli("store", "migrate", str(vault), str(vault / "draft.md"),
                     cwd=tmp_path)

    assert result.returncode == 2
    assert b"inside the vault" in result.stderr
    assert _snapshot(vault) == before


def test_cli_migrate_leaves_a_foreign_database_unchanged(tmp_path: Path) -> None:
    vault = _seeded_vault(tmp_path)
    foreign = tmp_path / "invoices.db"
    _execute(foreign, "CREATE TABLE invoices (id INTEGER)")
    before = foreign.read_bytes()

    result = run_cli("store", "migrate", str(vault), str(foreign), cwd=tmp_path)

    assert result.returncode == 2
    assert b"another program" in result.stderr
    assert foreign.read_bytes() == before


@pytest.mark.parametrize("arguments", [
    ("migrate", "", "out.db"),
    ("outbox", "memory.db", "--after", str(2**63)),
    ("outbox", "memory.db", "--limit", str(2**63)),
])
def test_cli_rejects_values_that_name_nothing(
        tmp_path: Path, arguments: tuple[str, ...]) -> None:
    with SqliteStore(tmp_path / "memory.db"):
        pass

    result = run_cli("store", *arguments, cwd=tmp_path)

    assert result.returncode == 2
    assert b"Traceback" not in result.stderr
    assert not (tmp_path / "out.db").exists()
