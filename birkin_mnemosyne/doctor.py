"""Read-only vault health report: notes, INDEX routes, capacity and stale files."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .capacity import budget_from_env, capacity_report
from .memory import _is_expired
from .memory_index import MemoryIndexError
from .memory_index_integrity import check_index
from .mnemosyne import Mnemosyne
from .vault_paths import archived_zone

STALE_LIMIT = 50


class _ReadOnly(Mnemosyne):
    """The engine without its index cache file: the scan stays in memory."""

    def _save_index(self) -> None:
        self._index_dirty = False


def diagnose_vault(vault: str | Path) -> dict[str, Any]:
    """Report vault health without writing anything into the vault.

    ``ok`` is false when an enabled INDEX has orphans, dangling routes or
    integrity errors, or when the active vault exceeds its capacity budget.
    A vault without an INDEX is valid: the INDEX section is disabled and its
    lack of routes is not reported as a problem.
    """
    root = Path(vault).resolve()
    dex = _ReadOnly(root)
    entries = dex.entries()
    active: list[dict[str, Any]] = []
    archived = 0
    expired = 0
    for entry in entries.values():
        if archived_zone(entry["zone"]):
            archived += 1
        elif _is_expired(entry):
            expired += 1
        else:
            active.append(entry)
    by_zone = Counter(entry["zone"] or "inbox" for entry in active)
    by_type = Counter(entry["type"] for entry in active)

    checked = check_index(root)
    if checked.enabled:
        index_payload: dict[str, Any] = asdict(checked)
        index_payload["ok"] = checked.ok
    else:
        index_payload = {
            "enabled": False, "ok": True, "entries": 0,
            "documents": checked.documents,
            "orphan_documents": [], "dangling_entries": [],
            "errors": [], "warnings": [],
        }
    try:
        capacity = capacity_report(dex, budget_from_env())
        capacity_ok = not any(capacity["over_budget"].values())
    except MemoryIndexError as exc:
        capacity = {"error": str(exc)}
        capacity_ok = False
    stale = dex.stale()
    warnings = list(dict.fromkeys([
        *capacity.get("warnings", []),
        *(checked.warnings if checked.enabled else ()),
    ]))
    index_ok = (not checked.enabled) or checked.ok
    return {
        "vault": str(root),
        "ok": index_ok and capacity_ok,
        "notes": {
            "total": len(active) + archived + expired,
            "active": len(active),
            "archived": archived,
            "expired": expired,
            "by_zone": dict(sorted(by_zone.items())),
            "by_type": dict(sorted(by_type.items())),
        },
        "index": index_payload,
        "capacity": capacity,
        "stale": {"total": len(stale), "notes": stale[:STALE_LIMIT]},
        "warnings": warnings,
    }
