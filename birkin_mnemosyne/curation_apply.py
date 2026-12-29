from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import mnemosyne, supersession
from .identity_reader import parse_sections
from .mnemosyne import Mnemosyne
from .review_journal import Change, commit
from .vault_paths import archived_zone


def _append_related(path: Path, dex: Mnemosyne, target_title: str) -> bool:
    if dex.key_for_path(path) is None:
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if f"[[{target_title}]]" in text:
        return False
    related = next((section for section in parse_sections(text)
                    if section.level == 2 and section.heading == "Related"), None)
    if related is not None:
        lines = text.splitlines(keepends=True)
        before = "".join(lines[:related.line_end])
        after = "".join(lines[related.line_end:])
        separator = "" if before.endswith("\n") else "\n"
        new = before + separator + f"- [[{target_title}]]\n\n" + after
    else:
        new = text.rstrip() + f"\n\n## Related\n- [[{target_title}]]\n"
    mnemosyne.atomic_write(path, new)
    dex.note_written(path)
    return True


def apply_plan(accepted: list[dict], vault: Path,
               dex: Mnemosyne, *, now: datetime | None = None) -> list[dict]:
    bound = dex.entries()
    effected: list[dict] = []
    for op in accepted:
        kind = op["op"]
        try:
            if kind == "rezone":
                target = op["slug"]
                key = dex.key_for_path(vault / bound[target]["rel"])
                if key is None:
                    raise ValueError(f"note moved or removed: {bound[target]['rel']}")
                path = dex.rezone(key, op["zone"])
                bound[target] = {**bound[target], "rel": path.relative_to(vault).as_posix()}
                effected.append({"op": "rezone", "slug": op["slug"],
                                 "zone": op["zone"]})
            elif kind == "archive":
                target = op["slug"]
                key = dex.key_for_path(vault / bound[target]["rel"])
                if key is None:
                    raise ValueError(f"note moved or removed: {bound[target]['rel']}")
                path = dex.rezone(key, mnemosyne.ARCHIVE_ZONE)
                bound[target] = {**bound[target], "rel": path.relative_to(vault).as_posix()}
                effected.append({"op": "archive", "slug": op["slug"]})
            elif kind == "link":
                a, b = op["a"], op["b"]
                ok1 = _append_related(vault / bound[a]["rel"], dex, bound[b]["title"])
                ok2 = _append_related(vault / bound[b]["rel"], dex, bound[a]["title"])
                if ok1 or ok2:
                    effected.append({"op": "link", "a": a, "b": b})
            elif kind == "supersede":
                st, by = op["stale"], op["by"]
                try:
                    if st == by:
                        raise ValueError("self-supersede")
                    # Validate against the vault as it is NOW: an earlier op
                    # of this same plan may have changed either note.
                    current = dex.entries()
                    if st not in current or by not in current:
                        raise ValueError("unknown slug")
                    stale_entry, replacement_entry = current[st], current[by]
                    if archived_zone(str(stale_entry.get("zone") or "")):
                        raise ValueError("source note is archived")
                    if archived_zone(str(replacement_entry.get("zone") or "")):
                        raise ValueError("replacement note is archived")
                    stale_rel = str(stale_entry["rel"])
                    replacement_rel = str(replacement_entry["rel"])
                    if stale_rel == replacement_rel:
                        raise ValueError("a note cannot supersede itself")
                    edges: dict[str, str | None] = {
                        str(e["rel"]): (
                            supersession.state_from_meta(e)[0] or None)
                        for e in current.values()
                    }
                    if supersession.state_from_meta(stale_entry)[0] is not None:
                        raise ValueError("note already has superseded_by metadata")
                    if supersession.cycle_from(
                            replacement_rel,
                            {**edges, stale_rel: replacement_rel}) is not None:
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
