"""SQLite store commands for the mnemosyne CLI.

``mnemosyne store migrate|stats|outbox|search``:

* ``migrate VAULT DATABASE [--default-source RUN:PERSON:SCOPE]`` copies the
  vault into a SQLite store through :func:`birkin_mnemosyne.store.migrate`.
  It writes the destination only; the vault is not changed. Notes without a
  source are listed in ``refused`` unless a default source is given, and the
  command exits 1 when any note was refused.
* ``stats DATABASE`` prints ``SqliteStore.stats()`` as JSON.
* ``outbox DATABASE [--after N] [--limit N]`` prints committed facts in
  ``seq`` order as a JSON array of ``seq``, ``kind``, ``key``, ``at_ms`` and
  ``fact``.
* ``search DATABASE QUERY [--limit N]`` prints the read-only lexical recall
  hits as JSON with the same ``results`` fields as MCP ``memory_search``.

``stats``, ``outbox`` and ``search`` open the database read-only through
:class:`birkin_mnemosyne.store.ReadOnlySqliteStore`: they take no writer
lock, create no file or schema and never write to the store. Missing,
uninitialized, corrupt or wrong-version databases and invalid input exit 2
with a clear stderr message. Only SQLite recall is reachable here; the MCP
server and Hermes remain vault-only.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import frontmatter
from .memory import _snippet
from .mnemosyne import slug, tokenize
from .store import (
    ReadOnlySqliteStore,
    Source,
    StoreError,
    migrate,
)

REFUSED_EXIT = 1
OUTBOX_LIMIT = 100
STORE_SEARCH_LIMIT = 8
STORE_SEARCH_LIMIT_MAX = 50
SQLITE_INTEGER_MAX = 2**63 - 1


def add_store_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Attach the ``store`` subcommand tree to the top-level parser."""
    store = commands.add_parser(
        "store",
        help="migrate a vault into a SQLite store or inspect one read-only",
        allow_abbrev=False,
    )
    subcommands = store.add_subparsers(dest="store_command", required=True)

    migrate_parser = subcommands.add_parser(
        "migrate",
        help="copy a Markdown vault into a new SQLite store",
        allow_abbrev=False,
    )
    _ = migrate_parser.add_argument(
        "store_vault", metavar="VAULT",
        help="source Markdown vault directory; never modified",
    )
    _ = migrate_parser.add_argument(
        "database", metavar="DATABASE",
        help="destination SQLite file; it must not already hold memories",
    )
    _ = migrate_parser.add_argument(
        "--default-source", dest="default_source", metavar="RUN:PERSON:SCOPE",
        help="source for notes without one (non-empty fields; PERSON may "
             "contain colons)",
    )

    stats_parser = subcommands.add_parser(
        "stats", help="print store counts as JSON (read-only)",
        allow_abbrev=False,
    )
    _ = stats_parser.add_argument(
        "database", metavar="DATABASE", help="SQLite store file",
    )

    outbox_parser = subcommands.add_parser(
        "outbox", help="print staged facts in commit order as JSON (read-only)",
        allow_abbrev=False,
    )
    _ = outbox_parser.add_argument(
        "database", metavar="DATABASE", help="SQLite store file",
    )
    _ = outbox_parser.add_argument(
        "--after", type=int, default=0,
        help="only facts with seq greater than this (default 0)",
    )
    _ = outbox_parser.add_argument(
        "--limit", type=int, default=OUTBOX_LIMIT,
        help=f"maximum facts to print (default {OUTBOX_LIMIT})",
    )

    search_parser = subcommands.add_parser(
        "search", help="search store memories and print ranked hits as JSON",
        allow_abbrev=False,
    )
    _ = search_parser.add_argument(
        "database", metavar="DATABASE", help="SQLite store file",
    )
    _ = search_parser.add_argument("query", help="keywords, in any language")
    _ = search_parser.add_argument(
        "--limit", type=int, default=STORE_SEARCH_LIMIT,
        help=f"maximum hits, 1-{STORE_SEARCH_LIMIT_MAX} "
             f"(default {STORE_SEARCH_LIMIT})",
    )


