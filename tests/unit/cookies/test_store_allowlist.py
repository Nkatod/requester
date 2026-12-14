"""Persistence of the cookie jar and the script allowlist (T-016)."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tests.support.fakes import FakeClock

from requester.core.cookies import (
    COOKIES_SCHEMA,
    CookieAccessError,
    CookieAllowlist,
    CookieJar,
    ScriptCookies,
    load_cookies,
    save_cookies,
)
from requester.core.errors import MigrationError, StorageError, ValidationError
from requester.core.models import CookieData


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 6, 1, 12, 0, tzinfo=UTC))


def fill(jar: CookieJar) -> None:
    jar.store_from_response(
        "https://www.example.com/app/login",
        [
            ("Set-Cookie", "sid=abc; Domain=example.com; Path=/; Secure; HttpOnly; SameSite=Lax"),
            ("Set-Cookie", "pref=dark; Max-Age=3600"),
            ("Set-Cookie", "tmp=1"),
            ("Set-Cookie", "uni=привет"),
        ],
    )


# ------------------------------------------------------------------ persistence


def test_roundtrip(tmp_path: Path, clock: FakeClock) -> None:
    path = tmp_path / ".local" / "cookies.json"
    jar = CookieJar(clock=clock.now)
    fill(jar)
    jar.save(path)
    assert not jar.dirty

    loaded = CookieJar.load(path, clock=clock.now)
    assert loaded.cookies() == jar.cookies()
    assert loaded.path == path
    assert not loaded.dirty
    assert loaded.cookie_header_for("https://www.example.com/app/x") == jar.cookie_header_for(
        "https://www.example.com/app/x"
    )


def test_file_format(tmp_path: Path, clock: FakeClock) -> None:
    path = tmp_path / "cookies.json"
    jar = CookieJar(clock=clock.now)
    jar.store_from_response(
        "https://example.com/",
        [
            (
                "Set-Cookie",
                "sid=abc; Path=/; Expires=Fri, 01 Jan 2027 00:00:00 GMT; Secure; HttpOnly",
            )
        ],
    )
    jar.save(path)
    text = path.read_text(encoding="utf-8")
    assert text.endswith("\n")
    data = json.loads(text)
    assert data["schema"] == COOKIES_SCHEMA == "requester.cookies/1"
    (entry,) = data["cookies"]
    assert entry == {
        "name": "sid",
        "value": "abc",
        "domain": "example.com",
        "host_only": True,
        "path": "/",
        "expires": "2027-01-01T00:00:00Z",
        "secure": True,
        "http_only": True,
        "same_site": None,
        "created_at": "2026-06-01T12:00:00Z",
    }


def test_expired_cookies_are_not_saved_or_loaded(tmp_path: Path, clock: FakeClock) -> None:
    path = tmp_path / "cookies.json"
    jar = CookieJar(clock=clock.now)
    jar.store_from_response(
        "http://h.test/", [("Set-Cookie", "a=1; Max-Age=60"), ("Set-Cookie", "b=2")]
    )
    clock.advance(120)
    jar.save(path)
    assert [c["name"] for c in json.loads(path.read_text("utf-8"))["cookies"]] == ["b"]
    clock.advance(10)
    save_cookies(
        path,
        [
            CookieData(
                name="old", value="1", domain="h.test", expires=clock.now().replace(year=2020)
            )
        ],
    )
    assert CookieJar.load(path, clock=clock.now).cookies() == []


def test_missing_file_is_empty_jar(tmp_path: Path) -> None:
    assert CookieJar.load(tmp_path / "nope" / "cookies.json").cookies() == []
    assert load_cookies(tmp_path / "nope.json") == []


def test_save_without_path_fails(clock: FakeClock) -> None:
    with pytest.raises(ValidationError):
        CookieJar(clock=clock.now).save()


def test_save_to_remembered_path(tmp_path: Path, clock: FakeClock) -> None:
    path = tmp_path / "cookies.json"
    jar = CookieJar.load(path, clock=clock.now)
    fill(jar)
    jar.save()
    assert path.exists()


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '{"cookies": []}',
        '{"schema": "other/1", "cookies": []}',
        '{"schema": "requester.cookies/1"}',
    ],
)
def test_damaged_file_raises_storage_error(tmp_path: Path, content: str) -> None:
    path = tmp_path / "cookies.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(StorageError) as info:
        load_cookies(path)
    assert info.value.path == path


def test_newer_schema_raises_migration_error(tmp_path: Path) -> None:
    path = tmp_path / "cookies.json"
    path.write_text('{"schema": "requester.cookies/2", "cookies": []}', encoding="utf-8")
    with pytest.raises(MigrationError):
        load_cookies(path)


def test_invalid_entries_are_skipped_and_logged_without_values(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "cookies.json"
    good = {"name": "a", "value": "topsecret", "domain": "h.test"}
    bad = {"name": "b", "value": "topsecret", "domain": "h.test", "bogus": 1}
    path.write_text(
        json.dumps({"schema": COOKIES_SCHEMA, "cookies": [good, bad, 5]}), encoding="utf-8"
    )
    with caplog.at_level(logging.DEBUG):
        cookies = load_cookies(path)
    assert [c.name for c in cookies] == ["a"]
    assert "topsecret" not in caplog.text
    assert "2" in caplog.text


def test_failed_write_keeps_previous_file(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "cookies.json"
    jar = CookieJar(clock=clock.now)
    fill(jar)
    jar.save(path)
    before = path.read_bytes()

    def boom(self: Path, target: object) -> Path:
        raise OSError("disk on fire")

    monkeypatch.setattr(Path, "replace", boom)
    jar.clear()
    with pytest.raises(StorageError):
        jar.save()
    monkeypatch.undo()
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["cookies.json"]  # no tmp leftovers
    assert jar.dirty  # the change is still pending


# ------------------------------------------------------------------ allowlist


def test_allowlist_normalisation_and_matching() -> None:
    allow = CookieAllowlist(
        ["Example.com", ".api.test", "https://shop.test/path", "  ", "bad domain", "example.com"]
    )
    assert allow.domains == ["example.com", "api.test", "shop.test"]
    assert allow.allows("https://example.com/x")
    assert allow.allows("http://deep.sub.example.com")
    assert allow.allows("http://api.test:8080/")
    assert not allow.allows("http://notexample.com/")
    assert not allow.allows("http://test/")
    assert not allow.allows("")


def test_allowlist_add_remove() -> None:
    allow = CookieAllowlist()
    assert allow.add(" Foo.COM ") == "foo.com"
    allow.add("foo.com")
    assert allow.domains == ["foo.com"]
    with pytest.raises(ValidationError):
        allow.add("   ")
    assert allow.remove(".foo.com")
    assert not allow.remove("foo.com")
    assert not allow.remove("")


def test_allowlist_require() -> None:
    allow = CookieAllowlist(["ok.test"])
    allow.require("http://ok.test/")
    with pytest.raises(CookieAccessError) as info:
        allow.require("http://nope.test/")
    assert "allowlist" in info.value.user_message.lower()


# ------------------------------------------------------------------ script facade


@pytest.fixture
def script(clock: FakeClock) -> tuple[ScriptCookies, CookieJar]:
    jar = CookieJar(clock=clock.now)
    return ScriptCookies(jar, CookieAllowlist(["ok.test"])), jar


def test_script_get_set_unset_clear(script: tuple[ScriptCookies, CookieJar]) -> None:
    cookies, jar = script
    cookies.set("https://api.ok.test/x", "a", "1", domain="ok.test", secure=True, same_site="Lax")
    cookies.set("https://api.ok.test/x", "b", "2")
    found = cookies.get("https://api.ok.test/y", "a")
    assert found is not None
    assert (found.value, found.host_only, found.secure, found.same_site) == (
        "1",
        False,
        True,
        "Lax",
    )
    assert [c.name for c in cookies.get_all("https://api.ok.test/")] == ["a", "b"]
    assert cookies.get("http://api.ok.test/", "a") is None  # Secure over http
    assert cookies.unset("https://api.ok.test/", "a") == 1
    assert cookies.get("https://api.ok.test/", "a") is None
    assert cookies.clear("https://api.ok.test/") == 1
    assert len(jar) == 0


def test_script_set_expiry_forms(script: tuple[ScriptCookies, CookieJar], clock: FakeClock) -> None:
    cookies, jar = script
    cookies.set("http://ok.test/", "m", "1", max_age=60)
    cookies.set("http://ok.test/", "e", "1", expires="Fri, 01 Jan 2027 00:00:00 GMT")
    cookies.set("http://ok.test/", "d", "1", expires=datetime(2027, 1, 1, tzinfo=UTC))
    assert len(jar) == 3
    with pytest.raises(ValidationError):
        cookies.set("http://ok.test/", "x", "1", expires="not a date")


def test_script_denied_outside_allowlist(script: tuple[ScriptCookies, CookieJar]) -> None:
    cookies, jar = script
    jar.add_from_string("other.test", "a=1")
    with pytest.raises(CookieAccessError):
        cookies.get("http://other.test/", "a")
    with pytest.raises(CookieAccessError):
        cookies.get_all("http://other.test/")
    with pytest.raises(CookieAccessError):
        cookies.set("http://other.test/", "a", "2")
    with pytest.raises(CookieAccessError):
        cookies.unset("http://other.test/", "a")
    with pytest.raises(CookieAccessError):
        cookies.clear("http://other.test/")
    assert len(jar) == 1


def test_script_set_rejects_foreign_domain(script: tuple[ScriptCookies, CookieJar]) -> None:
    cookies, _ = script
    with pytest.raises(ValidationError):
        cookies.set("http://api.ok.test/", "a", "1", domain="other.test")
