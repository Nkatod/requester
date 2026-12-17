"""Repositories of workspace entities (docs/DATA_MODEL.md section 3, ARCHITECTURE.md section 7).

The repositories keep a lightweight index (id, name, file, :class:`FileStamp`) of the files they
saw at ``open``/``reload`` and after their own writes; models are read from disk on ``get``.
The index is a snapshot: when a file differs from it (changed outside of the application),
``get``/``save`` raise :class:`ConflictError` until ``reload()`` is called (or, for ``save``,
``overwrite=True`` is passed).

All methods are synchronous and block on file I/O; callers run them off the UI thread. The
repositories of one workspace share a lock, so they may be used from several threads.
"""

import logging
import os
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ..errors import ConflictError, StorageError
from ..models.collection import Collection
from ..models.serialization import to_json
from ..models.variables import Environment, Globals
from .atomic import (
    FileStamp,
    atomic_write_bytes,
    backup_path,
    copy_durable,
    is_json,
    replace_file,
    stat_stamp,
)
from .documents import load_document
from .migrations import MigrationRegistry
from .naming import candidate_names

__all__ = [
    "CollectionRepo",
    "EntryInfo",
    "EnvironmentRepo",
    "ExternalChanges",
    "GlobalsRepo",
    "LoadProblem",
]

_log = logging.getLogger(__name__)

type ProblemKind = Literal["invalid", "newer_version", "duplicate"]


@dataclass(slots=True, frozen=True)
class EntryInfo:
    """Index entry of one stored collection or environment."""

    id: str
    name: str
    path: Path
    read_only: bool = False


@dataclass(slots=True, frozen=True)
class LoadProblem:
    """A file that could not be used as is (the workspace still opens).

    ``invalid``: unreadable or not valid; ``newer_version``: opened read-only; ``duplicate``:
    another file has the same id and is newer (this one is ignored).
    """

    path: Path
    kind: ProblemKind
    message: str
    details: str = ""


@dataclass(slots=True, frozen=True)
class ExternalChanges:
    """Ids whose files appeared, changed or disappeared between two scans."""

    added: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.added or self.changed or self.removed)


@dataclass(slots=True)
class _Record:
    """Index record of one ``*.json`` file."""

    path: Path
    stamp: FileStamp
    id: str | None = None
    name: str = ""
    read_only: bool = False
    problem: LoadProblem | None = None
    version: int | None = None  # schema version found on disk, only while ``migrated``
    migrated: bool = False  # loaded from an older format; the file has not been rewritten yet


def _check_unchanged(path: Path, expected: FileStamp | None) -> None:
    """Raise ConflictError unless ``path`` still has the ``expected`` stamp (None = missing)."""
    actual = stat_stamp(path)
    if actual == expected:
        return
    if actual is None:
        raise ConflictError(
            f"{path.name} was deleted outside of Requester",
            path=path,
            user_message="The file was deleted outside of Requester.",
        )
    raise ConflictError(
        f"{path.name} was changed outside of Requester",
        path=path,
        user_message="The file was changed outside of Requester. Reload it first.",
    )


