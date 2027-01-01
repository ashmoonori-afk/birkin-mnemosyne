from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from . import mnemosyne, supersession
from .curation_contract import (
    ARCHIVE_CAP_FRACTION,
    ARCHIVE_CAP_MIN,
    DENSE_LINK_LIMIT,
    MAX_DENSE_LINKS,
    OPS,
    PROTECT_TYPES,
    GateResult,
)
from .mnemosyne import Mnemosyne
from .vault_paths import archived_zone


def _is_protected(dex: Mnemosyne, s: str, snap: dict[str, dict]) -> bool:
    e = snap.get(s)
    if e is None:
        return False
    if e.get("polarity") == "negative":
        return True
    if e.get("type") in PROTECT_TYPES:
        return True
    zone = e.get("zone") or ""
    if zone and not archived_zone(zone) and e.get("links"):
        return True
    return False


def validate_clamp(plan: dict[str, Any], dex: Mnemosyne,
                   snap: dict[str, dict],
                   now: datetime | None = None,
                   *, bindings: dict[str, str] | None = None) -> GateResult:
    now = now or datetime.now(timezone.utc)
    res = GateResult()
    known = set(snap)
    indexed = dex.entries()
    if bindings is None:
        bindings = supersession.freeze_bindings(indexed)
    bindings = {str(ref): str(rel) for ref, rel in bindings.items()}
    initial_by_id = {str(e.get("rel")): e for e in indexed.values()}
    # Superseded_by edges keyed by the stable plan-start path identity, so an
    # earlier link/rezone rekeying a duplicate stem cannot retarget an op.
    edges: dict[str, str | None] = {
        ident: supersession.state_from_meta(entry)[0] or None
        for ident, entry in initial_by_id.items()
    }
    # Identity -> path after earlier accepted rezone ops of this plan.
    moved: dict[str, str] = {}
    active = [s for s, e in snap.items()
              if not archived_zone(str(e.get("zone") or ""))]
    raw_archive_cap = (
        max(ARCHIVE_CAP_MIN,
            math.ceil(ARCHIVE_CAP_FRACTION * max(1, len(active))))
        if active else 0
    )
    res.archive_cap = min(raw_archive_cap, max(0, len(active) - 1))

    def _str_field(raw: dict[str, Any], key: str) -> str | None:
        v = raw.get(key)
        return v if isinstance(v, str) else None

    archive_ops: list[dict[str, Any]] = []
    for raw in plan.get("ops", []):
        if not isinstance(raw, dict):
            res.drop({"op": "?"}, "not an object")
            continue
        op = raw.get("op")
        if not isinstance(op, str) or op not in OPS:
            res.drop({"op": str(op)[:40]}, f"unknown op {op!r}"[:60])
            continue
        if op == "rezone":
            s, zone = _str_field(raw, "slug"), raw.get("zone")
            if s is None or s not in known:
                res.drop(raw, "unknown slug")
            elif not isinstance(zone, str):
                res.drop(raw, "invalid zone name")
            elif zone.strip().lower().replace(" ", "") == mnemosyne.ARCHIVE_ZONE:
                res.drop(raw, "rezone_to_archive_rejected")
            else:
                try:
                    # the same shared normalization contract actual rezone
                    # applies: nested full parents and human-named folders
                    # are accepted, archive components are refused, and the
                    # accepted op carries the exact canonical zone string.
                    canonical = mnemosyne.normalize_zone(zone)
                except ValueError:
                    res.drop(raw, "invalid zone name")
                else:
                    if not canonical:
                        res.drop(raw, "rezone needs a real zone")
                    else:
                        res.accepted.append({**raw, "zone": canonical})
                        ident = bindings.get(str(s))
                        if ident is not None:
                            old_rel = moved.get(ident, ident)
                            basename = old_rel.rsplit("/", 1)[-1]
                            moved[ident] = f"{canonical}/{basename}"
        elif op == "link":
            a, b = _str_field(raw, "a"), _str_field(raw, "b")
            if a is None or b is None or a not in known or b not in known:
                res.drop(raw, "unknown slug")
            elif a == b:
                res.drop(raw, "self-link")
            else:
                # Link provenance is decided by the executor, never by the
                # model: a plan's link op is a manual/explicit link, while
                # _dense_zone_links marks its generated links auto below.
                res.accepted.append(
                    {key: value for key, value in raw.items()
                     if key != "auto"})
        elif op == "supersede":
            st, by = _str_field(raw, "stale"), _str_field(raw, "by")
            stale_ident = bindings.get(st) if st is not None else None
            replacement_ident = bindings.get(by) if by is not None else None
            if (st is None or by is None or st not in indexed
                    or by not in indexed or stale_ident is None
                    or replacement_ident is None):
                res.drop(raw, "unknown slug")
            elif st == by or stale_ident == replacement_ident:
                res.drop(raw, "self-supersede")
            elif st not in known:
                res.drop(raw, "source note is archived")
            elif by not in known:
                res.drop(raw, "replacement note is archived")
            else:
                stale_rel = moved.get(stale_ident, stale_ident)
                replacement_rel = moved.get(replacement_ident,
                                            replacement_ident)
                try:
                    supersession.validate_reference_path(stale_rel)
                    supersession.validate_reference_path(replacement_rel)
                except supersession.SupersessionError as exc:
                    res.drop(raw, str(exc))
                else:
                    # Refuse to overwrite history: an existing superseded_by
                    # key (valid or malformed) or an earlier accepted op on
                    # the same source is never replaced, even by the same
                    # pair.
                    if (edges.get(stale_ident) is not None
                            or supersession.state_from_meta(
                                indexed[st])[0] is not None):
                        res.drop(raw, "already superseded")
                    elif supersession.cycle_from(
                            replacement_ident,
                            {**edges,
                             stale_ident: replacement_ident}) is not None:
                        res.drop(raw, "supersede cycle")
                    else:
                        # Simulate this edge for later ops of the same plan.
                        # A replacement may itself be (or become) superseded:
                        # chains A->B->C are valid; only a cycle is refused.
                        edges[stale_ident] = replacement_ident
                        res.accepted.append(raw)
        elif op == "archive":
            s = _str_field(raw, "slug")
            if s is None or s not in known:
                res.drop(raw, "unknown slug")
            elif archived_zone(str(snap[s].get("zone") or "")):
                res.drop(raw, "already archived")
            elif _is_protected(dex, s, snap):
                res.drop(raw, "protected note")
            else:
                archive_ops.append(raw)

    if archive_ops:
        archive_ops.sort(key=lambda o: dex.effective_of(o["slug"], now))
        for keep in archive_ops[:res.archive_cap]:
            res.accepted.append(keep)
        for over in archive_ops[res.archive_cap:]:
            res.drop(over, f"archive_capped (>{res.archive_cap})")
    return res


