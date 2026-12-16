"""The workspace: a folder with collections, environments and globals (DATA_MODEL.md section 3)."""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import StorageError, ValidationError
from ..models.base import new_id
from ..models.collection import Collection
from ..models.serialization import to_json
from ..models.variables import Environment, Globals
from .atomic import FileStamp, atomic_write_bytes, stat_stamp
from .documents import load_document
from .meta import WORKSPACE_FILE, WorkspaceInfo, utc_now_iso
from .migrations import MIGRATIONS, MigrationRegistry
from .repos import (
    CollectionRepo,
    EnvironmentRepo,
    ExternalChanges,
    GlobalsRepo,
    LoadProblem,
)

__all__ = ["LOCAL_DIR", "Workspace", "WorkspaceChanges"]

_log = logging.getLogger(__name__)

LOCAL_DIR = ".local"
_COLLECTIONS_DIR = "collections"
_ENVIRONMENTS_DIR = "environments"
_GLOBALS_FILE = "globals.json"


@dataclass(slots=True, frozen=True)
class WorkspaceChanges:
    """What :meth:`Workspace.reload` found different on disk."""

    collections: ExternalChanges = field(default_factory=ExternalChanges)
    environments: ExternalChanges = field(default_factory=ExternalChanges)
    globals_changed: bool = False
    info_changed: bool = False

    def __bool__(self) -> bool:
        return bool(
            self.collections or self.environments or self.globals_changed or self.info_changed
        )


