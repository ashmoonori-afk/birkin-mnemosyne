"""Read-only note commands for the mnemosyne CLI: ``search``, ``list``, ``show``.

Each prints one JSON object with the same shape as the matching MCP tool
(``memory_search``, ``memory_list``, ``memory_get_note``), so a terminal check
sees exactly what the agent sees, in UTF-8 whatever the console encoding is.

All three only read: no access is recorded, so note files and
``.mnemosyne-dynamics.json`` are never touched (the rebuildable index cache
may be refreshed). ``show`` exits 1 when no note carries that slug or title.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import frontmatter, supersession
from .evidence import declared_provenance_fields, provenance_fields_from_text
from .label_values import LabelError, normalize_labels
from .memory import _is_expired, _snippet
from .mnemosyne import ARCHIVE_ZONE, Mnemosyne, expansion_weights, normalize_zone, slug, tokenize
from .temporal import (
    TemporalWindowError, parse_date_filter, parse_time_anchor,
    validate_temporal_flag,
)
from .token_budget import (
    MAX_RECALL_TOKENS,
    canonical_json_tokens,
    pack_items,
)
from .vault_paths import archived_zone

NOTE_COMMANDS = ("search", "list", "show")
ABSENT_EXIT = 1
SEARCH_LIMIT = 10
SEARCH_LIMIT_MAX = 50
LIST_LIMIT = 50
LIST_LIMIT_MAX = 500
MAX_EXPANSION_TERMS = 16
MAX_EXPANSION_TERM_CHARS = 80
MAX_NOTE_LINE_CHARS = 300


def add_notes_parsers(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Attach the read-only ``search``, ``list`` and ``show`` subcommands."""
    search = commands.add_parser(
        "search", help="search notes and print ranked hits as JSON",
        allow_abbrev=False,
    )
    _ = search.add_argument("query", help="keywords, in any language")
    _ = search.add_argument(
        "--limit", type=int, default=SEARCH_LIMIT,
        help=f"maximum hits, 1-{SEARCH_LIMIT_MAX} (default {SEARCH_LIMIT})")
    _ = search.add_argument(
        "--zone", help="restrict to one zone ('inbox' = vault root)")
    _ = search.add_argument(
        "--synonym", dest="synonyms", action="append", default=None,
        help="close synonym or other wording of the query; repeat to add more")
    _ = search.add_argument(
        "--keyword", dest="keywords", action="append", default=None,
        help="keyword in another language; repeat to add more")
    _ = search.add_argument(
        "--related", dest="related", action="append", default=None,
        help="looser related term; repeat to add more")
    _ = search.add_argument(
        "--note-line", dest="note_line", default=None,
        help="one sentence written like a note that would answer the question")
    _ = search.add_argument(
        "--max-tokens", dest="max_tokens", type=int, default=None,
        help="optional estimated-token budget for returned hits, "
        f"1-{MAX_RECALL_TOKENS} (default: unlimited)")
    _ = search.add_argument(
        "--temporal", action="store_true", default=False,
        help="opt in to the deterministic temporal RRF arm for a small set of "
        "English/Italian query phrases relative to --anchor")
    _ = search.add_argument(
        "--anchor", "--time-anchor", dest="time_anchor", default=None,
        help="ISO date (YYYY-MM-DD) or ISO datetime anchoring temporal phrases "
        "(default: now UTC)")
    _ = search.add_argument(
        "--created-after", dest="created_after", default=None,
        help="inclusive lower bound YYYY-MM-DD on created UTC date")
    _ = search.add_argument(
        "--created-before", dest="created_before", default=None,
        help="inclusive upper bound YYYY-MM-DD on created UTC date")
    _ = search.add_argument(
        "--updated-after", dest="updated_after", default=None,
        help="inclusive lower bound YYYY-MM-DD on updated UTC date")
    _ = search.add_argument(
        "--updated-before", dest="updated_before", default=None,
        help="inclusive upper bound YYYY-MM-DD on updated UTC date")
    _ = search.add_argument(
        "--include-superseded", dest="include_superseded", action="store_true",
        help="also return notes carrying superseded_by state (tagged "
        "status=superseded); default excludes stale facts")
    _ = search.add_argument(
        "--graph", action="store_true", default=False,
        help="opt into deterministic wiki-link graph expansion from the top "
        "lexical seeds (off by default; hits add a retrieval explanation)")
    listed = commands.add_parser(
        "list", help="list notes newest first as JSON", allow_abbrev=False,
    )
    _ = listed.add_argument(
        "--zone", help="only this zone ('inbox' = vault root, "
        f"'{ARCHIVE_ZONE}' = forgotten notes)")
    _ = listed.add_argument(
        "--limit", type=int, default=LIST_LIMIT,
        help=f"maximum notes, 1-{LIST_LIMIT_MAX} (default {LIST_LIMIT})")
    _ = listed.add_argument(
        "--offset", type=int, default=0, help="skip this many notes")
    for parser in (search, listed):
        _ = parser.add_argument(
            "--label", dest="labels", action="append", default=None,
            help="require this namespace:value label; repeat for AND filtering")
    show = commands.add_parser(
        "show", help="print one note in full as JSON", allow_abbrev=False,
    )
    _ = show.add_argument("note", help="note slug or title")
    for parser in (search, listed, show):
        _ = parser.add_argument(
            "--vault", dest="sub_vault", help="vault root directory")


