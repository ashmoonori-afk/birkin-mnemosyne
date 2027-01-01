from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import mnemosyne, supersession
from .identity_reader import parse_sections
from .mnemosyne import Mnemosyne
from .review_journal import Change, commit
from .vault_paths import archived_zone


def _append_related(path: Path, dex: Mnemosyne, target_title: str, *,
                    auto: bool = False) -> bool:
    """Append one reciprocal link line unless that title is already linked.

    ``auto=True`` tags the generated line with ``AUTO_LINK_MARKER`` so graph
    retrieval can weigh it below manually authored links.  Manual link and
    supersede ops keep the plain ``[[Title]]`` form; a target already linked
    by hand is never duplicated as an auto link.
    """
    if dex.key_for_path(path) is None:
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if f"[[{target_title}]]" in text:
        return False
    suffix = f" {mnemosyne.AUTO_LINK_MARKER}" if auto else ""
    related = next((section for section in parse_sections(text)
                    if section.level == 2 and section.heading == "Related"), None)
    if related is not None:
        lines = text.splitlines(keepends=True)
        before = "".join(lines[:related.line_end])
        after = "".join(lines[related.line_end:])
        separator = "" if before.endswith("\n") else "\n"
        new = before + separator + f"- [[{target_title}]]{suffix}\n\n" + after
    else:
        new = text.rstrip() + f"\n\n## Related\n- [[{target_title}]]{suffix}\n"
    mnemosyne.atomic_write(path, new)
    dex.note_written(path)
    return True


