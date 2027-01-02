"""Read-only ``mnemosyne entity-cards`` command.

Prints the rendered derived cards, or the same structured payload as the MCP
tool (``{"cards": ..., "rendered": ...}``) with ``--json``. The scan reads only
active Markdown notes and never creates or refreshes an index, lock or sidecar.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .cli_vault import add_vault_option
from .entity_cards import (
    DEFAULT_MAX_CARDS,
    MAX_CARDS,
    MAX_FACTS_PER_CARD,
    entity_cards,
    render_cards,
)

ENTITY_CARD_COMMANDS = ("entity-cards", "entities", "entity-card")


def add_entity_cards_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Attach the read-only entity card command (with aliases)."""
    parser = commands.add_parser(
        "entity-cards", aliases=["entities", "entity-card"],
        help="render compact derived entity cards only for named entities",
        allow_abbrev=False,
    )
    _ = parser.add_argument(
        "--task", default=None,
        help="task text; inject only entities named on word/phrase boundaries "
             "(including allowlisted attached Korean/Japanese suffixes)",
    )
    _ = parser.add_argument(
        "--entity", dest="entities", action="append", default=None,
        help="explicit entity id, display name or alias; repeat to select more",
    )
    _ = parser.add_argument(
        "--max-cards", dest="max_cards", type=int, default=DEFAULT_MAX_CARDS,
        help=f"maximum cards, 1-{MAX_CARDS} (default {DEFAULT_MAX_CARDS})",
    )
    _ = parser.add_argument(
        "--max-facts", dest="max_facts", type=int,
        default=MAX_FACTS_PER_CARD,
        help="maximum facts per card, 1-40 (default 40)",
    )
    _ = parser.add_argument(
        "--json", action="store_true",
        help="print the structured payload (cards and rendered text) as JSON",
    )
    add_vault_option(parser)


def run_entity_cards(
    vault: Path, args: argparse.Namespace, parser: argparse.ArgumentParser,
) -> int:
    """Run one read-only entity-card selection; returns the process status."""
    if not 1 <= args.max_cards <= MAX_CARDS:
        parser.error(f"--max-cards must be between 1 and {MAX_CARDS}")
    if not 1 <= args.max_facts <= MAX_FACTS_PER_CARD:
        parser.error(f"--max-facts must be between 1 and {MAX_FACTS_PER_CARD}")
    cards: list[dict[str, Any]] = entity_cards(
        vault, task=args.task, entities=args.entities,
        max_cards=args.max_cards, max_facts=args.max_facts)
    rendered = render_cards(cards)
    if args.json:
        print(json.dumps({"cards": cards, "rendered": rendered}, ensure_ascii=False))
    else:
        print(rendered)
    return 0