def _path(raw: str) -> Path:
    return Path(raw).expanduser().resolve()


def _default_source(raw: str, parser: argparse.ArgumentParser) -> Source:
    """Parse ``RUN:PERSON:SCOPE``; colons inside PERSON stay in PERSON."""
    parts = raw.split(":")
    run = parts[0].strip()
    person = ":".join(parts[1:-1]).strip()
    scope = parts[-1].strip()
    if len(parts) < 3 or not (run and person and scope):
        parser.error(
            "--default-source must be RUN:PERSON:SCOPE with non-empty "
            "fields (PERSON may contain ':')")
    return Source(run, person, scope)


def _migrate(args: Any, parser: argparse.ArgumentParser) -> int:
    source = (_default_source(args.default_source, parser)
              if args.default_source is not None else None)
    if not args.store_vault:
        parser.error("VAULT must not be empty")
    vault = _path(args.store_vault)
    database = _path(args.database)
    try:
        report = migrate(vault, database, default_source=source)
    except sqlite3.Error as exc:
        raise StoreError(f"{database}: {exc}") from exc
    payload = asdict(report)
    payload["database"] = str(database)
    print(json.dumps(payload, ensure_ascii=False))
    return REFUSED_EXIT if report.refused else 0


def _stats(args: Any) -> int:
    with ReadOnlySqliteStore(_path(args.database)) as reader:
        print(json.dumps(reader.stats(), ensure_ascii=False))
    return 0


def _outbox(args: Any, parser: argparse.ArgumentParser) -> int:
    if args.after < 0:
        parser.error("--after must be 0 or more")
    if args.limit < 1:
        parser.error("--limit must be 1 or more")
    if max(args.after, args.limit) > SQLITE_INTEGER_MAX:
        parser.error(f"--after and --limit must be at most {SQLITE_INTEGER_MAX}")
    with ReadOnlySqliteStore(_path(args.database)) as reader:
        facts = reader.outbox(after=args.after, limit=args.limit)
    print(json.dumps([
        {"seq": fact.seq, "kind": fact.kind, "key": fact.key,
         "at_ms": fact.at_ms, "fact": fact.fact}
        for fact in facts
    ], ensure_ascii=False))
    return 0


def _search(args: Any, parser: argparse.ArgumentParser) -> int:
    if not 1 <= args.limit <= STORE_SEARCH_LIMIT_MAX:
        parser.error(
            f"--limit must be between 1 and {STORE_SEARCH_LIMIT_MAX}")
    terms = tokenize(args.query)
    results: list[dict[str, Any]] = []
    with ReadOnlySqliteStore(_path(args.database)) as reader:
        for hit in reader.recall(args.query, limit=args.limit):
            doc = reader.read_doc(hit["slug"])
            body = hit["summary"]
            if doc is not None:
                try:
                    _, body = frontmatter.parse(
                        doc.decode("utf-8", errors="replace"))
                except (UnicodeError, ValueError):
                    pass
            results.append({
                "slug": hit["slug"], "title": hit["title"],
                "zone": hit["zone"] or "inbox", "type": hit["type"],
                "polarity": hit["polarity"], "updated": hit["updated"],
                "labels": hit.get("labels", []),
                "snippet": _snippet(body, terms),
                "related": [slug(title) for title in hit["links"][:3]],
            })
    print(json.dumps({"results": results}, ensure_ascii=False))
    return 0


def run_store(args: Any, parser: argparse.ArgumentParser) -> int:
    """Dispatch one ``store`` command; returns the process status."""
    match args.store_command:
        case "migrate":
            return _migrate(args, parser)
        case "stats":
            return _stats(args)
        case "outbox":
            return _outbox(args, parser)
        case "search":
            return _search(args, parser)
        case _:
            raise AssertionError(f"unknown store command: {args.store_command}")