def apply_plan(accepted: list[dict], vault: Path,
               dex: Mnemosyne, *, now: datetime | None = None,
               bindings: dict[str, str] | None = None) -> list[dict]:
    """Apply gate-accepted ops.

    References are bound to their vault-relative paths as seen at plan start
    (``bindings``, or the initial index when called directly).  A link or
    rezone earlier in the plan can reassign a bare duplicate-stem key, but it
    never retargets a later op: an identity follows its own file moves.
    """
    bound = dex.entries()
    if bindings is None:
        bindings = supersession.freeze_bindings(bound)
    bindings = {str(ref): str(rel) for ref, rel in bindings.items()}
    initial_by_id = {str(entry["rel"]): entry for entry in bound.values()}
    # Identity (plan-start path) -> current path after earlier accepted moves.
    moved: dict[str, str] = {}
    effected: list[dict] = []

    def _ident(ref: str) -> str:
        ident = bindings.get(ref)
        if ident is None:
            raise ValueError(f"unknown slug {ref!r}")
        return ident

    def _current_rel(ident: str) -> str:
        return moved.get(ident, ident)

    for op in accepted:
        kind = op["op"]
        try:
            if kind == "rezone":
                target = op["slug"]
                ident = _ident(target)
                rel = _current_rel(ident)
                key = dex.key_for_path(vault / rel)
                if key is None:
                    raise ValueError(f"note moved or removed: {rel}")
                path = dex.rezone(key, op["zone"])
                new_rel = path.relative_to(vault).as_posix()
                moved[ident] = new_rel
                if target in bound:
                    bound[target] = {**bound[target], "rel": new_rel}
                effected.append({"op": "rezone", "slug": op["slug"],
                                 "zone": op["zone"]})
            elif kind == "archive":
                target = op["slug"]
                ident = _ident(target)
                rel = _current_rel(ident)
                key = dex.key_for_path(vault / rel)
                if key is None:
                    raise ValueError(f"note moved or removed: {rel}")
                path = dex.rezone(key, mnemosyne.ARCHIVE_ZONE)
                new_rel = path.relative_to(vault).as_posix()
                moved[ident] = new_rel
                if target in bound:
                    bound[target] = {**bound[target], "rel": new_rel}
                effected.append({"op": "archive", "slug": op["slug"]})
            elif kind == "link":
                a, b = op["a"], op["b"]
                auto = op.get("auto") is True
                a_ident, b_ident = _ident(a), _ident(b)
                ok1 = _append_related(
                    vault / _current_rel(a_ident), dex,
                    str(initial_by_id[b_ident]["title"]), auto=auto)
                ok2 = _append_related(
                    vault / _current_rel(b_ident), dex,
                    str(initial_by_id[a_ident]["title"]), auto=auto)
                if ok1 or ok2:
                    effected.append({"op": "link", "a": a, "b": b})
            elif kind == "supersede":
                st, by = op["stale"], op["by"]
                try:
                    if st == by:
                        raise ValueError("self-supersede")
                    stale_ident, replacement_ident = _ident(st), _ident(by)
                    if stale_ident == replacement_ident:
                        raise ValueError("self-supersede")
                    # Frozen plan-start identity: an earlier link/rezone may
                    # have moved the bare key to another same-stem file, but
                    # this op still names the note it named at plan start; a
                    # move of that same note is followed.
                    stale_rel = _current_rel(stale_ident)
                    replacement_rel = _current_rel(replacement_ident)
                    supersession.validate_reference_path(stale_rel)
                    supersession.validate_reference_path(replacement_rel)
                    current = dex.entries()
                    current_by_rel = {
                        str(entry["rel"]): entry for entry in current.values()}
                    stale_entry = current_by_rel.get(stale_rel)
                    replacement_entry = current_by_rel.get(replacement_rel)
                    if stale_entry is None or replacement_entry is None:
                        missing = (stale_rel if stale_entry is None
                                   else replacement_rel)
                        raise ValueError(f"note moved or removed: {missing}")
                    if archived_zone(str(stale_entry.get("zone") or "")):
                        raise ValueError("source note is archived")
                    if archived_zone(str(replacement_entry.get("zone") or "")):
                        raise ValueError("replacement note is archived")
                    if stale_rel == replacement_rel:
                        raise ValueError("a note cannot supersede itself")
                    # Cycle edges use stable plan-start identities, so moving
                    # a note earlier in the same plan cannot hide a cycle.
                    reverse: dict[str, str] = {}
                    for ident in set(bindings.values()):
                        reverse[_current_rel(ident)] = ident
                    for rel in current_by_rel:
                        reverse.setdefault(rel, rel)
                    edges: dict[str, str | None] = {}
                    for entry in current.values():
                        ident = reverse.get(
                            str(entry["rel"]), str(entry["rel"]))
                        linked = supersession.state_from_meta(entry)[0] or None
                        edges[ident] = (reverse.get(linked, linked)
                                        if linked else None)
                    if supersession.state_from_meta(stale_entry)[0] is not None:
                        raise ValueError("note already has superseded_by metadata")
                    if supersession.cycle_from(
                            replacement_ident,
                            {**edges,
                             stale_ident: replacement_ident}) is not None:
                        raise ValueError("supersede cycle")
                    stale_path = vault / stale_rel
                    replacement_path = vault / replacement_rel
                    stale_raw = stale_path.read_bytes()
                    replacement_raw = replacement_path.read_bytes()
                    stamp = supersession.utc_stamp(now)
                    new_stale, new_replacement = supersession.compose_supersede(
                        stale_raw, replacement_raw,
                        stale_title=str(stale_entry["title"]),
                        replacement_title=str(replacement_entry["title"]),
                        stale_rel=stale_rel, replacement_rel=replacement_rel,
                        now=now)
                    # One journaled transaction carries BOTH original images
                    # and hashes: review_journal.commit restores the exact
                    # bytes on a handled failure and refuses an unsafe undo.
                    receipt = commit(
                        vault, f"curation-supersede:{st}->{by}", "supersede",
                        "", "first",
                        (Change(stale_rel, stale_rel, stale_raw, new_stale),
                         Change(replacement_rel, replacement_rel,
                                replacement_raw, new_replacement)))
                    dex.refresh()
                    bound[st] = {**stale_entry,
                                 "superseded_by": replacement_rel,
                                 "superseded_at": stamp}
                    bound[by] = {**replacement_entry,
                                 "rel": replacement_rel}
                    effected.append({
                        "op": "supersede", "stale": st, "by": by,
                        "transaction_id": receipt.transaction_id,
                    })
                except (ValueError, OSError) as exc:
                    effected.append({"op": "supersede", "stale": st,
                                     "by": by, "error": str(exc)})
        except (ValueError, OSError) as exc:
            effected.append({"op": kind, "error": str(exc)})
    return effected