class _EntityRepo[T: (Collection, Environment)]:
    """Shared implementation of :class:`CollectionRepo` and :class:`EnvironmentRepo`."""

    def __init__(
        self,
        directory: Path,
        *,
        kind: str,
        model_type: type[T],
        registry: MigrationRegistry,
        lock: threading.RLock,
        ensure_writable: Callable[[], None],
        get_order: Callable[[], list[str]],
        set_order: Callable[[list[str]], None],
    ) -> None:
        self._dir = directory
        self._kind = kind
        self._model_type: type[T] = model_type
        self._registry = registry
        self._lock = lock
        self._ensure_writable = ensure_writable
        self._get_order = get_order
        self._set_order = set_order
        self._records: dict[Path, _Record] = {}
        self._by_id: dict[str, _Record] = {}

    # ------------------------------------------------------------------ queries

    @property
    def directory(self) -> Path:
        """Folder with the files of this repository."""
        return self._dir

    def entries(self) -> list[EntryInfo]:
        """All usable entries in the user's order (unlisted ones last, by name)."""
        with self._lock:
            by_id = self._by_id
            order = [i for i in dict.fromkeys(self._get_order()) if i in by_id]
            listed = set(order)
            rest = sorted(
                (rec for entity_id, rec in by_id.items() if entity_id not in listed),
                key=lambda rec: (rec.name.casefold(), rec.id or ""),
            )
            records = [by_id[i] for i in order] + rest
            return [self._info(rec) for rec in records]

    def info(self, entity_id: str) -> EntryInfo:
        """Index entry of ``entity_id``."""
        with self._lock:
            return self._info(self._record(entity_id))

    def __contains__(self, entity_id: object) -> bool:
        with self._lock:
            return entity_id in self._by_id

    def __len__(self) -> int:
        with self._lock:
            return len(self._by_id)

    @property
    def problems(self) -> list[LoadProblem]:
        """Files that were skipped or opened read-only, sorted by path."""
        with self._lock:
            found = [rec.problem for rec in self._records.values() if rec.problem is not None]
            return sorted(found, key=lambda problem: str(problem.path))

    def get(self, entity_id: str) -> T:
        """Read an entity from disk (a new object every time; edit it, then ``save`` it).

        Raises:
            StorageError: unknown id or the file cannot be read.
            ConflictError: the file differs from the snapshot; call ``reload()``.
        """
        with self._lock:
            rec = self._record(entity_id)
            _check_unchanged(rec.path, rec.stamp)
            loaded = load_document(rec.path, self._kind, self._model_type, self._registry)
            return loaded.model

    # ------------------------------------------------------------------ changes

    def create(self, model: T) -> EntryInfo:
        """Store a new entity in a new file and append it to the order."""
        with self._lock:
            self._ensure_writable()
            if model.id in self._by_id:
                raise StorageError(
                    f"{self._kind} {model.id} already exists",
                    user_message="An item with this id already exists.",
                )
            path = self._free_path(model, current=None)
            self._write(path, model, backup=False)
            rec = self._register(path, model)
            self._set_order([*self._get_order(), model.id])
            return self._info(rec)

    def save(self, model: T, *, overwrite: bool = False) -> EntryInfo:
        """Write an existing entity; the file is renamed when the name changed.

        The previous content is kept in ``<file>.bak``. With ``overwrite=True`` changes made
        outside of the application are overwritten instead of raising ``ConflictError``.
        """
        with self._lock:
            self._ensure_writable()
            rec = self._record(model.id)
            self._ensure_entry_writable(rec)
            if not overwrite:
                _check_unchanged(rec.path, rec.stamp)
            old_path = rec.path
            path = self._free_path(model, current=old_path)
            if rec.migrated:
                # First rewrite of an old-format file: keep the original for good (the rolling
                # .bak is replaced by the next save).
                copy_durable(old_path, path.with_name(f"{path.name}.v{rec.version}.bak"))
            self._write(path, model, backup=True)
            if path != old_path:
                self._retire(old_path, successor=path)
                del self._records[old_path]
            return self._info(self._register(path, model))

    def rename(self, entity_id: str, new_name: str, *, overwrite: bool = False) -> EntryInfo:
        """Change the name of an entity (and the file name with it)."""
        with self._lock:
            model = self.get(entity_id)
            model.name = new_name
            return self.save(model, overwrite=overwrite)

    def delete(self, entity_id: str) -> None:
        """Delete the entity: every file with this id (also duplicates) is moved aside.

        Until the trash exists (T-087) the last content stays recoverable as
        ``<file>.deleted.bak`` next to it; the rolling ``<file>.bak`` is left in place.
        """
        with self._lock:
            self._ensure_writable()
            rec = self._record(entity_id)
            self._ensure_entry_writable(rec)
            doomed = [r for r in self._records.values() if r.id == entity_id]
            for victim in doomed:
                try:
                    replace_file(
                        victim.path, victim.path.with_name(victim.path.name + ".deleted.bak")
                    )
                except OSError as exc:
                    raise StorageError(
                        f"Cannot delete {victim.path.name}",
                        path=victim.path,
                        user_message="Cannot delete the file.",
                    ) from exc
                del self._records[victim.path]
            self._reindex()
            self._set_order([i for i in self._get_order() if i != entity_id])

    def reorder(self, ids: list[str]) -> None:
        """Set the user's order; unknown ids are ignored, omitted ones keep their place last."""
        with self._lock:
            self._ensure_writable()
            wanted: list[str] = [i for i in dict.fromkeys(ids) if i in self._by_id]
            placed = set(wanted)
            rest: list[str] = [info.id for info in self.entries() if info.id not in placed]
            self._set_order([*wanted, *rest])

    # ------------------------------------------------------------------ external changes

    def has_external_changes(self) -> bool:
        """Cheap check (stats only): do the files differ from the snapshot?"""
        with self._lock:
            scan = self._scan()
            known = {path: rec.stamp for path, rec in self._records.items()}
            return scan != known

    def check_conflict(self, entity_id: str) -> None:
        """Raise ``ConflictError`` when the file of ``entity_id`` changed or disappeared."""
        with self._lock:
            rec = self._record(entity_id)
            _check_unchanged(rec.path, rec.stamp)

    def reload(self) -> ExternalChanges:
        """Rescan the folder and make the snapshot match the disk; report what changed."""
        with self._lock:
            before = {i: (rec.path, rec.stamp) for i, rec in self._by_id.items()}
            scan = self._scan()
            records: dict[Path, _Record] = {}
            for path, stamp in scan.items():
                known = self._records.get(path)
                if known is not None and known.stamp == stamp:
                    records[path] = known
                else:
                    records[path] = self._load_record(path, stamp)
            self._records = records
            self._reindex()
            after = {i: (rec.path, rec.stamp) for i, rec in self._by_id.items()}
            return ExternalChanges(
                added=tuple(i for i in after if i not in before),
                changed=tuple(i for i in after if i in before and after[i] != before[i]),
                removed=tuple(i for i in before if i not in after),
            )

    # ------------------------------------------------------------------ internals

    def _info(self, rec: _Record) -> EntryInfo:
        return EntryInfo(rec.id or "", rec.name, rec.path, rec.read_only)

    def _record(self, entity_id: str) -> _Record:
        try:
            return self._by_id[entity_id]
        except KeyError:
            raise StorageError(
                f"Unknown {self._kind} {entity_id}", user_message="The item no longer exists."
            ) from None

    def _ensure_entry_writable(self, rec: _Record) -> None:
        if rec.read_only:
            raise StorageError(
                f"{rec.path.name} is read-only (newer format)",
                path=rec.path,
                user_message="The file was created by a newer version of Requester "
                "and cannot be changed.",
            )

    def _scan(self) -> dict[Path, FileStamp]:
        found: dict[Path, FileStamp] = {}
        try:
            with os.scandir(self._dir) as entries:
                for entry in entries:
                    if entry.name.startswith(".") or not entry.name.endswith(".json"):
                        continue
                    try:
                        if not entry.is_file():
                            continue
                        st = entry.stat()
                    except OSError:
                        continue  # vanished while scanning
                    found[self._dir / entry.name] = FileStamp(st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise StorageError(
                f"Cannot list {self._dir.name}",
                path=self._dir,
                user_message="Cannot read the workspace folder.",
            ) from exc
        return found

    def _load_record(self, path: Path, stamp: FileStamp) -> _Record:
        try:
            loaded = load_document(path, self._kind, self._model_type, self._registry)
        except StorageError as exc:
            _log.warning("Skipping %s: %s", path.name, exc.message)
            problem = LoadProblem(path, "invalid", exc.user_message, exc.details)
            return _Record(path, stamp, problem=problem)
        rec = _Record(path, stamp, loaded.model.id, loaded.model.name, loaded.read_only)
        if loaded.migrated:
            rec.migrated, rec.version = True, loaded.version
        if loaded.read_only:
            rec.problem = LoadProblem(
                path,
                "newer_version",
                "The file was created by a newer version of Requester and is read-only.",
            )
        return rec

    def _reindex(self) -> None:
        groups: dict[str, list[_Record]] = defaultdict(list)
        for rec in self._records.values():
            if rec.problem is not None and rec.problem.kind == "duplicate":
                rec.problem = None
            if rec.id is not None:
                groups[rec.id].append(rec)
        by_id: dict[str, _Record] = {}
        for entity_id, recs in groups.items():
            recs.sort(key=lambda r: (r.stamp.mtime_ns, r.path.name), reverse=True)
            by_id[entity_id] = recs[0]
            for loser in recs[1:]:
                loser.problem = LoadProblem(
                    loser.path,
                    "duplicate",
                    "Another file has the same id and is newer; this file is ignored.",
                )
        self._by_id = by_id

    def _free_path(self, model: T, *, current: Path | None) -> Path:
        """File for ``model``: keep ``current`` if it is one of its canonical names."""
        names = list(candidate_names(model.name, model.id))
        if current is not None and current.name in names:
            return current
        for name in names:
            path = self._dir / name
            if path not in self._records and not path.exists():
                return path
        stem, counter = names[-1].removesuffix(".json"), 2
        while True:
            path = self._dir / f"{stem}-{counter}.json"
            if path not in self._records and not path.exists():
                return path
            counter += 1

    def _write(self, path: Path, model: T, *, backup: bool) -> None:
        atomic_write_bytes(path, to_json(model).encode("utf-8"), backup=backup)

    def _register(self, path: Path, model: T) -> _Record:
        stamp = stat_stamp(path)
        if stamp is None:
            raise StorageError(f"{path.name} vanished after writing", path=path)
        rec = _Record(path, stamp, model.id, model.name)
        self._records[path] = rec
        self._reindex()
        return self._by_id[model.id]

    def _retire(self, old: Path, *, successor: Path) -> None:
        """After a rename: the old file becomes the successor's ``.bak``.

        A damaged old file (not valid JSON) becomes ``.corrupt`` instead and the old ``.bak``
        is carried over, so the last good version survives the rename.
        """
        try:
            if is_json(old.read_bytes()):
                replace_file(old, backup_path(successor))
                backup_path(old).unlink(missing_ok=True)
            else:
                replace_file(old, successor.with_name(successor.name + ".corrupt"))
                if backup_path(old).exists():
                    replace_file(backup_path(old), backup_path(successor))
        except OSError:
            # The data is saved under the new name; a leftover old file is resolved on the
            # next reload as a duplicate id (the newer file wins).
            _log.warning("Could not remove the old file %s after a rename", old.name)


class CollectionRepo(_EntityRepo[Collection]):
    """Collections: ``collections/<slug>--<short id>.json``."""


class EnvironmentRepo(_EntityRepo[Environment]):
    """Environments: ``environments/<slug>--<short id>.json``."""


class GlobalsRepo:
    """The single ``globals.json`` file."""

    def __init__(
        self,
        path: Path,
        *,
        registry: MigrationRegistry,
        lock: threading.RLock,
        ensure_writable: Callable[[], None],
    ) -> None:
        self._path = path
        self._registry = registry
        self._lock = lock
        self._ensure_writable = ensure_writable
        self._stamp: FileStamp | None = None
        self._read_only = False
        self._problem: LoadProblem | None = None

    @property
    def path(self) -> Path:
        """The ``globals.json`` file."""
        return self._path

    @property
    def read_only(self) -> bool:
        """The file is from a newer application version."""
        with self._lock:
            return self._read_only

    @property
    def problem(self) -> LoadProblem | None:
        """Why the file is unusable or read-only, if so."""
        with self._lock:
            return self._problem

    def get(self) -> Globals:
        """Read the globals (empty ``Globals`` when the file does not exist yet).

        Raises:
            StorageError: the file cannot be read or is invalid.
            ConflictError: the file differs from the snapshot; call ``reload()``.
        """
        with self._lock:
            _check_unchanged(self._path, self._stamp)
            if self._stamp is None:
                return Globals()
            return load_document(self._path, "globals", Globals, self._registry).model

    def save(self, model: Globals, *, overwrite: bool = False) -> None:
        """Write the globals; the previous content goes to ``globals.json.bak``."""
        with self._lock:
            self._ensure_writable()
            if self._read_only:
                raise StorageError(
                    f"{self._path.name} is read-only (newer format)",
                    path=self._path,
                    user_message="The file was created by a newer version of Requester "
                    "and cannot be changed.",
                )
            if not overwrite:
                _check_unchanged(self._path, self._stamp)
                if self._problem is not None and self._problem.kind == "invalid":
                    raise StorageError(
                        f"{self._path.name} is unusable; refusing to overwrite it",
                        path=self._path,
                        user_message="The globals file is damaged. Fix it or overwrite it "
                        "explicitly.",
                    )
            atomic_write_bytes(self._path, to_json(model).encode("utf-8"))
            self._stamp = stat_stamp(self._path)
            self._read_only = False
            self._problem = None

    def has_external_changes(self) -> bool:
        """Cheap check: does the file differ from the snapshot?"""
        with self._lock:
            return stat_stamp(self._path) != self._stamp

    def reload(self) -> bool:
        """Re-read the file state; return ``True`` if it changed since the snapshot."""
        with self._lock:
            stamp = stat_stamp(self._path)
            changed = stamp != self._stamp
            self._stamp = stamp
            self._read_only = False
            self._problem = None
            if stamp is not None:
                try:
                    loaded = load_document(self._path, "globals", Globals, self._registry)
                except StorageError as exc:
                    _log.warning("Globals file is unusable: %s", exc.message)
                    self._problem = LoadProblem(
                        self._path, "invalid", exc.user_message, exc.details
                    )
                else:
                    self._read_only = loaded.read_only
                    if loaded.read_only:
                        self._problem = LoadProblem(
                            self._path,
                            "newer_version",
                            "The file was created by a newer version of Requester "
                            "and is read-only.",
                        )
            return changed
