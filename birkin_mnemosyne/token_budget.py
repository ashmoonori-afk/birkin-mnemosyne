"""Deterministic estimated-token budgets for optional ranked recall.

The estimate is the repository's declared ``ceil(UTF-8 bytes / 4)`` heuristic,
not a model tokenizer. Each complete hit is measured as canonical JSON
(sorted keys, compact separators, UTF-8), metadata included rather than only
its snippet; that is deliberately conservative. Budgets are opt-in and apply
only to ranked recall surfaces: complete startup, INDEX and handoff reads
never use them.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Final, Generic, TypeVar

from .memory_index_views import estimated_tokens

__all__ = [
    "BudgetError",
    "ESTIMATOR",
    "MAX_RECALL_TOKENS",
    "Packed",
    "canonical_json",
    "canonical_json_tokens",
    "item_tokens",
    "pack_items",
    "parse_recall_budget",
    "validate_recall_budget",
]

T = TypeVar("T")
ESTIMATOR: Final = "ceil(UTF-8 bytes / 4)"
MAX_RECALL_TOKENS: Final = 200_000


class BudgetError(ValueError):
    """An optional recall budget, or a measured item cost, is invalid."""


def canonical_json(value: object) -> str:
    """Canonical JSON text used to measure one complete hit deterministically."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def canonical_json_tokens(value: object) -> int:
    """Estimated tokens of a complete hit serialized as canonical JSON."""
    return estimated_tokens(canonical_json(value))


def item_tokens(item: object) -> int:
    """Default packer cost: text directly, other JSON values canonically."""
    if isinstance(item, str):
        return estimated_tokens(item)
    return canonical_json_tokens(item)


def validate_recall_budget(value: object) -> int:
    """Return a strict integer from 1 to ``MAX_RECALL_TOKENS`` or raise."""
    if type(value) is not int or not 1 <= value <= MAX_RECALL_TOKENS:
        raise BudgetError(
            f"max_tokens must be an integer from 1 to {MAX_RECALL_TOKENS}")
    return value


def parse_recall_budget(raw: str, *, name: str = "max_tokens") -> int:
    """Parse an opted-in environment budget; invalid text raises ``BudgetError``."""
    if not isinstance(raw, str):
        raise BudgetError(f"{name} must be an integer from 1 to {MAX_RECALL_TOKENS}")
    text = raw.strip()
    if not text or not text.isascii() or not text.isdigit():
        raise BudgetError(f"{name} must be an integer from 1 to {MAX_RECALL_TOKENS}")
    value = int(text)
    if not 1 <= value <= MAX_RECALL_TOKENS:
        raise BudgetError(f"{name} must be an integer from 1 to {MAX_RECALL_TOKENS}")
    return value


@dataclass(frozen=True, slots=True)
class Packed(Generic[T]):
    """Rank-ordered items kept whole, with deterministic budget metadata."""

    items: tuple[T, ...]
    max_tokens: int
    used_tokens: int
    omitted: int
    truncated: bool
    over_budget: bool

    def metadata(self) -> dict[str, Any]:
        """JSON-safe budget report (the estimator is a byte-based estimate)."""
        return {
            "max_tokens": self.max_tokens,
            "used_tokens": self.used_tokens,
            "omitted": self.omitted,
            "truncated": self.truncated,
            "over_budget": self.over_budget,
            "estimator": ESTIMATOR,
        }


def pack_items(
    items: Sequence[T],
    *,
    max_tokens: int,
    cost: Callable[[T], int] | None = None,
) -> Packed[T]:
    """Pack ranked items whole, skipping oversized ones for smaller later ones.

    Relative order is preserved. An item is kept only when its cost fits the
    remaining budget; an item that does not fit is skipped, never sliced, so a
    later smaller item may still be included. If the input is non-empty and
    nothing fits, the top-ranked item is included whole and the result is
    marked ``over_budget``. ``omitted`` counts items not included,
    ``truncated`` is ``omitted > 0``, and ``over_budget`` is
    ``used_tokens > max_tokens``.

    The default cost is :func:`item_tokens`; recall surfaces pass
    :func:`canonical_json_tokens` explicitly so every full hit, metadata
    included, is measured. This is a conservative byte-based estimate, not a
    model tokenizer. ``max_tokens`` must be a strict integer (not ``bool``)
    of at least 1; invalid budgets raise :class:`BudgetError`.
    """
    limit = max_tokens
    if type(limit) is not int or limit < 1:
        raise BudgetError("max_tokens must be a positive integer")
    if cost is not None and not callable(cost):
        raise BudgetError("cost must be callable or None")
    measure = item_tokens if cost is None else cost
    ranked = tuple(items)
    costs: list[int] = []
    for item in ranked:
        measured = measure(item)
        if type(measured) is not int or measured < 0:
            raise BudgetError("cost must return a non-negative integer")
        costs.append(measured)
    kept: list[T] = []
    used = 0
    for item, item_cost in zip(ranked, costs):
        if item_cost <= limit - used:
            kept.append(item)
            used += item_cost
    if ranked and not kept:
        kept.append(ranked[0])
        used = costs[0]
    omitted = len(ranked) - len(kept)
    return Packed(
        items=tuple(kept),
        max_tokens=limit,
        used_tokens=used,
        omitted=omitted,
        truncated=omitted > 0,
        over_budget=used > limit,
    )