class Workspace:
    """An open workspace folder.

    Use :meth:`open` or :meth:`create`. The repositories are the entry points for data::

        ws = Workspace.open(path)
        for entry in ws.collections.entries():
            collection = ws.collections.get(entry.id)

    All methods are synchronous (blocking file I/O) and thread-safe; call them from the
    executor thread, not from the UI thread. There is no global state: every workspace has its
    own lock and repositories.
    """

    def __init__(
        self,
        root: Path,
        info: WorkspaceInfo,
        *,
        stamp: FileStamp | None,
        read_only: bool,
        registry: MigrationRegistry,
    ) -> None:
        self._root = root
        self._info = info
        self._info_stamp = stamp
        self._read_only = read_only
        self._registry = registry
        self._lock = threading.RLock()
        self.collections = CollectionRepo(
            root / _COLLECTIONS_DIR,
            kind="collection",
            model_type=Collection,
            registry=registry,
            lock=self._lock,
            ensure_writable=self._writable,
            get_order=lambda: list(self._info.collections_order),
            set_order=self._set_collections_order,
        )
        self.environments = EnvironmentRepo(
            root / _ENVIRONMENTS_DIR,
            kind="environment",
            model_type=Environment,
            registry=registry,
            lock=self._lock,
            ensure_writable=self._writable,
            get_order=lambda: list(self._info.environments_order),
            set_order=self._set_environments_order,
        )
        self.globals = GlobalsRepo(
            root / _GLOBALS_FILE,
            registry=registry,
            lock=self._lock,
            ensure_writable=self._writable,
        )

    # ------------------------------------------------------------------ open / create

    @classmethod
    def open(cls, path: str | Path, *, migrations: MigrationRegistry | None = None) -> Workspace:
        """Open an existing workspace folder.

        Broken or unreadable collection/environment files do not prevent opening; they are
        listed in :attr:`problems`.

        Raises:
            StorageError: the folder is not a workspace or its metadata file is unusable.
        """
        root = Path(path).absolute()
        registry = migrations or MIGRATIONS
        meta = root / WORKSPACE_FILE
        stamp = stat_stamp(meta)
        if stamp is None:
            raise StorageError(
                f"{root.name} has no {WORKSPACE_FILE}",
                path=root,
                user_message="This folder is not a Requester workspace.",
            )
        loaded = load_document(meta, "workspace", WorkspaceInfo, registry)
        workspace = cls(
            root, loaded.model, stamp=stamp, read_only=loaded.read_only, registry=registry
        )
        workspace.collections.reload()
        workspace.environments.reload()
        workspace.globals.reload()
        return workspace

    @classmethod
    def create(
        cls, path: str | Path, name: str, *, migrations: MigrationRegistry | None = None
    ) -> Workspace:
        """Create a new workspace in ``path`` (the folder is created when missing).

        Raises:
            ValidationError: ``name`` is empty.
            StorageError: the folder already contains a workspace or cannot be written.
        """
        if not name.strip():
            raise ValidationError(
                "Workspace name is empty", user_message="The workspace name cannot be empty."
            )
        root = Path(path).absolute()
        if (root / WORKSPACE_FILE).exists():
            raise StorageError(
                f"{root.name} already contains a workspace",
                path=root,
                user_message="This folder already contains a workspace.",
            )
        info = WorkspaceInfo(id=new_id(), name=name.strip(), created_at=utc_now_iso())
        for folder in (_COLLECTIONS_DIR, _ENVIRONMENTS_DIR):
            _make_dir(root / folder)
        # Never touch what is already there (a workspace whose metadata file got lost keeps
        # its collections, environments and globals).
        globals_file = root / _GLOBALS_FILE
        if not globals_file.exists():
            atomic_write_bytes(globals_file, to_json(Globals()).encode("utf-8"), backup=False)
        atomic_write_bytes(root / WORKSPACE_FILE, to_json(info).encode("utf-8"), backup=False)
        workspace = cls.open(root, migrations=migrations)
        workspace.ensure_local_dir()
        return workspace

    # ------------------------------------------------------------------ properties

    @property
    def root(self) -> Path:
        """The workspace folder."""
        return self._root

    @property
    def info(self) -> WorkspaceInfo:
        """A copy of the workspace metadata (id, name, orders)."""
        with self._lock:
            return self._info.model_copy(deep=True)

    @property
    def read_only(self) -> bool:
        """The metadata file is from a newer version: nothing can be written."""
        return self._read_only

    @property
    def migrations(self) -> MigrationRegistry:
        """The migration registry this workspace uses (shared with ``.local`` stores)."""
        return self._registry

    @property
    def local_dir(self) -> Path:
        """Path of ``.local/`` (may not exist yet; see :meth:`ensure_local_dir`)."""
        return self._root / LOCAL_DIR

    @property
    def problems(self) -> list[LoadProblem]:
        """Files of collections, environments and globals that were skipped or read-only."""
        found = [*self.collections.problems, *self.environments.problems]
        if (problem := self.globals.problem) is not None:
            found.append(problem)
        return found

    # ------------------------------------------------------------------ operations

    def ensure_local_dir(self) -> Path:
        """Create ``.local/`` with its own ``.gitignore`` (``*``) when missing; return it."""
        with self._lock:
            directory = self.local_dir
            _make_dir(directory)
            gitignore = directory / ".gitignore"
            if not gitignore.exists():
                atomic_write_bytes(gitignore, b"*\n", backup=False)
            return directory

    def rename(self, name: str) -> None:
        """Change the workspace name."""
        if not name.strip():
            raise ValidationError(
                "Workspace name is empty", user_message="The workspace name cannot be empty."
            )

        def mutate(info: WorkspaceInfo) -> None:
            info.name = name.strip()

        self._update_info(mutate)

    def reload(self) -> WorkspaceChanges:
        """Re-read everything from disk and report what differed from the previous snapshot.

        Raises:
            StorageError: the metadata file disappeared or became unusable.
        """
        with self._lock:
            info_changed = self._refresh_info()
            return WorkspaceChanges(
                collections=self.collections.reload(),
                environments=self.environments.reload(),
                globals_changed=self.globals.reload(),
                info_changed=info_changed,
            )

    def has_external_changes(self) -> bool:
        """Cheap check (stats only): did anything in the workspace change outside the app?"""
        with self._lock:
            return (
                stat_stamp(self._root / WORKSPACE_FILE) != self._info_stamp
                or self.collections.has_external_changes()
                or self.environments.has_external_changes()
                or self.globals.has_external_changes()
            )

    # ------------------------------------------------------------------ internals

    def _writable(self) -> None:
        if self._read_only:
            raise StorageError(
                "The workspace is read-only (newer format)",
                path=self._root,
                user_message="The workspace was created by a newer version of Requester "
                "and cannot be changed.",
            )

    def _set_collections_order(self, ids: list[str]) -> None:
        def mutate(info: WorkspaceInfo) -> None:
            info.collections_order = ids

        self._update_info(mutate)

    def _set_environments_order(self, ids: list[str]) -> None:
        def mutate(info: WorkspaceInfo) -> None:
            info.environments_order = ids

        self._update_info(mutate)

    def _refresh_info(self) -> bool:
        """Re-read the metadata file if it changed; return whether it did."""
        meta = self._root / WORKSPACE_FILE
        stamp = stat_stamp(meta)
        if stamp is None:
            raise StorageError(
                f"{WORKSPACE_FILE} is missing",
                path=meta,
                user_message="The workspace file was deleted outside of Requester.",
            )
        if stamp == self._info_stamp:
            return False
        loaded = load_document(meta, "workspace", WorkspaceInfo, self._registry)
        self._info = loaded.model
        self._read_only = loaded.read_only
        self._info_stamp = stamp
        return True

    def _update_info(self, mutate: Callable[[WorkspaceInfo], None]) -> None:
        """Apply ``mutate`` to the metadata and write it (merging an external edit first).

        The metadata only holds the name and the order lists, so an external change is picked
        up silently instead of raising ``ConflictError``.
        """
        with self._lock:
            self._writable()
            self._refresh_info()
            self._writable()
            updated = self._info.model_copy(deep=True)
            mutate(updated)
            if updated == self._info:
                return
            meta = self._root / WORKSPACE_FILE
            atomic_write_bytes(meta, to_json(updated).encode("utf-8"))
            self._info = updated
            self._info_stamp = stat_stamp(meta)


def _make_dir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageError(
            f"Cannot create {path.name}", path=path, user_message="Cannot create the folder."
        ) from exc
