"""Secrets never reach the database; bodies are truncated (T-018)."""

import json
import logging
import sqlite3
from pathlib import Path
from urllib.parse import quote

import pytest
from tests.unit.history.conftest import EntryFactory, StoreFactory

from requester.core.errors import StorageError
from requester.core.events import MASK
from requester.core.history import HistoryEntry, HistoryStore, Masker
from requester.core.models import (
    Auth,
    FormField,
    Header,
    HistorySettings,
    KeyValue,
    QueryParam,
    Request,
    Url,
)

SECRET = "s3cr3t-value"


def _dump(db_path: Path) -> bytes:
    """Everything that is in the database file(s), as raw bytes."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        rows = conn.execute("SELECT * FROM history").fetchall()
    finally:
        conn.close()
    return repr(rows).encode("utf-8", "backslashreplace") + db_path.read_bytes()


# ------------------------------------------------------------------ truncation


def test_body_is_truncated_to_max_body_kb(
    make_store: StoreFactory, make_entry: EntryFactory
) -> None:
    store = make_store(HistorySettings(max_body_kb=1))
    entry = make_entry(response_body=b"a" * 3000, response_size=3000)
    stored = store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    assert loaded.response_body == b"a" * 1024
    assert loaded.response_body_truncated is True
    assert loaded.response_size == 3000  # the real size is kept
    assert stored == loaded
    assert entry.response_body == b"a" * 3000  # the argument is untouched


def test_body_at_the_limit_is_not_truncated(
    make_store: StoreFactory, make_entry: EntryFactory
) -> None:
    store = make_store(HistorySettings(max_body_kb=1))
    entry = make_entry(response_body=b"a" * 1024)
    store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    assert loaded.response_body == b"a" * 1024
    assert loaded.response_body_truncated is False


def test_zero_body_limit_stores_an_empty_marker_body(
    make_store: StoreFactory, make_entry: EntryFactory
) -> None:
    store = make_store(HistorySettings(max_body_kb=0))
    entry = make_entry(response_body=b"abc")
    store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    assert loaded.response_body == b""
    assert loaded.response_body_truncated is True


def test_save_response_body_off_drops_the_body_but_keeps_headers(
    make_store: StoreFactory, make_entry: EntryFactory
) -> None:
    store = make_store(HistorySettings(save_response_body=False))
    entry = make_entry(response_body=b"abc", response_headers=[("X-A", "1")])
    store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    assert loaded.response_body is None
    assert loaded.response_body_truncated is False
    assert loaded.response_headers == [("X-A", "1")]


def test_secret_split_by_truncation_is_not_leaked(
    make_store: StoreFactory, make_entry: EntryFactory, db_path: Path
) -> None:
    store = make_store(HistorySettings(max_body_kb=1))
    body = b"x" * (1024 - 5) + SECRET.encode() + b"tail"
    store.add(make_entry(response_body=body), secrets=[SECRET])
    assert SECRET.encode() not in _dump(db_path)
    assert SECRET[:5].encode() not in _dump(db_path).replace(b"s3cr3t-value", b"")


# ------------------------------------------------------------------ masking


def test_sensitive_response_headers_are_masked(
    store: HistoryStore, make_entry: EntryFactory, db_path: Path
) -> None:
    entry = make_entry(
        response_headers=[
            ("Content-Type", "application/json"),
            ("Set-Cookie", "sid=abc123"),
            ("set-cookie", "other=zzz"),
            ("X-Echo", f"got {SECRET}"),
        ]
    )
    store.add(entry, secrets=[SECRET])
    loaded = store.get(entry.id)
    assert loaded is not None
    assert loaded.response_headers == [
        ("Content-Type", "application/json"),
        ("Set-Cookie", MASK),
        ("set-cookie", MASK),
        ("X-Echo", f"got {MASK}"),
    ]
    dump = _dump(db_path)
    assert b"abc123" not in dump
    assert SECRET.encode() not in dump


def test_secret_values_are_masked_in_url_body_error_and_request(
    store: HistoryStore, make_entry: EntryFactory, make_request, db_path: Path
) -> None:
    request = make_request(f"https://api.test/x?key={SECRET}&a=1")
    request.headers.append(Header(key="X-Api-Key", value=SECRET))
    request.headers.append(Header(key="Authorization", value=f"Bearer {SECRET}"))
    request.url.query.append(QueryParam(key="key", value=SECRET))
    request.description = f"note {SECRET}"
    entry = HistoryEntry(
        method="GET",
        url=f"https://api.test/x?key={SECRET}&a=1",
        url_template="{{base}}/x?key={{k}}",
        error_kind="other",
        error_message=f"failed at https://api.test/x?token=abc&key={SECRET}",
        request=request,
        response_headers=[],
        response_body=f'{{"echo": "{SECRET}"}}'.encode(),
    )
    stored = store.add(entry, secrets=[SECRET])
    loaded = store.get(entry.id)
    assert loaded == stored
    assert loaded is not None
    assert loaded.url == f"https://api.test/x?key={MASK}&a=1"
    assert loaded.url_template == "{{base}}/x?key={{k}}"
    assert loaded.error_message == f"failed at https://api.test/x?token={MASK}&key={MASK}"
    assert loaded.response_body == f'{{"echo": "{MASK}"}}'.encode()
    assert loaded.request.description == f"note {MASK}"
    assert [h.value for h in loaded.request.headers] == [MASK, MASK]
    assert loaded.request.url.query[0].value == MASK
    assert SECRET.encode() not in _dump(db_path)
    assert entry.request.headers[0].value == SECRET  # the argument is untouched


def test_json_escaped_and_url_encoded_forms_are_masked(
    store: HistoryStore, make_entry: EntryFactory, db_path: Path
) -> None:
    tricky = 'pa"ss\\w/rd é&='
    entry = make_entry(
        url=f"https://api.test/?v={quote(tricky, safe='')}",
        response_body=json.dumps({"v": tricky}).encode(),
        response_headers=[("X-V", tricky)],
    )
    store.add(entry, secrets=[tricky])
    loaded = store.get(entry.id)
    assert loaded is not None
    assert MASK in loaded.url
    assert quote(tricky, safe="") not in loaded.url
    assert loaded.response_body is not None
    assert json.loads(loaded.response_body) == {"v": MASK}
    assert loaded.response_headers == [("X-V", MASK)]
    dump = _dump(db_path)
    assert b"pa" + b'\\"ss' not in dump
    assert b"w/rd" not in dump


def test_longer_secret_wins_over_the_secret_inside_it() -> None:
    masker = Masker(["abc", "abcdef"])
    assert masker.text("x abcdef y abc") == f"x {MASK} y {MASK}"


def test_empty_secrets_are_ignored() -> None:
    masker = Masker(["", ""])
    assert masker.text("unchanged") == "unchanged"
    assert masker.data(b"unchanged") == b"unchanged"


def test_masker_repr_hides_secrets() -> None:
    assert SECRET not in repr(Masker([SECRET]))


def test_sensitive_names_in_the_snapshot_are_masked_without_secret_list(
    store: HistoryStore, db_path: Path
) -> None:
    request = Request(
        id="r1",
        name="n",
        url=Url(
            raw="https://u:p4ss@api.test/x?token=t0k&q=1",
            query=[QueryParam(key="token", value="t0k"), QueryParam(key="q", value="1")],
        ),
        headers=[
            Header(key="Cookie", value="sid=c00kie"),
            Header(key="Proxy-Authorization", value="Basic pr0xy"),
            Header(key="Accept", value="*/*"),
        ],
        auth=Auth(
            type="bearer",
            configs={
                "bearer": {"token": "bearer-t0ken"},
                "basic": {"username": "alice", "password": "pw-lit"},
                "oauth2": {
                    "client_secret": "cs-lit",
                    "access_token_url": "https://auth.test/token",
                    "token_name": "Token",
                    "password": "{{pw}}",
                    "grant_type": "password",
                },
                "apikey": {"key": "X-Key", "value": "ak-lit", "in": "header"},
            },
        ),
    )
    request.body.mode = "urlencoded"
    request.body.urlencoded = [
        KeyValue(key="password", value="body-pw"),
        KeyValue(key="user", value="alice"),
    ]
    request.body.formdata = [
        FormField(key="client_secret", value="form-cs"),
        FormField(key="note", value="hello"),
    ]
    entry = HistoryEntry(
        method="GET", url=request.url.raw, url_template=request.url.raw, request=request
    )
    store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    snap = loaded.request
    assert snap.url.raw == f"https://u:{MASK}@api.test/x?token={MASK}&q=1"
    assert [(q.key, q.value) for q in snap.url.query] == [("token", MASK), ("q", "1")]
    assert [(h.key, h.value) for h in snap.headers] == [
        ("Cookie", MASK),
        ("Proxy-Authorization", MASK),
        ("Accept", "*/*"),
    ]
    assert snap.auth.configs["bearer"] == {"token": MASK}
    assert snap.auth.configs["basic"] == {"username": "alice", "password": MASK}
    assert snap.auth.configs["oauth2"] == {
        "client_secret": MASK,
        "access_token_url": "https://auth.test/token",
        "token_name": "Token",
        "password": "{{pw}}",  # a variable reference is not a secret
        "grant_type": "password",
    }
    assert snap.auth.configs["apikey"] == {"key": "X-Key", "value": MASK, "in": "header"}
    assert [(p.key, p.value) for p in snap.body.urlencoded] == [
        ("password", MASK),
        ("user", "alice"),
    ]
    assert [(f.key, f.value) for f in snap.body.formdata] == [
        ("client_secret", MASK),
        ("note", "hello"),
    ]
    dump = _dump(db_path)
    for leaked in (b"t0k", b"c00kie", b"pr0xy", b"bearer-t0ken", b"pw-lit", b"cs-lit", b"ak-lit"):
        assert leaked not in dump
    for leaked in (b"body-pw", b"form-cs", b"p4ss"):
        assert leaked not in dump


def test_raw_postman_auth_is_not_stored(store: HistoryStore, make_request) -> None:
    request = make_request()
    request.auth = Auth(type="unsupported", raw_postman={"type": "hawk", "hawk": [{"key": SECRET}]})
    entry = HistoryEntry(method="GET", url="u", url_template="u", request=request)
    store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    assert SECRET not in loaded.request.model_dump_json()


def test_secrets_do_not_appear_in_logs_or_errors(
    store: HistoryStore,
    make_entry: EntryFactory,
    caplog: pytest.LogCaptureFixture,
    db_path: Path,
) -> None:
    caplog.set_level(logging.DEBUG)
    entry = make_entry(url=f"https://api.test/?token={SECRET}", response_body=SECRET.encode())
    store.add(entry, secrets=[SECRET])
    store.delete(entry.id)
    store.apply_retention()
    duplicate = make_entry(url=f"https://api.test/?x={SECRET}")
    store.add(duplicate, secrets=[SECRET])
    with pytest.raises(StorageError) as info:
        store.add(duplicate, secrets=[SECRET])
    text = caplog.text + str(info.value) + info.value.details + info.value.user_message
    assert SECRET not in text
    assert "api.test" not in caplog.text
