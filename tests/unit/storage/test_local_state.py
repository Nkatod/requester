"""LocalStateRepo: current values, UI state, secrets hook, damaged and newer files."""

import json
import logging
import os
import threading
from pathlib import Path

import pytest

from requester.core.cookies import CookieAllowlist
from requester.core.errors import StorageError, ValidationError
from requester.core.models import Variable, new_environment
from requester.core.storage import (
    LocalStateRepo,
    MigrationRegistry,
    Workspace,
)
from requester.core.storage import local_state as local_state_module
from requester.core.variables import VarScope

from .conftest import make_collection, read_json

ENV = VarScope.ENVIRONMENT
COL = VarScope.COLLECTION
GLB = VarScope.GLOBAL
SECRET = "s3cr3t-VALUE-42"


class FakeSecretStore:
    """In-memory SecretStore that records calls and can be told to fail."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail = False

    def get(self, key: str) -> str | None:
        self.calls.append(("get", key))
        self._check()
        return self.data.get(key)

    def set(self, key: str, value: str) -> None:
        self.calls.append(("set", key))
        self._check()
        self.data[key] = value

    def delete(self, key: str) -> None:
        self.calls.append(("delete", key))
        self._check()
        self.data.pop(key, None)

    def _check(self) -> None:
        if self.fail:
            raise RuntimeError(f"keyring is locked ({SECRET})")


def reopen(ws: Workspace, **kwargs: object) -> tuple[Workspace, LocalStateRepo]:
    """Simulate an application restart: open the workspace and the state again."""
    ws2 = Workspace.open(ws.root)
    return ws2, LocalStateRepo(ws2, **kwargs)  # type: ignore[arg-type]


@pytest.fixture
def state(ws: Workspace) -> LocalStateRepo:
    return LocalStateRepo(ws)


# ---------------------------------------------------------------------- basics


def test_empty_state_has_no_file_and_no_problem(ws: Workspace, state: LocalStateRepo) -> None:
    assert not state.path.exists()
    assert state.get_current(GLB, None, "x") is None
    assert state.active_environment_id is None
    assert state.expanded_nodes == []
    assert state.cookie_allowlist == []
    assert state.problem is None
    assert not state.read_only


def test_current_values_survive_restart(ws: Workspace, state: LocalStateRepo) -> None:
    state.set_current(GLB, None, "userId", "7")
    state.set_current(ENV, "env-1", "baseUrl", "http://localhost:8080")
    state.set_current(COL, "col-1", "page", "2")
    state.set_active_environment("env-1")
    state.set_expanded_nodes(["col-1", "folder-1"])
    state.set_cookie_allowlist(["example.com"])

    _, again = reopen(ws)
    assert again.get_current(GLB, None, "userId") == "7"
    assert again.get_current(ENV, "env-1", "baseUrl") == "http://localhost:8080"
    assert again.get_current(COL, "col-1", "page") == "2"
    assert again.get_current(ENV, "env-2", "baseUrl") is None
    assert again.active_environment_id == "env-1"
    assert again.expanded_nodes == ["col-1", "folder-1"]
    assert again.cookie_allowlist == ["example.com"]
    assert again.current_values(ENV, "env-1") == {"baseUrl": "http://localhost:8080"}


def test_file_format_and_local_gitignore(ws: Workspace, state: LocalStateRepo) -> None:
    state.set_current(GLB, None, "a", "1")
    state.set_current(ENV, "e1", "b", "2")
    data = read_json(state.path)
    assert data == {
        "schema": "requester.local-state/1",
        "current_values": {"globals": {"a": "1"}, "environment:e1": {"b": "2"}},
    }
    assert (ws.local_dir / ".gitignore").read_text(encoding="utf-8") == "*\n"


def test_unchanged_values_do_not_rewrite(
    ws: Workspace, state: LocalStateRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.set_active_environment("e1")
    state.set_expanded_nodes(["a"])
    state.set_cookie_allowlist(["x.com"])
    calls: list[Path] = []
    monkeypatch.setattr(
        local_state_module, "atomic_write_bytes", lambda path, data: calls.append(path)
    )
    state.set_active_environment("e1")
    state.set_expanded_nodes(["a"])
    state.set_node_expanded("a", True)
    state.set_node_expanded("zzz", False)
    state.set_cookie_allowlist(["x.com"])
    state.flush()
    assert calls == []


def test_expanded_nodes_toggle_and_dedupe(state: LocalStateRepo) -> None:
    state.set_expanded_nodes(["a", "b", "a"])
    assert state.expanded_nodes == ["a", "b"]
    state.set_node_expanded("c", True)
    state.set_node_expanded("a", False)
    assert state.expanded_nodes == ["b", "c"]


def test_cookie_allowlist_feeds_the_in_memory_class(ws: Workspace, state: LocalStateRepo) -> None:
    allowlist = CookieAllowlist(["Example.com", "https://api.test/x"])
    state.set_cookie_allowlist(allowlist.domains)
    _, again = reopen(ws)
    assert CookieAllowlist(again.cookie_allowlist).domains == allowlist.domains


@pytest.mark.parametrize(
    ("scope", "owner"),
    [
        (VarScope.DATA, "x"),
        (VarScope.LOCAL, None),
        (VarScope.DYNAMIC, None),
        (GLB, "owner"),
        (ENV, None),
        (COL, ""),
    ],
)
def test_invalid_scope_or_owner(state: LocalStateRepo, scope: VarScope, owner: str | None) -> None:
    with pytest.raises(ValidationError):
        state.set_current(scope, owner, "a", "1")
    with pytest.raises(ValidationError):
        state.get_current(scope, owner, "a")


# ---------------------------------------------------------------------- reset / unset


def test_reset_works_per_scope_and_names(ws: Workspace, state: LocalStateRepo) -> None:
    state.set_current(ENV, "e1", "a", "1")
    state.set_current(ENV, "e1", "b", "2")
    state.set_current(ENV, "e2", "a", "3")
    state.set_current(GLB, None, "g", "4")

    assert state.reset(ENV, "e1", ["a", "nope"]) == 1
    assert state.get_current(ENV, "e1", "a") is None
    assert state.get_current(ENV, "e1", "b") == "2"
    assert state.reset(ENV, "e1") == 1
    assert state.reset(ENV, "e1") == 0
    assert state.get_current(ENV, "e2", "a") == "3"
    assert state.get_current(GLB, None, "g") == "4"

    _, again = reopen(ws)
    assert again.get_current(ENV, "e1", "b") is None
    assert again.get_current(ENV, "e2", "a") == "3"
    assert "environment:e1" not in read_json(state.path).get("current_values", {})


def test_unset_current(state: LocalStateRepo) -> None:
    state.set_current(GLB, None, "a", "1")
    assert state.unset_current(GLB, None, "a")
    assert not state.unset_current(GLB, None, "a")
    assert state.get_current(GLB, None, "a") is None


# ---------------------------------------------------------------------- persist


def test_persist_environment_updates_and_creates_initial_values(
    ws: Workspace, state: LocalStateRepo
) -> None:
    env = new_environment("dev")
    env.variables = [Variable(key="host", value="old"), Variable(key="keep", value="k")]
    ws.environments.create(env)
    state.set_current(ENV, env.id, "host", "new")
    state.set_current(ENV, env.id, "extra", "x")
    state.set_current(ENV, env.id, "keep", "k")  # same as initial: not "updated"

    result = state.persist(ENV, env.id)

    assert sorted(result.updated) == ["extra", "host"]
    saved = {v.key: v.value for v in ws.environments.get(env.id).variables}
    assert saved == {"host": "new", "keep": "k", "extra": "x"}
    assert state.get_current(ENV, env.id, "host") == "new"  # current values stay


def test_persist_only_named_variables(ws: Workspace, state: LocalStateRepo) -> None:
    env = new_environment("dev")
    env.variables = [Variable(key="a", value="1"), Variable(key="b", value="2")]
    ws.environments.create(env)
    state.set_current(ENV, env.id, "a", "A")
    state.set_current(ENV, env.id, "b", "B")
    state.persist(ENV, env.id, ["a"])
    saved = {v.key: v.value for v in ws.environments.get(env.id).variables}
    assert saved == {"a": "A", "b": "2"}


def test_persist_collection_and_globals(ws: Workspace, state: LocalStateRepo) -> None:
    collection = make_collection("C")
    ws.collections.create(collection)
    state.set_current(COL, collection.id, "token", "t")
    state.set_current(GLB, None, "userId", "7")

    assert state.persist(COL, collection.id).updated == ("token",)
    assert state.persist(GLB, None).updated == ("userId",)

    assert [(v.key, v.value) for v in ws.collections.get(collection.id).variables] == [
        ("token", "t")
    ]
    assert [(v.key, v.value) for v in ws.globals.get().variables] == [("userId", "7")]


def test_persist_never_writes_secret_variables(ws: Workspace) -> None:
    store = FakeSecretStore()
    state = LocalStateRepo(ws, secret_store=store)
    env = new_environment("dev")
    env.variables = [Variable(key="pwd", value="", type="secret"), Variable(key="p", value="1")]
    ws.environments.create(env)
    state.set_current(ENV, env.id, "pwd", SECRET, secret=True)
    state.set_current(ENV, env.id, "tok", SECRET + "2", secret=True)  # secret, not declared
    state.set_current(ENV, env.id, "p", "2")

    result = state.persist(ENV, env.id)

    assert result.updated == ("p",)
    assert result.skipped_secrets == ("pwd", "tok")
    env_file = ws.environments.info(env.id).path
    assert SECRET not in env_file.read_text(encoding="utf-8")
    assert {v.key for v in ws.environments.get(env.id).variables} == {"pwd", "p"}


def test_persist_skips_plain_value_of_secret_typed_variable(
    ws: Workspace, state: LocalStateRepo
) -> None:
    env = new_environment("dev")
    env.variables = [Variable(key="pwd", value="", type="secret")]
    ws.environments.create(env)
    state.set_current(ENV, env.id, "pwd", "oops")  # caller forgot secret=True
    result = state.persist(ENV, env.id)
    assert result.updated == ()
    assert result.skipped_secrets == ("pwd",)
    assert ws.environments.get(env.id).variables[0].value == ""


def test_persist_unknown_owner_raises(state: LocalStateRepo) -> None:
    state.set_current(ENV, "missing", "a", "1")
    with pytest.raises(StorageError):
        state.persist(ENV, "missing")


def test_persist_without_values_is_noop(state: LocalStateRepo) -> None:
    assert state.persist(ENV, "missing").updated == ()


# ---------------------------------------------------------------------- secrets


def test_secret_goes_to_store_not_to_file(ws: Workspace) -> None:
    store = FakeSecretStore()
    state = LocalStateRepo(ws, secret_store=store)
    state.set_current(ENV, "e1", "token", SECRET, secret=True)
    state.set_current(ENV, "e1", "host", "h")

    text = state.path.read_text(encoding="utf-8")
    assert SECRET not in text
    assert read_json(state.path)["secret_current"] == {"environment:e1": ["token"]}
    assert list(store.data.values()) == [SECRET]
    assert state.is_secret(ENV, "e1", "token")
    assert not state.is_secret(ENV, "e1", "host")
    assert not any(
        SECRET in p.read_text(encoding="utf-8", errors="ignore")
        for p in ws.root.rglob("*")
        if p.is_file()
    )


def test_secret_survives_restart_through_store(ws: Workspace) -> None:
    store = FakeSecretStore()
    LocalStateRepo(ws, secret_store=store).set_current(ENV, "e1", "token", SECRET, secret=True)

    _, again = reopen(ws, secret_store=store)
    assert again.get_current(ENV, "e1", "token") == SECRET
    assert again.current_values(ENV, "e1") == {"token": SECRET}


def test_secret_without_store_stays_in_memory_only(ws: Workspace, state: LocalStateRepo) -> None:
    state.set_current(ENV, "e1", "token", SECRET, secret=True)
    state.set_current(ENV, "e1", "host", "h")

    assert state.get_current(ENV, "e1", "token") == SECRET  # usable during the session
    assert not any(
        SECRET in p.read_text(encoding="utf-8", errors="ignore")
        for p in ws.root.rglob("*")
        if p.is_file()
    )
    assert "secret_current" not in read_json(state.path)

    _, again = reopen(ws)
    assert again.get_current(ENV, "e1", "token") is None
    assert again.get_current(ENV, "e1", "host") == "h"


def test_attaching_a_store_later_moves_secrets_into_it(
    ws: Workspace, state: LocalStateRepo
) -> None:
    state.set_current(ENV, "e1", "token", SECRET, secret=True)
    store = FakeSecretStore()
    state.attach_secret_store(store)

    assert list(store.data.values()) == [SECRET]
    assert read_json(state.path)["secret_current"] == {"environment:e1": ["token"]}
    _, again = reopen(ws, secret_store=store)
    assert again.get_current(ENV, "e1", "token") == SECRET


def test_failing_store_keeps_value_in_memory_and_out_of_file(
    ws: Workspace, caplog: pytest.LogCaptureFixture
) -> None:
    store = FakeSecretStore()
    store.fail = True
    state = LocalStateRepo(ws, secret_store=store)
    with caplog.at_level(logging.DEBUG):
        state.set_current(ENV, "e1", "token", SECRET, secret=True)  # does not raise
        assert state.get_current(ENV, "e1", "token") == SECRET
        _, again = reopen(ws, secret_store=store)
        assert again.get_current(ENV, "e1", "token") is None  # store still failing
    assert SECRET not in state.path.read_text(encoding="utf-8")
    assert SECRET not in caplog.text
    assert "RuntimeError" in caplog.text  # only the exception type is logged


def test_secret_value_never_in_repr_or_errors(ws: Workspace) -> None:
    state = LocalStateRepo(ws, secret_store=FakeSecretStore())
    state.set_current(ENV, "e1", "token", SECRET, secret=True)
    state.set_current(ENV, "e1", "host", "h")
    assert SECRET not in repr(state)
    with pytest.raises(StorageError) as info:
        state.persist(ENV, "e1")  # e1 does not exist
    assert SECRET not in str(info.value) + info.value.user_message + info.value.details
    result = state.persist(GLB, None)
    assert SECRET not in repr(result)


def test_turning_secret_into_plain_and_back(ws: Workspace) -> None:
    store = FakeSecretStore()
    state = LocalStateRepo(ws, secret_store=store)
    state.set_current(ENV, "e1", "v", SECRET, secret=True)
    state.set_current(ENV, "e1", "v", "plain")  # no longer secret
    assert store.data == {}
    assert read_json(state.path) == {
        "schema": "requester.local-state/1",
        "current_values": {"environment:e1": {"v": "plain"}},
    }
    state.set_current(ENV, "e1", "v", SECRET, secret=True)
    assert "current_values" not in read_json(state.path)
    assert state.get_current(ENV, "e1", "v") == SECRET


def test_reset_and_unset_delete_secrets_from_store(ws: Workspace) -> None:
    store = FakeSecretStore()
    state = LocalStateRepo(ws, secret_store=store)
    state.set_current(ENV, "e1", "a", SECRET, secret=True)
    state.set_current(ENV, "e1", "b", SECRET, secret=True)
    state.set_current(ENV, "e1", "c", "x")
    assert state.unset_current(ENV, "e1", "a")
    assert len(store.data) == 1
    assert state.reset(ENV, "e1") == 2
    assert store.data == {}
    assert read_json(state.path) == {"schema": "requester.local-state/1"}


def test_secret_keys_are_per_workspace_and_hide_values(tmp_path: Path) -> None:
    store = FakeSecretStore()
    ws_a = Workspace.create(tmp_path / "a", "A")
    ws_b = Workspace.create(tmp_path / "b", "B")
    LocalStateRepo(ws_a, secret_store=store).set_current(ENV, "e", "t", "1", secret=True)
    LocalStateRepo(ws_b, secret_store=store).set_current(ENV, "e", "t", "2", secret=True)
    assert sorted(store.data.values()) == ["1", "2"]
    assert all(SECRET not in key for key in store.data)


def test_store_is_not_read_for_plain_values(ws: Workspace) -> None:
    store = FakeSecretStore()
    state = LocalStateRepo(ws, secret_store=store)
    state.set_current(ENV, "e1", "host", "h")
    assert state.get_current(ENV, "e1", "host") == "h"
    assert store.calls == []


# ---------------------------------------------------------------------- damaged / newer files


def test_damaged_state_is_reported_and_quarantined(ws: Workspace) -> None:
    ws.ensure_local_dir()
    path = ws.local_dir / "state.json"
    path.write_text("{ not json", encoding="utf-8")

    state = LocalStateRepo(ws)

    assert state.problem is not None
    assert state.problem.kind == "invalid"
    assert state.problem.path == path
    assert state.get_current(GLB, None, "a") is None
    assert path.read_text(encoding="utf-8") == "{ not json"  # reading never touches the file

    state.set_current(GLB, None, "a", "1")
    assert (ws.local_dir / "state.json.corrupt").read_text(encoding="utf-8") == "{ not json"
    assert read_json(path)["current_values"] == {"globals": {"a": "1"}}


def test_invalid_content_does_not_replace_a_good_backup(ws: Workspace) -> None:
    state = LocalStateRepo(ws)
    state.set_current(GLB, None, "good", "1")
    state.set_current(GLB, None, "good", "2")  # .bak now holds good=1
    path = state.path
    path.write_text(json.dumps({"schema": "requester.local-state/1", "bogus": 1}), "utf-8")

    again = LocalStateRepo(ws)

    assert again.problem is not None
    assert again.get_current(GLB, None, "good") == "1"  # restored from the .bak
    again.set_current(GLB, None, "other", "x")
    assert (ws.local_dir / "state.json.corrupt").exists()
    assert read_json(path)["current_values"] == {"globals": {"good": "1", "other": "x"}}
    assert read_json(ws.local_dir / "state.json.bak")["current_values"] == {
        "globals": {"good": "1"}
    }


def test_wrong_kind_of_file_is_a_problem(ws: Workspace) -> None:
    ws.ensure_local_dir()
    (ws.local_dir / "state.json").write_text('{"schema": "requester.globals/1"}', "utf-8")
    state = LocalStateRepo(ws)
    assert state.problem is not None
    assert state.problem.kind == "invalid"


def test_newer_version_is_read_only(ws: Workspace) -> None:
    ws.ensure_local_dir()
    path = ws.local_dir / "state.json"
    original = json.dumps(
        {
            "schema": "requester.local-state/2",
            "current_values": {"globals": {"a": "1"}},
            "active_environment_id": "e1",
        }
    )
    path.write_text(original, encoding="utf-8")

    state = LocalStateRepo(ws)

    assert state.read_only
    assert state.problem is not None
    assert state.problem.kind == "newer_version"
    assert state.get_current(GLB, None, "a") == "1"
    state.set_current(GLB, None, "b", "2")  # kept in memory, never written
    assert state.get_current(GLB, None, "b") == "2"
    assert path.read_text(encoding="utf-8") == original


def test_newer_version_with_unknown_fields_is_a_problem_not_a_crash(ws: Workspace) -> None:
    ws.ensure_local_dir()
    path = ws.local_dir / "state.json"
    path.write_text('{"schema": "requester.local-state/9", "future": {}}', "utf-8")
    original = path.read_text(encoding="utf-8")
    state = LocalStateRepo(ws)
    assert state.problem is not None
    assert state.problem.kind == "newer_version"
    assert state.read_only
    assert state.get_current(GLB, None, "a") is None
    state.set_current(GLB, None, "a", "1")
    assert path.read_text(encoding="utf-8") == original
    assert not (ws.local_dir / "state.json.corrupt").exists()


def test_migration_of_an_old_state_file(tmp_path: Path) -> None:
    registry = MigrationRegistry()

    @registry.register("local-state", 0)
    def _v0_to_v1(data: dict[str, object]) -> dict[str, object]:
        data["active_environment_id"] = data.pop("active_env")
        return data

    ws = Workspace.create(tmp_path / "ws", "T", migrations=registry)
    ws.ensure_local_dir()
    path = ws.local_dir / "state.json"
    old = '{"schema": "requester.local-state/0", "active_env": "e7"}'
    path.write_text(old, encoding="utf-8")

    state = LocalStateRepo(ws)
    assert registry.current_version("local-state") == 1
    assert state.active_environment_id == "e7"
    assert state.problem is None

    state.set_current(GLB, None, "a", "1")
    assert (ws.local_dir / "state.json.v0.bak").read_text(encoding="utf-8") == old
    assert read_json(path)["schema"] == "requester.local-state/1"
    assert read_json(path)["active_environment_id"] == "e7"


# ---------------------------------------------------------------------- writing


def test_batch_writes_once(
    ws: Workspace, state: LocalStateRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = local_state_module.atomic_write_bytes

    def counting(path: Path, data: bytes) -> None:
        calls.append(1)
        real(path, data)

    monkeypatch.setattr(local_state_module, "atomic_write_bytes", counting)
    with state.batch():
        state.set_current(GLB, None, "a", "1")
        with state.batch():
            state.set_current(GLB, None, "b", "2")
        assert calls == []
    assert calls == [1]
    assert read_json(state.path)["current_values"] == {"globals": {"a": "1", "b": "2"}}


def test_autosave_off_needs_flush(ws: Workspace) -> None:
    state = LocalStateRepo(ws, autosave=False)
    state.set_current(GLB, None, "a", "1")
    assert not state.path.exists()
    state.flush()
    assert read_json(state.path)["current_values"] == {"globals": {"a": "1"}}


def test_failed_write_keeps_file_and_memory_and_retries(
    ws: Workspace, state: LocalStateRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.set_current(GLB, None, "a", "1")
    before = state.path.read_text(encoding="utf-8")

    def broken(*_args: object) -> None:
        raise OSError("simulated crash")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(StorageError):
        state.set_current(GLB, None, "b", "2")
    monkeypatch.undo()

    assert state.path.read_text(encoding="utf-8") == before
    assert sorted(p.name for p in ws.local_dir.iterdir() if p.name.endswith(".tmp")) == []
    assert state.get_current(GLB, None, "b") == "2"
    state.flush()  # pending change is written by the next flush
    assert read_json(state.path)["current_values"] == {"globals": {"a": "1", "b": "2"}}


def test_concurrent_saves_do_not_fail(ws: Workspace, state: LocalStateRepo) -> None:
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            for i in range(25):
                state.set_current(ENV, "e1", f"v{index}-{i}", str(i))
                state.set_node_expanded(f"n{index}-{i}", True)
                if i % 5 == 0:
                    state.reset(ENV, "e1", [f"v{index}-{i - 1}"])
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    _, again = reopen(ws)
    assert again.current_values(ENV, "e1") == state.current_values(ENV, "e1")
    assert again.expanded_nodes == state.expanded_nodes
    assert len(again.expanded_nodes) == 8 * 25