def _dense_zone_links(accepted: list[dict[str, Any]],
                      snap: dict[str, dict]) -> list[dict[str, Any]]:
    """Expand rezones into links between each moved note and its zone-mates.

    Only pairs that include a note this plan moved into the zone are added
    (not every pair of the zone), each moved note gets at most
    ``DENSE_LINK_LIMIT`` new links, and one plan adds at most
    ``MAX_DENSE_LINKS``. Zone-mates are chosen deterministically: the other
    notes moved into the same zone first, then the remaining zone-mates, each
    group in sorted slug order.
    """
    touched_zones = {
        op["zone"] for op in accepted
        if op.get("op") == "rezone" and isinstance(op.get("zone"), str)
    }
    if not touched_zones:
        return accepted
    excluded = {
        str(op[field])
        for op in accepted
        if op.get("op") == "supersede"
        for field in ("stale", "by")
    }

    def _linkable(s: str) -> bool:
        e = snap.get(s)
        return (
            e is not None
            and not archived_zone(str(e.get("zone") or ""))
            and e.get("polarity") != "negative"
            and e.get("type") not in PROTECT_TYPES
            and s not in excluded
        )

    final_zone = {
        s: str(e.get("zone") or "")
        for s, e in snap.items()
        if _linkable(s)
    }
    moved: set[str] = set()
    for op in accepted:
        kind = op.get("op")
        if kind == "rezone":
            slug = str(op["slug"])
            if _linkable(slug):
                final_zone[slug] = str(op["zone"])
                if str(snap[slug].get("zone") or "") != str(op["zone"]):
                    moved.add(slug)
        elif kind == "archive":
            final_zone[str(op["slug"])] = mnemosyne.ARCHIVE_ZONE

    pairs = {
        frozenset((str(op["a"]), str(op["b"])))
        for op in accepted
        if op.get("op") == "link"
    }
    expanded = list(accepted)
    added_total = 0
    for zone in sorted(touched_zones):
        if archived_zone(zone):
            continue
        slugs = sorted(s for s, z in final_zone.items() if z == zone)
        movers = [s for s in slugs if s in moved]
        for m in movers:
            added = 0
            mates = ([s for s in movers if s != m]
                     + [s for s in slugs if s != m and s not in moved])
            for other in mates:
                if added >= DENSE_LINK_LIMIT or added_total >= MAX_DENSE_LINKS:
                    break
                a, b = sorted((m, other))
                pair = frozenset((a, b))
                if pair in pairs:
                    continue
                expanded.append({"op": "link", "a": a, "b": b,
                                 "auto": True,
                                 "reason": f"dense zone link: {zone}"})
                pairs.add(pair)
                added += 1
                added_total += 1
    return expanded
