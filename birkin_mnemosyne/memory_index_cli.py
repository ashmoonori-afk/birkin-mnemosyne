"""Onboarding, checker, splitter, note reads and handoff commands for one vault.

Every command resolves its vault the same way (see :mod:`.cli_vault`):
``--vault``, then ``$MNEMOSYNE_VAULT``, then the current directory for ``init``
and ``~/.birkin-mnemosyne/vault`` for the rest.

* ``init`` previews deterministic onboarding, or applies additive writes and
  journaled frontmatter completion only with ``--apply``.
* ``check`` reports orphan documents, dangling routes, and lost coverage as
  JSON (the ``IndexCheck`` fields plus ``ok``) and never writes.
* ``doctor`` reports note counts, INDEX health, capacity and stale notes as
  JSON and never writes; it exits 1 when the enabled INDEX has orphans,
  dangling routes or integrity errors, or the vault is over its capacity
  budget.
* ``split`` previews a lossless note split by default, or applies it with
  ``--apply``, printing the source digest and the complete coverage table.
* ``search``, ``list`` and ``show`` print the notes the agent sees as the
  matching MCP tool's JSON, recording no access (see :mod:`.cli_notes`).
  ``search`` accepts repeatable ``--synonym``, ``--keyword`` and ``--related``
  flags plus ``--note-line`` for the same optional query widening as MCP.
* ``undo`` restores one journaled transaction, exactly as ``handoff undo``.
* ``label`` previews deterministic label annotation by default, or applies it
  with ``--apply`` through the checked journal, printing the JSON
  ``LabelReport``; repeated ``--path`` restricts selection and repeated
  ``--label`` (or ``--clear-labels``) supplies an explicit replacement.
* ``entity-cards`` (aliases ``entities`` / ``entity-card``) renders derived
  read-only entity cards for entities named by ``--task`` or selected with
  repeated ``--entity``; ``--json`` prints the structured cards and rendered
  text. With neither selection it returns no cards and never refreshes a cache.

The ``handoff`` family adds immutable scoped session memory: ``capture``
publishes a record from flags or JSON stdin, ``latest`` prints the newest
capture, ``resume`` prints the complete StartupReader bundle with INDEX and
latest handoff, ``fold`` previews or applies curation-gated retention, and
``undo`` restores one journaled transaction through the checked journal.

The ``store`` family exposes the optional SQLite memory store from the
terminal: ``migrate VAULT DATABASE`` copies a vault into a new SQLite file,
and ``stats DATABASE``, ``outbox DATABASE`` and ``search DATABASE QUERY``
inspect one read-only, without taking the writer lock or creating files. The
vault-only MCP and Hermes tools are not changed by this family.

Invalid input, reads, and migrations surface as a clear stderr message and
exit status 2, as does a read command pointed at a vault that does not exist
(which is never created); a failed ``check``, an absent latest handoff and an
absent ``show`` note exit 1. Nothing else is caught.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict
from io import TextIOWrapper
from pathlib import Path

from . import __version__
from .cli_notes import NOTE_COMMANDS, add_notes_parsers, run_notes
from .cli_vault import add_vault_option, duplicate_vault, require_vault, resolve_vault
from .doctor import diagnose_vault
from .entity_cards_cli import (
    ENTITY_CARD_COMMANDS,
    add_entity_cards_parser,
    run_entity_cards,
)
from .entity_cards import DEFAULT_MAX_CARDS, MAX_FACTS_PER_CARD
from .handoff_cli import (
    HandoffArguments,
    add_handoff_parser,
    add_undo_parser,
    run_handoff,
    run_undo,
)
from .handoff_records import HandoffError
from .label_values import LabelError
from .labeling import plan_labels, run_labeling
from .memory_index import MemoryIndexError
from .memory_index_integrity import check_index
from .memory_index_migration import format_coverage, split_note
from .onboarding import run_init
from .onboarding_plan import plan_init
from .review_journal import ReviewError
from .startup import StartupError
from .store import StoreError
from .store_cli import add_store_parser, run_store

INVALID_EXIT = 2


class _Arguments(HandoffArguments):
    """Typed parse result; attribute defaults mirror the parser defaults."""

    vault: str | None = None
    init_vault: str | None = None
    sub_vault: str | None = None
    import_dir: str | None = None
    command: str | None = None
    note: str | None = None
    apply: bool = False
    max_tokens: int | None = None
    enable_handoff: bool = False
    query: str | None = None
    zone: str | None = None
    limit: int = 0
    offset: int = 0
    paths: list[str] | None = None
    labels: list[str] | None = None
    task: str | None = None
    entities: list[str] | None = None
    max_cards: int = DEFAULT_MAX_CARDS
    max_facts: int = MAX_FACTS_PER_CARD
    json: bool = False
    synonyms: list[str] | None = None
    keywords: list[str] | None = None
    related: list[str] | None = None
    note_line: str | None = None
    clear_labels: bool = False
    group_by_label: str | None = None
    store_command: str | None = None
    store_vault: str | None = None
    database: str | None = None
    default_source: str | None = None
    after: int = 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mnemosyne",
        description="Initialize a vault, report its health, read its notes, "
                    "check or split its INDEX, undo a transaction, or "
                    "migrate and inspect a SQLite memory store.",
        allow_abbrev=False,
    )
    _ = parser.add_argument("--vault", type=str, help="vault root directory")
    _ = parser.add_argument("--version", action="version",
                            version=f"birkin-mnemosyne {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser(
        "init", help="preview or apply deterministic first-run onboarding", allow_abbrev=False,
    )
    _ = init.add_argument("--vault", dest="init_vault", help="vault root; defaults to current directory")
    _ = init.add_argument(
        "--import", dest="import_dir",
        help="external Markdown/text/JSON file or directory",
    )
    _ = init.add_argument(
        "--group-by-label", dest="group_by_label", default=None,
        help="opt-in catalogue grouping by one label namespace",
    )
    _ = init.add_argument("--apply", action="store_true", help="authorize additive and journaled writes")
    _ = init.add_argument("--max-tokens", type=int, default=None, help="INDEX estimated-token budget")
    _ = init.add_argument("--enable-handoff", action="store_true",
                          help="enable managed scoped handoff memory on explicit apply")

    add_vault_option(commands.add_parser(
        "check", help="report orphans, dangling routes, and lost coverage", allow_abbrev=False,
    ))
    add_vault_option(commands.add_parser(
        "doctor", help="report vault health without writing", allow_abbrev=False,
    ))
    split = commands.add_parser(
        "split", help="preview or apply a lossless note split", allow_abbrev=False,
    )
    _ = split.add_argument("note", help="vault-relative path of the .md note to split")
    add_vault_option(split)
    _ = split.add_argument("--apply", action="store_true", help="write the split; default is preview")
    _ = split.add_argument(
        "--max-tokens", type=int, default=None, help="INDEX budget to enforce while registering",
    )
    add_notes_parsers(commands)
    add_undo_parser(commands)
    label = commands.add_parser(
        "label", help="preview or apply label annotation", allow_abbrev=False,
    )
    add_vault_option(label)
    _ = label.add_argument(
        "--apply", action="store_true", help="write the label journal; default is preview",
    )
    _ = label.add_argument(
        "--path", dest="paths", action="append", default=None,
        help="vault-relative note path; repeat to restrict selection",
    )
    _ = label.add_argument(
        "--label", dest="labels", action="append", default=None,
        help="explicit replacement label; repeat to supply more",
    )
    _ = label.add_argument(
        "--clear-labels", action="store_true",
        help="explicitly clear the labels field; incompatible with --label",
    )
    add_handoff_parser(commands)
    add_store_parser(commands)
    add_entity_cards_parser(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    parser = _build_parser()
    arguments = sys.argv[1:] if argv is None else argv
    args = parser.parse_args(arguments, namespace=_Arguments())
    assert args.command is not None
    subcommand_vault = args.sub_vault or args.family_vault
    if duplicate_vault(arguments, args.command, subcommand_vault):
        parser.error("supply --vault only once")
    vault = resolve_vault(args.init_vault or subcommand_vault or args.vault,
                          use_cwd=args.command == "init")
    args.vault = str(vault)
    if (args.command in NOTE_COMMANDS or args.command == "doctor"
            or args.command in ENTITY_CARD_COMMANDS):
        require_vault(vault, parser)
    try:
        if args.command == "init":
            import_dir = args.import_dir
            report = run_init(plan_init(
                args.vault,
                import_dir=str(Path(import_dir).expanduser()) if import_dir else None,
                max_tokens=args.max_tokens,
                enable_handoff=args.enable_handoff,
                group_by_label=args.group_by_label), apply=args.apply)
            payload = asdict(report)
            payload["vault"] = args.vault
            print(json.dumps(payload, ensure_ascii=False))
            return 0 if not args.apply or report.ok else 1
        if args.command in NOTE_COMMANDS:
            return run_notes(args.command, vault, args, parser)
        if args.command == "undo":
            return run_undo(args.vault, args, arguments, parser)
        if args.command == "label":
            if args.clear_labels and args.labels is not None:
                parser.error("--label and --clear-labels are mutually exclusive")
            paths = None if args.paths is None else tuple(args.paths)
            labels = () if args.clear_labels else (
                None if args.labels is None else tuple(args.labels))
            plan = plan_labels(args.vault, paths=paths, labels=labels)
            report = run_labeling(plan, apply=args.apply)
            print(json.dumps(asdict(report), ensure_ascii=False))
            return 0
        if args.command == "check":
            checked = check_index(args.vault)
            payload = asdict(checked)
            payload["ok"] = checked.ok
            print(json.dumps(payload, ensure_ascii=False))
            return 0 if checked.ok else 1
        if args.command == "doctor":
            try:
                report = diagnose_vault(args.vault)
            except ValueError as exc:
                print(f"{parser.prog}: {exc}", file=sys.stderr)
                return INVALID_EXIT
            print(json.dumps(report, ensure_ascii=False))
            return 0 if report["ok"] else 1
        if args.command == "handoff":
            return run_handoff(args, arguments, parser)
        if args.command == "store":
            return run_store(args, parser)
        if args.command in ENTITY_CARD_COMMANDS:
            return run_entity_cards(vault, args, parser)

        assert args.note is not None
        report = split_note(args.vault, args.note, apply=args.apply,
                            max_tokens=args.max_tokens)
        print(f"source: {report.source}")
        print(f"sha256: {report.source_sha256}")
        print(f"bytes: {report.source_bytes}")
        print(f"mode: {'applied' if report.applied else 'preview'}")
        print(format_coverage(report))
        if report.applied:
            print(f"receipt: {report.coverage_receipt}")
            print(f"journal: {report.backup_journal}")
        return 0
    except (HandoffError, LabelError, MemoryIndexError, ReviewError, StartupError,
            StoreError, sqlite3.Error, OSError, UnicodeError) as exc:
        print(f"{parser.prog}: {exc}", file=sys.stderr)
        return INVALID_EXIT


if __name__ == "__main__":
    raise SystemExit(main())
