"""Read-only vault health report: notes, INDEX routes, capacity, stale files
and supersession state."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
import re
from typing import Any

from . import label_frontmatter, supersession
from .capacity import budget_from_env, capacity_report
from .memory import _is_expired
from .memory_index import MemoryIndexError
from .memory_index_integrity import check_index
from .mnemosyne import ReadOnlyMnemosyne
from .vault_paths import archived_zone

STALE_LIMIT = 50
_LEGACY_MARKER = re.compile(r"^>[ \t]*Superseded by \[\[", re.MULTILINE)
_SUPERSESSION_HEADER_KEYS = (
    supersession.SUPERSEDED_BY, supersession.SUPERSEDED_AT,
    supersession.SUPERSEDES,
)


def _supersession_report(root: Path,
                         entries: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Count declared state and report integrity issues without writing."""
    rel_entries = {str(e.get("rel")): e for e in entries.values()}
    issues: list[dict[str, Any]] = []
    edges: dict[str, str] = {}
    superseded = 0
    legacy_markers = 0
    for rel in sorted(rel_entries):
        entry = rel_entries[rel]
        try:
            raw = (root / rel).read_bytes()
        except OSError:
            continue
        text = raw.decode("utf-8-sig", errors="replace").replace(
            "\r\n", "\n").replace("\r", "\n")
        scan = label_frontmatter.inspect(raw)
        keys = list(scan.header_keys) if scan.present and scan.closed else []
        for key in _SUPERSESSION_HEADER_KEYS:
            if keys.count(key) > 1:
                issues.append({"kind": "duplicate_key", "note": rel,
                               "key": key})
        by = supersession.state_from_meta(entry)[0]
        if by is None and supersession.SUPERSEDED_BY in keys:
            by = ""   # the key is visible but its value could not be parsed
        if by:
            superseded += 1
            edges[rel] = by
            target = rel_entries.get(by)
            if target is None:
                issues.append({"kind": "broken_target", "note": rel,
                               "superseded_by": by})
            elif archived_zone(str(target.get("zone") or "")):
                issues.append({"kind": "target_archived", "note": rel,
                               "superseded_by": by})
        elif by == "":
            issues.append({"kind": "malformed_reference", "note": rel})
        elif _LEGACY_MARKER.search(text) is not None:
            # Old text-only markers are history, never supersession state.
            legacy_markers += 1

    # Cycles along superseded_by chains (including self-loops and chains
    # through a note that is itself superseded).
    state: dict[str, int] = {}
    for start in sorted(edges):
        if state.get(start) == 2:
            continue
        path: list[str] = []
        position: dict[str, int] = {}
        current: str | None = start
        while (current is not None and current in edges
               and current in rel_entries and state.get(current) != 2
               and current not in position):
            position[current] = len(path)
            path.append(current)
            current = edges[current]
        if current is not None and current in position:
            cycle = path[position[current]:]
            issues.append({"kind": "cycle", "note": min(cycle),
                           "superseded_by": edges[min(cycle)],
                           "notes": cycle})
        for node in path:
            state[node] = 2
    issues.sort(key=lambda item: (item["note"], item["kind"]))
    return {"superseded": superseded, "legacy_markers": legacy_markers,
            "ok": not issues, "issues": issues}


def diagnose_vault(vault: str | Path) -> dict[str, Any]:
    """Report vault health without writing anything into the vault.

    ``ok`` is false when an enabled INDEX has orphans, dangling routes or
    integrity errors, or when the active vault exceeds its capacity budget.
    A vault without an INDEX is valid: the INDEX section is disabled and its
    lack of routes is not reported as a problem.
    """
    root = Path(vault).resolve()
    dex = ReadOnlyMnemosyne(root)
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
    supersession_payload = _supersession_report(root, entries)
    supersession_ok = not supersession_payload["issues"]
    warnings = list(dict.fromkeys([
        *capacity.get("warnings", []),
        *(checked.warnings if checked.enabled else ()),
        *(f"supersession {issue['kind']}: {issue['note']}"
          for issue in supersession_payload["issues"]),
    ]))
    index_ok = (not checked.enabled) or checked.ok
    return {
        "vault": str(root),
        "ok": index_ok and capacity_ok and supersession_ok,
        "notes": {
            "total": len(active) + archived + expired,
            "active": len(active),
            "archived": archived,
            "expired": expired,
            "superseded": supersession_payload["superseded"],
            "by_zone": dict(sorted(by_zone.items())),
            "by_type": dict(sorted(by_type.items())),
        },
        "index": index_payload,
        "capacity": capacity,
        "stale": {"total": len(stale), "notes": stale[:STALE_LIMIT]},
        "supersession": supersession_payload,
        "warnings": warnings,
    }
