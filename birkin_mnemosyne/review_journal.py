"""Before/post image and exclusive-creation journal with checked recovery."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import tempfile
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeAlias, TypedDict

from .atomic import (
    ExclusiveCopyError,
    atomic_create_bytes,
    atomic_write_bytes,
    sync_directory,
)
from .journal_moves import (
    find_source_capture,
    find_target_capture,
    publish_move,
    restore_move,
)
from .mnemosyne import Mnemosyne
from .vault_paths import OBSERVATION_ZONE, checked_note_path, hidden_or_cache

State = Literal["prepared", "committed", "rolled-back", "recovery-required", "undone"]


class ReviewError(ValueError):
    """Unsafe, stale or incomplete review operation."""


@dataclass(frozen=True, slots=True)
class Change:
    source: str
    target: str
    before: bytes
    after: bytes


@dataclass(frozen=True, slots=True)
class Receipt:
    transaction_id: str
    state: State
    journal_path: str


@dataclass(frozen=True, slots=True)
class Creation:
    """One new file to publish exclusively (used by observation notes)."""

    path: str
    after: bytes


class ImageRecord(TypedDict):
    source: str
    target: str
    before: str
    after: str
    before_sha256: str
    after_sha256: str


class Manifest(TypedDict):
    version: int
    transaction_id: str
    question_id: str
    choice: str
    merged_body: str
    survivor: str
    state: State
    changes: list[ImageRecord]


class CreationRecord(TypedDict):
    path: str
    after: str
    after_sha256: str


class CreationManifest(TypedDict):
    version: int
    kind: str
    transaction_id: str
    state: State
    creations: list[CreationRecord]


JsonValue: TypeAlias = str | int | float | bool | None | list["JsonValue"] | \
    dict[str, "JsonValue"]
_load_json: Callable[[str], JsonValue] = json.loads


def _decode_creation_manifest(raw: dict[str, object]) -> CreationManifest:
    transaction_id = raw.get("transaction_id")
    state = raw.get("state")
    records = raw.get("creations")
    if (raw.get("kind") != "observation-create"
            or not isinstance(transaction_id, str)
            or state not in {"prepared", "committed", "rolled-back",
                             "recovery-required", "undone"}
            or not isinstance(records, list)):
        raise ReviewError("malformed journal")
    creations: list[CreationRecord] = []
    for record in records:
        match record:
            case {"path": str() as path, "after": str() as after,
                  "after_sha256": str() as after_hash}:
                creations.append({
                    "path": path, "after": after, "after_sha256": after_hash,
                })
            case _:
                raise ReviewError("malformed journal image")
    return {
        "version": 2, "kind": "observation-create",
        "transaction_id": transaction_id,
        "state": state,  # type: ignore[typeddict-item]
        "creations": creations,
    }


def _decode_manifest(text: str) -> Manifest | CreationManifest:
    """Parse the versioned disk record before trusting its image fields."""
    try:
        raw = _load_json(text)
    except ValueError as exc:
        raise ReviewError("malformed journal") from exc
    if isinstance(raw, dict) and type(raw.get("version")) is int \
            and raw.get("version") == 2:
        return _decode_creation_manifest(raw)
    match raw:
        case {
            "version": version, "transaction_id": str() as transaction_id,
            "question_id": str() as question_id, "choice": str() as choice,
            "merged_body": str() as merged_body, "survivor": str() as survivor,
            "state": ("prepared" | "committed" | "rolled-back" |
                      "recovery-required" | "undone") as state,
            "changes": records,
        }:
            if type(version) is not int or version != 1:
                raise ReviewError("invalid journal version")
            if not isinstance(records, list):
                raise ReviewError("malformed journal changes")
            changes: list[ImageRecord] = []
            for record in records:
                match record:
                    case {
                        "source": str() as source, "target": str() as target,
                        "before": str() as before, "after": str() as after,
                        "before_sha256": str() as before_hash,
                        "after_sha256": str() as after_hash,
                    }:
                        changes.append({
                            "source": source, "target": target,
                            "before": before, "after": after,
                            "before_sha256": before_hash, "after_sha256": after_hash,
                        })
                    case _:
                        raise ReviewError("malformed journal image")
            return {
                "version": 1, "transaction_id": transaction_id,
                "question_id": question_id, "choice": choice,
                "merged_body": merged_body, "survivor": survivor,
                "state": state, "changes": changes,
            }
        case _:
            raise ReviewError("malformed journal")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _save(path: Path, manifest: Manifest | CreationManifest) -> None:
    atomic_write_bytes(path, (json.dumps(
        manifest, ensure_ascii=False, indent=2,
    ) + "\n").encode("utf-8"))


def _safe(vault: Path, relative: str) -> Path:
    if not relative or Path(relative).is_absolute() or \
            not relative.lower().endswith(".md"):
        raise ReviewError(f"unsafe journal path: {relative!r}")
    try:
        return checked_note_path(vault, relative)
    except ValueError as exc:
        raise ReviewError(f"unsafe journal path: {relative!r}") from exc


def _safe_creation(vault: Path, relative: str) -> Path:
    """Only direct ``observations/<slug>.md`` files may be creation targets."""
    if (not isinstance(relative, str) or not relative
            or "\\" in relative or relative.startswith("/")
            or re.match(r"^[A-Za-z]:", relative) is not None):
        raise ReviewError(f"unsafe journal path: {relative!r}")
    parts = relative.split("/")
    if (len(parts) != 2 or parts[0] != OBSERVATION_ZONE
            or not parts[1].lower().endswith(".md") or len(parts[1]) <= 3
            or any(part in ("", ".", "..") or hidden_or_cache(part)
                   or part.endswith((" ", ".")) or part != part.strip()
                   or any(ord(ch) < 32 or ord(ch) == 127
                          or ch in '<>:"|?*' for ch in part)
                   for part in parts)):
        raise ReviewError(f"unsafe journal path: {relative!r}")
    try:
        return checked_note_path(vault, relative)
    except ValueError as exc:
        raise ReviewError(f"unsafe journal path: {relative!r}") from exc


def _journal_ref(vault: Path, path: Path) -> str:
    """Vault-relative journal path for error text; never the absolute path."""
    try:
        return path.relative_to(vault).as_posix()
    except ValueError:
        return path.name


def _refresh(vault: Path) -> None:
    Mnemosyne(vault).refresh()


def _replace_captured(
    captures: Path, source: Path, expected: bytes, replacement: bytes,
) -> None:
    """Keep the actual overwritten inode, not just an earlier source snapshot."""
    if captures.is_symlink() or not captures.resolve().is_relative_to(captures.parent.parent):
        raise ReviewError("unsafe source capture directory")
    captures.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(dir=captures, prefix=f"{source.stem[:24]}-"))
    captured = directory / "source.snapshot"
    _ = source.rename(captured)
    try:
        if captured.is_symlink():
            raise ReviewError("source became a symlink at the destructive handoff")
        with captured.open("rb+") as stream:
            actual = stream.read()
            os.fsync(stream.fileno())
        sync_directory(directory)
        sync_directory(captures)
        sync_directory(captures.parent)
        sync_directory(source.parent)
        if actual != expected:
            raise ReviewError("source changed at the destructive handoff")
        atomic_create_bytes(source, replacement, mode=stat.S_IMODE(captured.stat().st_mode))
        if captured.read_bytes() != expected:
            raise ReviewError("captured source changed during publication")
    except (ExclusiveCopyError, FileExistsError):
        # An uncertain copy or a new arrival must not be moved during rollback.
        raise
    except (OSError, ValueError):
        try:
            try:
                os.link(captured, source)
            except FileExistsError:
                raise
            except OSError:
                # No hard-link support: copy back, still never replacing a new arrival.
                atomic_create_bytes(
                    source, captured.read_bytes(), mode=stat.S_IMODE(captured.stat().st_mode),
                )
            sync_directory(source.parent)
        except FileExistsError:
            # A new arrival owns this path. Its predecessor remains captured.
            pass
        raise


def _restore(vault: Path, changes: tuple[Change, ...], captures: Path) -> None:
    for change in changes:
        source, target = _safe(vault, change.source), _safe(vault, change.target)
        if source == target:
            if source.read_bytes() != change.before:
                _replace_captured(captures, source, change.after, change.before)
        else:
            restore_move(captures, source, target, change.before, change.after)
    _refresh(vault)


def commit(
    vault: Path, question_id: str, choice: str, merged_body: str,
    survivor: str, changes: tuple[Change, ...],
) -> Receipt:
    """Caller holds canonical vault lock; original bytes precede all mutations."""
    transaction_id = uuid.uuid4().hex
    path = vault / ".mnemosyne-reviews" / f"{transaction_id}.json"
    captures = path.with_suffix(".sources")
    manifest: Manifest = {
        "version": 1, "transaction_id": transaction_id,
        "question_id": question_id, "choice": choice,
        "merged_body": merged_body, "survivor": survivor,
        "state": "prepared",
        "changes": [{
            "source": c.source, "target": c.target,
            "before": base64.b64encode(c.before).decode("ascii"),
            "after": base64.b64encode(c.after).decode("ascii"),
            "before_sha256": _digest(c.before), "after_sha256": _digest(c.after),
        } for c in changes],
    }
    for change in changes:
        source, target = _safe(vault, change.source), _safe(vault, change.target)
        if source.read_bytes() != change.before or \
                (source != target and target.exists()):
            raise ReviewError("transaction precondition changed")
    _save(path, manifest)
    attempted: list[Change] = []
    try:
        for change in changes:
            source, target = _safe(vault, change.source), _safe(vault, change.target)
            if source != target:
                target.parent.mkdir(parents=True, exist_ok=True)
                # Mark the move attempted before its first publication so a
                # failure after exclusive creation still rolls back.
                attempted.append(change)
                publish_move(
                    captures, source, target, change.before, change.after,
                )
            elif change.before != change.after:
                # Publication can succeed before a later I/O error. Restoration
                # checks the current image and skips an already-restored source.
                attempted.append(change)
                _replace_captured(captures, target, change.before, change.after)
        _refresh(vault)
        manifest["state"] = "committed"
        _save(path, manifest)
    except (ExclusiveCopyError, FileExistsError) as exc:
        manifest["state"] = "recovery-required"
        try:
            _save(path, manifest)
        except OSError as save_error:
            # The prepared journal and captured inode still retain the originals.
            raise ReviewError(f"recovery required: {_journal_ref(vault, path)}") from save_error
        raise ReviewError(f"recovery required: {_journal_ref(vault, path)}") from exc
    except (OSError, ValueError) as exc:
        try:
            _restore(vault, tuple(attempted), captures)
        except (OSError, ValueError) as rollback_error:
            manifest["state"] = "recovery-required"
            try:
                _save(path, manifest)
            except OSError:
                # The prepared journal still contains all original bytes.
                raise ReviewError(f"recovery required: {_journal_ref(vault, path)}") from rollback_error
            raise ReviewError(f"recovery required: {_journal_ref(vault, path)}") from rollback_error
        manifest["state"] = "rolled-back"
        _save(path, manifest)
        raise ReviewError(f"transaction rolled back: {_journal_ref(vault, path)}") from exc
    return Receipt(transaction_id, "committed", path.relative_to(vault).as_posix())


def commit_creations(vault: Path, creations: Sequence[Creation]) -> Receipt:
    """Create new derived files exclusively as one journaled transaction.

    Caller holds the canonical vault lock. Every creation target must be a new
    direct ``observations/<slug>.md`` file. A handled failure removes the files
    this call published only while their bytes are still exactly the written
    post-image; an uncertain publication or a changed image leaves the journal
    ``recovery-required`` for checked :func:`undo_receipt`.
    """
    items = tuple(creations)
    if not items:
        raise ReviewError("no creations to commit")
    seen: set[str] = set()
    for item in items:
        if not isinstance(item.after, bytes):
            raise ReviewError("creation image must be bytes")
        if item.path in seen:
            raise ReviewError(f"duplicate creation path: {item.path}")
        seen.add(item.path)
        target = _safe_creation(vault, item.path)
        if target.exists() or target.is_symlink():
            raise ReviewError(f"target already exists: {item.path}")
    transaction_id = uuid.uuid4().hex
    path = vault / ".mnemosyne-reviews" / f"{transaction_id}.json"
    manifest: CreationManifest = {
        "version": 2, "kind": "observation-create",
        "transaction_id": transaction_id, "state": "prepared",
        "creations": [{
            "path": item.path,
            "after": base64.b64encode(item.after).decode("ascii"),
            "after_sha256": _digest(item.after),
        } for item in items],
    }
    _save(path, manifest)
    attempted: list[Creation] = []
    try:
        for item in items:
            target = _safe_creation(vault, item.path)
            # Mark attempted before publication: an exclusive no-hardlink
            # copy can fail after creating the destination.
            attempted.append(item)
            atomic_create_bytes(target, item.after)
        _refresh(vault)
        manifest["state"] = "committed"
        _save(path, manifest)
    except (ExclusiveCopyError, FileExistsError) as exc:
        manifest["state"] = "recovery-required"
        try:
            _save(path, manifest)
        except OSError as save_error:
            raise ReviewError(
                f"recovery required: {_journal_ref(vault, path)}",
            ) from save_error
        raise ReviewError(
            f"recovery required: {_journal_ref(vault, path)}") from exc
    except (OSError, ValueError) as exc:
        try:
            for item in reversed(attempted):
                target = _safe_creation(vault, item.path)
                if not target.exists() and not target.is_symlink():
                    continue
                if (target.is_symlink() or not target.is_file()
                        or target.read_bytes() != item.after):
                    raise OSError(
                        f"created file changed; refusing rollback: {item.path}")
                target.unlink()
            _refresh(vault)
        except (OSError, ValueError) as rollback_error:
            manifest["state"] = "recovery-required"
            try:
                _save(path, manifest)
            except OSError:
                raise ReviewError(
                    f"recovery required: {_journal_ref(vault, path)}",
                ) from rollback_error
            raise ReviewError(
                f"recovery required: {_journal_ref(vault, path)}",
            ) from rollback_error
        manifest["state"] = "rolled-back"
        _save(path, manifest)
        raise ReviewError(
            f"transaction rolled back: {_journal_ref(vault, path)}") from exc
    return Receipt(transaction_id, "committed",
                   path.relative_to(vault).as_posix())


def _undo_creations(vault: Path, path: Path, raw: CreationManifest,
                    transaction_id: str) -> Receipt:
    """Remove created observation files only while every byte image matches."""
    if raw.get("state") not in {"committed", "prepared", "recovery-required"}:
        raise ReviewError("transaction is already restored")
    recovering = raw["state"] != "committed"
    creations: list[tuple[str, Path, bytes]] = []
    for record in raw["creations"]:
        try:
            after = base64.b64decode(record["after"], validate=True)
        except ValueError as exc:
            raise ReviewError("malformed journal image encoding") from exc
        if _digest(after) != record["after_sha256"]:
            raise ReviewError("journal image hash mismatch")
        target = _safe_creation(vault, record["path"])
        creations.append((record["path"], target, after))
    # Validate every image before removing anything.
    for relative, target, after in creations:
        if target.is_symlink():
            raise ReviewError(f"post-image changed; refusing undo: {relative}")
        if not target.exists():
            if recovering:
                continue
            raise ReviewError(f"post-image changed; refusing undo: {relative}")
        if not target.is_file():
            raise ReviewError(f"post-image changed; refusing undo: {relative}")
        try:
            current = target.read_bytes()
        except OSError as exc:
            raise ReviewError(
                f"post-image unreadable; refusing undo: {relative}") from exc
        if current != after:
            raise ReviewError(f"post-image changed; refusing undo: {relative}")
    # Persist recovery intent before the first removal. Missing created files
    # are tolerated in this phase so an interrupted undo can be retried.
    raw["state"] = "recovery-required"
    _save(path, raw)
    try:
        for relative, target, after in creations:
            if not target.exists() and not target.is_symlink():
                continue
            if (target.is_symlink() or not target.is_file()
                    or target.read_bytes() != after):
                raise ReviewError(
                    f"post-image changed; refusing undo: {relative}")
            target.unlink()
        _refresh(vault)
        raw["state"] = "undone"
        _save(path, raw)
    except (OSError, ValueError) as exc:
        raise ReviewError(
            f"recovery required: {_journal_ref(vault, path)}") from exc
    return Receipt(transaction_id, "undone",
                   path.relative_to(vault).as_posix())


def transaction_kind(vault: Path, transaction_id: str) -> str:
    """Read and validate a journal's kind without changing any file.

    Returns ``"observation-create"`` for the version 2 creation journal and
    ``"review"`` for ordinary version 1 review/curation/handoff journals.
    Malformed, tampered or unknown transactions raise :class:`ReviewError`.
    """
    if not re.fullmatch(r"[a-f0-9]{32}", transaction_id):
        raise ReviewError("invalid transaction id")
    path = vault / ".mnemosyne-reviews" / f"{transaction_id}.json"
    try:
        raw = _decode_manifest(path.read_text(encoding="utf-8"))
    except UnicodeError as exc:
        raise ReviewError("malformed journal encoding") from exc
    except OSError as exc:
        raise ReviewError(
            f"journal not found or unreadable for transaction {transaction_id}"
        ) from exc
    if raw.get("transaction_id") != transaction_id:
        raise ReviewError("invalid journal identity")
    if raw["version"] == 2 and raw["kind"] == "observation-create":
        return "observation-create"
    if raw["version"] == 1:
        return "review"
    raise ReviewError("invalid journal identity")


def undo_receipt(vault: Path, transaction_id: str) -> Receipt:
    """Validate every image before restoring any; permit checked partial recovery."""
    if not re.fullmatch(r"[a-f0-9]{32}", transaction_id):
        raise ReviewError("invalid transaction id")
    path = vault / ".mnemosyne-reviews" / f"{transaction_id}.json"
    try:
        raw = _decode_manifest(path.read_text(encoding="utf-8"))
    except UnicodeError as exc:
        raise ReviewError("malformed journal encoding") from exc
    if raw.get("transaction_id") != transaction_id:
        raise ReviewError("invalid journal identity")
    if raw["version"] == 2 and raw["kind"] == "observation-create":
        return _undo_creations(vault, path, raw, transaction_id)  # type: ignore[arg-type]
    if raw.get("version") != 1:
        raise ReviewError("invalid journal identity")
    if raw.get("state") not in {"committed", "prepared", "recovery-required"}:
        raise ReviewError("transaction is already restored")
    recovering = raw["state"] != "committed"
    captures = path.with_suffix(".sources")
    changes: list[Change] = []
    for record in raw["changes"]:
        try:
            before = base64.b64decode(record["before"], validate=True)
            after = base64.b64decode(record["after"], validate=True)
        except ValueError as exc:
            raise ReviewError("malformed journal image encoding") from exc
        if _digest(before) != record["before_sha256"] or \
                _digest(after) != record["after_sha256"]:
            raise ReviewError("journal image hash mismatch")
        change = Change(record["source"], record["target"], before, after)
        source, target = _safe(vault, change.source), _safe(vault, change.target)
        source_data = source.read_bytes() if source.exists() else None
        target_data = target.read_bytes() if target.exists() else None
        post_image = target_data == after and (
            source == target or source_data is None
        )
        before_image = source_data == before and (
            source == target or target_data is None or target_data == after
        )
        if not post_image and not (recovering and before_image):
            raise ReviewError(f"post-image changed; refusing undo: {change.target}")
        if source != target:
            source_capture = find_source_capture(captures, source)
            if source_capture is not None and \
                    (source_capture.is_symlink() or source_capture.read_bytes() != before):
                raise ReviewError(
                    f"captured source changed; refusing undo: {change.source}",
                )
            target_capture = find_target_capture(captures, target)
            if target_capture is not None and \
                    (target_capture.is_symlink() or target_capture.read_bytes() != after):
                raise ReviewError(
                    f"captured archive changed; refusing undo: {change.target}",
                )
        changes.append(change)
    # Persist recovery intent before the first restoration write. If either
    # restoration or the terminal save fails, this phase remains retryable.
    raw["state"] = "recovery-required"
    _save(path, raw)
    try:
        _restore(vault, tuple(changes), captures)
        raw["state"] = "undone"
        _save(path, raw)
    except (OSError, ValueError) as exc:
        raise ReviewError(f"recovery required: {_journal_ref(vault, path)}") from exc
    return Receipt(transaction_id, "undone", path.relative_to(vault).as_posix())
