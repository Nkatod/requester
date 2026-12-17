"""``LocalStateRepo``: ``.local/state.json`` with current values and UI state.

See docs/DATA_MODEL.md sections 3 and 4.1. The repository keeps everything in memory and writes
the file atomically (same rules as the other repositories: ``.bak`` of the previous version,
a damaged file is quarantined as ``.corrupt`` instead of making the application fail).

Current values are grouped by *scope* (globals, one collection, one environment). Secret values
are not written to the file: with a :class:`SecretStore` attached they go to it (the file only
lists their names); without one they stay in memory for the session.
"""

import json
import logging
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ..errors import StorageError, ValidationError
from ..models.serialization import to_json
from ..models.variables import Variable
from ..variables.context import VarScope
from .atomic import atomic_write_bytes, backup_path, copy_durable, read_bytes, stat_stamp
from .documents import LoadedDocument, load_document
from .local_state_model import LOCAL_STATE_FILE, LOCAL_STATE_KIND, LocalState
from .local_state_secrets import SecretStore
from .migrations import parse_schema
from .repos import LoadProblem
from .workspace import Workspace

__all__ = ["LocalStateRepo", "PersistResult"]

_log = logging.getLogger(__name__)

_PERSISTABLE = (VarScope.GLOBAL, VarScope.COLLECTION, VarScope.ENVIRONMENT)
_GLOBALS_KEY = "globals"


@dataclass(slots=True, frozen=True)
class PersistResult:
    """Outcome of :meth:`LocalStateRepo.persist`.

    ``updated`` are the variables whose initial value was set (or that were created);
    ``skipped_secrets`` are secret variables: their values never go into workspace files.
    """

    updated: tuple[str, ...] = ()
    skipped_secrets: tuple[str, ...] = ()