def run_notes(command: str, vault: Path, args: argparse.Namespace,
              parser: argparse.ArgumentParser) -> int:
    """Dispatch one read-only note command; returns the process status."""
    dex = Mnemosyne(vault)
    match command:
        case "search":
            return _search(dex, args, parser)
        case "list":
            return _list(dex, args, parser)
        case "show":
            return _show(dex, args, parser)
        case _:
            raise AssertionError(f"unknown note command: {command}")


def _zone(zone: str | None, parser: argparse.ArgumentParser) -> str | None:
    if zone is None:
        return None
    try:
        return normalize_zone(zone, allow_archive=True)
    except ValueError as exc:
        parser.error(f"invalid --zone {zone!r}: {exc}")


def _bounded(value: int, high: int, flag: str,
             parser: argparse.ArgumentParser, low: int = 1) -> int:
    if not low <= value <= high:
        parser.error(f"{flag} must be between {low} and {high}")
    return value


def _read(dex: Mnemosyne, meta: dict[str, Any]
          ) -> tuple[dict[str, Any], str, str]:
    text = (dex.vault / meta["rel"]).read_text(encoding="utf-8",
                                               errors="replace")
    fields, body = frontmatter.parse(text)
    return fields, body, text


def _quiet_note_text(vault: Path, rel: str) -> str:
    """A note's text for tolerant metadata reads; never raises."""
    try:
        return (vault / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _print(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def _expansion(values: list[str] | None, flag: str,
               parser: argparse.ArgumentParser) -> list[str] | None:
    if not values:
        return None
    if len(values) > MAX_EXPANSION_TERMS:
        parser.error(f"{flag} may be repeated at most {MAX_EXPANSION_TERMS} times")
    for value in values:
        if not 1 <= len(value) <= MAX_EXPANSION_TERM_CHARS:
            parser.error(
                f"{flag} terms must contain 1 to {MAX_EXPANSION_TERM_CHARS} characters")
    return values


def _note_line(value: str | None, parser: argparse.ArgumentParser) -> str | None:
    if value is None:
        return None
    if len(value) > MAX_NOTE_LINE_CHARS:
        parser.error(f"--note-line must be at most {MAX_NOTE_LINE_CHARS} characters")
    return value


def _search(dex: Mnemosyne, args: argparse.Namespace,
            parser: argparse.ArgumentParser) -> int:
    limit = _bounded(args.limit, SEARCH_LIMIT_MAX, "--limit", parser)
    max_tokens = (
        None if args.max_tokens is None
        else _bounded(args.max_tokens, MAX_RECALL_TOKENS, "--max-tokens", parser)
    )
    zone = _zone(args.zone, parser)
    try:
        temporal = validate_temporal_flag(args.temporal)
        _ = parse_time_anchor(args.time_anchor)
        _ = parse_date_filter(args.created_after, "created_after")
        _ = parse_date_filter(args.created_before, "created_before")
        _ = parse_date_filter(args.updated_after, "updated_after")
        _ = parse_date_filter(args.updated_before, "updated_before")
    except ValueError as exc:
        parser.error(str(exc))
    expansions = {tier: value for tier, value in (
        ("synonyms", _expansion(args.synonyms, "--synonym", parser)),
        ("keywords", _expansion(args.keywords, "--keyword", parser)),
        ("related", _expansion(args.related, "--related", parser)),
        ("note_line", _note_line(args.note_line, parser)),
    ) if value}
    terms = tokenize(args.query)
    if expansions:
        terms += list(expansion_weights(expansions, terms))
    results: list[dict[str, Any]] = []
    try:
        hits = dex.search(args.query, limit=limit, zone=zone, labels=args.labels,
                          expansions=expansions or None, temporal=temporal,
                          time_anchor=args.time_anchor,
                          created_after=args.created_after,
                          created_before=args.created_before,
                          updated_after=args.updated_after,
                          updated_before=args.updated_before,
                          include_superseded=args.include_superseded,
                          graph=args.graph)
    except TemporalWindowError as exc:
        # e.g. an extreme --anchor whose temporal phrase window leaves the
        # supported calendar range.
        parser.error(str(exc))
    for hit in hits:
        text = ""
        try:
            _, body, text = _read(dex, hit)
        except OSError:
            body = hit["summary"]
        result = {
            "slug": hit["slug"], "title": hit["title"],
            "zone": hit["zone"] or "inbox", "type": hit["type"],
            "polarity": hit["polarity"], "updated": hit["updated"],
            "labels": hit.get("labels", []),
            "snippet": _snippet(body, terms),
            "related": [slug(title) for title in hit["links"][:3]],
            **declared_provenance_fields(text),
            **supersession.declared_state_fields(hit),
        }
        if "retrieval" in hit:
            result["retrieval"] = hit["retrieval"]
        if "temporal_rank" in hit:
            result["temporal_rank"] = hit["temporal_rank"]
            result["temporal_date"] = hit["temporal_date"]
            result["temporal_window"] = hit["temporal_window"]
        results.append(result)
    if max_tokens is not None:
        packed = pack_items(results, max_tokens=max_tokens,
                            cost=canonical_json_tokens)
        return _print({"results": list(packed.items),
                       "budget": packed.metadata()})
    return _print({"results": results})


def _list(dex: Mnemosyne, args: argparse.Namespace,
          parser: argparse.ArgumentParser) -> int:
    limit = _bounded(args.limit, LIST_LIMIT_MAX, "--limit", parser)
    offset = args.offset
    if offset < 0:
        parser.error("--offset must be 0 or more")
    zone = _zone(args.zone, parser)
    wanted = frozenset(normalize_labels(args.labels or ()))
    notes: list[dict[str, Any]] = []
    rels: dict[str, str] = {}
    label_counts: dict[str, int] = {}
    for key, entry in dex.entries().items():
        if _is_expired(entry):
            continue
        if zone == ARCHIVE_ZONE:
            if not archived_zone(entry["zone"]):
                continue
        elif zone is not None:
            if entry["zone"] != zone:
                continue
        elif archived_zone(entry["zone"]):
            continue
        try:
            normalized = normalize_labels(entry.get("labels") or ())
        except LabelError:
            normalized = ()
        if not wanted.issubset(normalized):
            continue
        notes.append({"slug": key, "title": entry["title"],
                      "type": entry["type"], "zone": entry["zone"] or "inbox",
                      "polarity": entry["polarity"],
                      "labels": entry.get("labels", []),
                      "updated": entry["updated"],
                      **supersession.declared_state_fields(entry)})
        rels[key] = entry["rel"]
        for label in normalized:
            label_counts[label] = label_counts.get(label, 0) + 1
    notes.sort(key=lambda note: (note["updated"], note["slug"]), reverse=True)
    page = notes[offset:offset + limit]
    for note in page:
        note.update(declared_provenance_fields(
            _quiet_note_text(dex.vault, rels[note["slug"]]), full=False))
    return _print({"total": len(notes), "offset": offset,
                   "label_counts": label_counts,
                   "notes": page})


def _show(dex: Mnemosyne, args: argparse.Namespace,
          parser: argparse.ArgumentParser) -> int:
    key = dex.key_for(args.note)
    meta = dex.note_meta(key) if key is not None else None
    if key is None or meta is None:
        print(f"{parser.prog}: no note {args.note!r} "
              f"(slug {slug(args.note)!r}); use search or list",
              file=sys.stderr)
        return ABSENT_EXIT
    fields, body, text = _read(dex, meta)
    try:
        version = int(fields.get("version") or 0)
    except (TypeError, ValueError):
        version = 0
    return _print({"slug": key, "title": meta["title"],
                   "zone": meta["zone"] or "inbox", "type": meta["type"],
                   "polarity": meta["polarity"], "version": version,
                   "tags": meta["tags"], "links": meta["links"],
                   "labels": meta.get("labels", []),
                   "sources": fields.get("sources") or [],
                   "updated": meta["updated"],
                   "expires_at": meta.get("expires_at"),
                   "body": body.strip(),
                   **supersession.state_fields_from_text(text),
                   **provenance_fields_from_text(text)})