class LocalStateRepo:
    """Local (not shared) state of a workspace: current values, active environment, tree state.

    Create one per open :class:`Workspace`::

        state = LocalStateRepo(ws, secret_store=keyring_store)  # secret_store is optional
        state.set_current(VarScope.ENVIRONMENT, env.id, "token", "abc", secret=True)

    Every change is written immediately (``autosave=True``); use :meth:`batch` to write once
    after several changes. Methods are synchronous and thread-safe; call them from the executor
    thread, not from the UI thread. Values of secrets never appear in ``repr``, logs or errors.
    """

    def __init__(
        self,
        workspace: Workspace,
        *,
        secret_store: SecretStore | None = None,
        autosave: bool = True,
    ) -> None:
        self._ws = workspace
        self._path = workspace.local_dir / LOCAL_STATE_FILE
        self._store = secret_store
        self._autosave = autosave
        self._lock = threading.RLock()
        self._batch_depth = 0
        self._dirty = False
        self._problem: LoadProblem | None = None
        self._read_only = False
        self._quarantine = False  # the damaged file is still in place: move it away first
        self._migrated_from: int | None = None
        self._plain: dict[str, dict[str, str]] = {}
        self._secret_names: dict[str, set[str]] = {}  # every secret name, stored or not
        self._secret_values: dict[str, dict[str, str]] = {}  # secrets known in memory
        self._pending: set[tuple[str, str]] = set()  # secrets that are only in memory
        self._active_environment: str | None = None
        self._expanded: list[str] = []
        self._allowlist: list[str] = []
        workspace.migrations.declare(LOCAL_STATE_KIND, 1)
        self._load()

    def __repr__(self) -> str:
        return f"LocalStateRepo(path={self._path.name!r})"  # no values: they may be secret

    # ------------------------------------------------------------------ properties

    @property
    def path(self) -> Path:
        """The ``state.json`` file (may not exist yet)."""
        return self._path

    @property
    def problem(self) -> LoadProblem | None:
        """Why the file could not be used as is (damaged, newer version), if so."""
        with self._lock:
            return self._problem

    @property
    def read_only(self) -> bool:
        """The file is from a newer application version: changes stay in memory only."""
        with self._lock:
            return self._read_only

    @property
    def secret_store(self) -> SecretStore | None:
        """The attached secret store, if any."""
        with self._lock:
            return self._store

    def attach_secret_store(self, store: SecretStore | None) -> None:
        """Attach (or detach, with ``None``) the secret store.

        Secret values that so far lived only in memory are moved into the new store.
        """
        with self._lock:
            self._store = store
            if store is None:
                return
            moved = False
            for key, name in sorted(self._pending):
                value = self._secret_values.get(key, {}).get(name)
                if value is not None and self._store_set(key, name, value):
                    self._pending.discard((key, name))
                    moved = True
            if moved:
                self._changed()

    # ------------------------------------------------------------------ current values

    def get_current(self, scope: VarScope, owner_id: str | None, name: str) -> str | None:
        """The current value of ``name`` or ``None`` when none is set."""
        key = _scope_key(scope, owner_id)
        with self._lock:
            plain = self._plain.get(key, {})
            if name in plain:
                return plain[name]
            if name in self._secret_names.get(key, ()):
                return self._secret_value(key, name)
            return None

    def current_values(self, scope: VarScope, owner_id: str | None) -> dict[str, str]:
        """All current values of one scope (a copy; secrets are included when readable)."""
        key = _scope_key(scope, owner_id)
        with self._lock:
            values = dict(self._plain.get(key, {}))
            for name in self._secret_names.get(key, ()):
                value = self._secret_value(key, name)
                if value is not None:
                    values[name] = value
            return values

    def is_secret(self, scope: VarScope, owner_id: str | None, name: str) -> bool:
        """Is the current value of ``name`` kept as a secret?"""
        key = _scope_key(scope, owner_id)
        with self._lock:
            return name in self._secret_names.get(key, ())

    def set_current(
        self,
        scope: VarScope,
        owner_id: str | None,
        name: str,
        value: str,
        *,
        secret: bool = False,
    ) -> None:
        """Set the current value of ``name`` (the initial value is not touched).

        A ``secret`` value goes to the :class:`SecretStore`; the file only records the name.
        Without a store (or if it fails) the value stays in memory and is lost on restart.

        Raises:
            ValidationError: the scope has no stored current values, or an owner is missing.
            StorageError: the change was kept in memory but could not be written to disk.
        """
        key = _scope_key(scope, owner_id)
        with self._lock:
            if secret:
                self._drop_plain(key, name)
                self._secret_names.setdefault(key, set()).add(name)
                self._secret_values.setdefault(key, {})[name] = value
                if self._store is not None and self._store_set(key, name, value):
                    self._pending.discard((key, name))
                else:
                    self._pending.add((key, name))
            else:
                self._drop_secret(key, name)
                self._plain.setdefault(key, {})[name] = value
            self._changed()

    def unset_current(self, scope: VarScope, owner_id: str | None, name: str) -> bool:
        """Remove the current value of ``name`` (the initial value applies again)."""
        key = _scope_key(scope, owner_id)
        with self._lock:
            removed = self._drop_plain(key, name) or self._drop_secret(key, name)
            if removed:
                self._changed()
            return removed

    def reset(
        self, scope: VarScope, owner_id: str | None, names: Iterable[str] | None = None
    ) -> int:
        """Reset to initial values: drop the current values (all of the scope or ``names``).

        Returns how many current values were removed.
        """
        key = _scope_key(scope, owner_id)
        with self._lock:
            known = set(self._plain.get(key, ())) | self._secret_names.get(key, set())
            targets = known if names is None else known & set(names)
            for name in targets:
                self._drop_plain(key, name)
                self._drop_secret(key, name)
            if targets:
                self._changed()
            return len(targets)

    def persist(
        self, scope: VarScope, owner_id: str | None, names: Iterable[str] | None = None
    ) -> PersistResult:
        """Make current values the initial ones (all of the scope or ``names``) and save them.

        Variables that do not exist yet are created. Secret variables are skipped: their
        values must not end up in the shareable workspace files. Current values stay as they
        are (they now equal the initial ones).

        Raises:
            StorageError: unknown environment/collection, or the file cannot be written.
            ConflictError: the file of the environment/collection was changed outside.
        """
        key = _scope_key(scope, owner_id)
        with self._lock:
            wanted = None if names is None else set(names)
            plain = {
                name: value
                for name, value in self._plain.get(key, {}).items()
                if wanted is None or name in wanted
            }
            secret_names = {
                name for name in self._secret_names.get(key, ()) if wanted is None or name in wanted
            }
            if not plain:
                return PersistResult(skipped_secrets=tuple(sorted(secret_names)))
            variables, save = self._open_variables(scope, owner_id)
            updated, skipped = _apply_initial(variables, plain)
            if updated:
                save()
            return PersistResult(
                updated=tuple(updated), skipped_secrets=tuple(sorted(secret_names | set(skipped)))
            )

    # ------------------------------------------------------------------ UI state

    @property
    def active_environment_id(self) -> str | None:
        """Id of the selected environment, ``None`` for "No environment"."""
        with self._lock:
            return self._active_environment

    def set_active_environment(self, environment_id: str | None) -> None:
        """Remember the selected environment."""
        with self._lock:
            if environment_id != self._active_environment:
                self._active_environment = environment_id
                self._changed()

    @property
    def expanded_nodes(self) -> list[str]:
        """Ids of the expanded collection/folder nodes of the sidebar tree."""
        with self._lock:
            return list(self._expanded)

    def set_expanded_nodes(self, node_ids: Iterable[str]) -> None:
        """Replace the list of expanded tree nodes (duplicates are dropped, order is kept)."""
        cleaned = list(dict.fromkeys(node_ids))
        with self._lock:
            if cleaned != self._expanded:
                self._expanded = cleaned
                self._changed()

    def set_node_expanded(self, node_id: str, expanded: bool) -> None:
        """Mark one tree node as expanded or collapsed."""
        with self._lock:
            if expanded and node_id not in self._expanded:
                self._expanded.append(node_id)
            elif not expanded and node_id in self._expanded:
                self._expanded.remove(node_id)
            else:
                return
            self._changed()

    @property
    def cookie_allowlist(self) -> list[str]:
        """Domains scripts may access cookies of (see ``CookieAllowlist``)."""
        with self._lock:
            return list(self._allowlist)

    def set_cookie_allowlist(self, domains: Iterable[str]) -> None:
        """Replace the stored domains (normalise them with ``CookieAllowlist`` first)."""
        cleaned = list(dict.fromkeys(domains))
        with self._lock:
            if cleaned != self._allowlist:
                self._allowlist = cleaned
                self._changed()

    # ------------------------------------------------------------------ writing

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Defer writing: all changes made inside are written once on exit."""
        with self._lock:
            self._batch_depth += 1
        try:
            yield
        finally:
            with self._lock:
                self._batch_depth -= 1
                if self._batch_depth == 0 and self._autosave:
                    self.flush()

    def flush(self) -> None:
        """Write pending changes to ``state.json`` (no-op when nothing changed).

        Raises:
            StorageError: the file cannot be written; the changes stay pending in memory.
        """
        with self._lock:
            if not self._dirty:
                return
            if self._read_only:
                _log.debug("state.json is from a newer version: changes are kept in memory")
                self._dirty = False
                return
            self._ws.ensure_local_dir()
            self._prepare_write()
            data = to_json(self._snapshot()).encode("utf-8")
            atomic_write_bytes(self._path, data)
            self._dirty = False

    # ------------------------------------------------------------------ internals

    def _changed(self) -> None:
        self._dirty = True
        if self._autosave and self._batch_depth == 0:
            self.flush()

    def _snapshot(self) -> LocalState:
        stored = {
            key: sorted(name for name in names if (key, name) not in self._pending)
            for key, names in self._secret_names.items()
        }
        return LocalState(
            active_environment_id=self._active_environment,
            current_values={key: dict(values) for key, values in self._plain.items() if values},
            secret_current={key: names for key, names in stored.items() if names},
            tree_expanded=list(self._expanded),
            cookie_allowlist=list(self._allowlist),
        )

    def _prepare_write(self) -> None:
        """Before the first write: keep a migrated original / move a damaged file aside."""
        if self._migrated_from is not None:
            copy_durable(
                self._path, self._path.with_name(f"{LOCAL_STATE_FILE}.v{self._migrated_from}.bak")
            )
            self._migrated_from = None
        if self._quarantine:
            # The damaged file must neither replace the last good .bak nor be lost.
            copy_durable(self._path, self._path.with_name(f"{LOCAL_STATE_FILE}.corrupt"))
            try:
                self._path.unlink(missing_ok=True)
            except OSError:
                _log.warning("Could not remove the damaged %s", LOCAL_STATE_FILE)
            self._quarantine = False

    def _open_variables(
        self, scope: VarScope, owner_id: str | None
    ) -> tuple[list[Variable], Callable[[], object]]:
        """Read the owner of ``scope`` from its repository: (its variables, a ``save`` call)."""
        ws = self._ws
        if scope is VarScope.GLOBAL:
            globals_ = ws.globals.get()
            return globals_.variables, lambda: ws.globals.save(globals_)
        assert owner_id is not None  # checked by _scope_key
        if scope is VarScope.ENVIRONMENT:
            environment = ws.environments.get(owner_id)
            return environment.variables, lambda: ws.environments.save(environment)
        collection = ws.collections.get(owner_id)
        return collection.variables, lambda: ws.collections.save(collection)

    def _secret_value(self, key: str, name: str) -> str | None:
        known = self._secret_values.get(key, {})
        if name in known:
            return known[name]
        if self._store is None:
            return None
        try:
            value = self._store.get(_store_key(self._ws.info.id, key, name))
        except Exception as exc:
            _log.warning("Secret store failed to read a value: %s", type(exc).__name__)
            return None
        if value is not None:
            known = self._secret_values.setdefault(key, {})
            known[name] = value
        return value

    def _store_set(self, key: str, name: str, value: str) -> bool:
        assert self._store is not None
        try:
            self._store.set(_store_key(self._ws.info.id, key, name), value)
        except Exception as exc:
            _log.warning(
                "Secret store failed to save a value: %s; it stays in memory only",
                type(exc).__name__,
            )
            return False
        return True

    def _drop_plain(self, key: str, name: str) -> bool:
        values = self._plain.get(key)
        if values is None or name not in values:
            return False
        del values[name]
        if not values:
            del self._plain[key]
        return True

    def _drop_secret(self, key: str, name: str) -> bool:
        names = self._secret_names.get(key)
        if names is None or name not in names:
            return False
        names.discard(name)
        if not names:
            del self._secret_names[key]
        values = self._secret_values.get(key)
        if values is not None:
            values.pop(name, None)
            if not values:
                del self._secret_values[key]
        self._pending.discard((key, name))
        if self._store is not None:
            try:
                self._store.delete(_store_key(self._ws.info.id, key, name))
            except Exception as exc:
                _log.warning("Secret store failed to delete a value: %s", type(exc).__name__)
        return True

    def _load(self) -> None:
        if stat_stamp(self._path) is None:
            return
        try:
            loaded = load_document(self._path, LOCAL_STATE_KIND, LocalState, self._ws.migrations)
        except StorageError as exc:
            _log.warning("%s is unusable: %s", LOCAL_STATE_FILE, exc.message)
            if self._is_from_newer_version():
                # Not ours to fix: never overwrite what a newer version wrote.
                self._read_only = True
                self._problem = LoadProblem(
                    self._path,
                    "newer_version",
                    "The local state was created by a newer version of Requester and is not used.",
                )
                return
            restored = self._load_backup()
            message = (
                "The local state file is damaged; the last backup was used."
                if restored
                else "The local state file is damaged; it was reset."
            )
            self._problem = LoadProblem(self._path, "invalid", message, exc.details)
            self._quarantine = True
            return
        self._apply(loaded)
        if loaded.read_only:
            self._read_only = True
            self._problem = LoadProblem(
                self._path,
                "newer_version",
                "The local state was created by a newer version of Requester and is read-only.",
            )
        elif loaded.migrated:
            self._migrated_from = loaded.version

    def _is_from_newer_version(self) -> bool:
        try:
            data = json.loads(read_bytes(self._path))
        except StorageError, ValueError, RecursionError:
            return False
        found = parse_schema(data.get("schema")) if isinstance(data, dict) else None
        return found is not None and found[0] == LOCAL_STATE_KIND and found[1] > 1

    def _load_backup(self) -> bool:
        backup = backup_path(self._path)
        if stat_stamp(backup) is None:
            return False
        try:
            loaded = load_document(backup, LOCAL_STATE_KIND, LocalState, self._ws.migrations)
        except StorageError:
            return False
        if loaded.read_only:
            return False
        self._apply(loaded)
        return True

    def _apply(self, loaded: LoadedDocument[LocalState]) -> None:
        model = loaded.model
        self._active_environment = model.active_environment_id
        self._plain = {k: dict(v) for k, v in model.current_values.items() if v}
        self._secret_names = {k: set(v) for k, v in model.secret_current.items() if v}
        self._expanded = list(dict.fromkeys(model.tree_expanded))
        self._allowlist = list(dict.fromkeys(model.cookie_allowlist))


def _scope_key(scope: VarScope, owner_id: str | None) -> str:
    """Key of a scope in the file: ``globals``, ``environment:<id>`` or ``collection:<id>``."""
    if scope not in _PERSISTABLE:
        raise ValidationError(
            f"Scope {scope.value!r} has no stored current values",
            user_message="These variables are not stored.",
        )
    if scope is VarScope.GLOBAL:
        if owner_id is not None:
            raise ValidationError(
                "Globals have no owner", user_message="Global variables have no owner."
            )
        return _GLOBALS_KEY
    if not owner_id:
        raise ValidationError(
            f"Scope {scope.value!r} needs an owner id",
            user_message="The environment or collection is not specified.",
        )
    return f"{scope.value}:{owner_id}"


def _store_key(workspace_id: str, scope_key: str, name: str) -> str:
    return f"requester/{workspace_id}/{scope_key}/{name}"


def _apply_initial(
    variables: list[Variable], current: dict[str, str]
) -> tuple[list[str], list[str]]:
    """Copy ``current`` into the initial values of ``variables``; return (updated, skipped)."""
    updated: list[str] = []
    skipped: list[str] = []
    for name, value in current.items():
        matches = [v for v in variables if v.key == name]
        target = next((v for v in matches if v.enabled), matches[0] if matches else None)
        if target is None:
            variables.append(Variable(key=name, value=value))
            updated.append(name)
        elif target.type == "secret":
            skipped.append(name)
        elif target.value != value:
            target.value = value
            updated.append(name)
    return updated, skipped
