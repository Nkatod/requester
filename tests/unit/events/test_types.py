"""Event types: factories, levels, safe repr."""

import pytest

from requester.core.errors import TransportError, TransportErrorKind
from requester.core.events import (
    DEFAULT_BODY_PREVIEW_LIMIT,
    MASK,
    EventLevel,
    RequestCompleted,
    RequestFailed,
    RequestStarted,
    RunnerProgress,
    ScriptErrorEvent,
    ScriptLogEvent,
    WarningEvent,
)
from requester.core.models import (
    NetworkInfo,
    RedirectHop,
    ResponseData,
    ScriptErrorInfo,
    ScriptLog,
    SentRequest,
    Timings,
)

SECRET = "TOP-SECRET-VALUE"


def response(body: bytes | None = b"hello", **kw: object) -> ResponseData:
    return ResponseData(
        status=200,
        reason="OK",
        http_version="HTTP/1.1",
        headers=[("Content-Type", "text/plain"), ("Set-Cookie", f"sid={SECRET}")],
        body=body,
        body_size=len(body or b""),
        content_type="text/plain",
        timings=Timings(total=12.5),
        network=NetworkInfo(remote_address="127.0.0.1:80"),
        redirects=[RedirectHop(url="http://h/old", status=302)],
        request_sent=SentRequest(
            method="GET",
            url=f"http://h/p?token={SECRET}&a=1",
            headers=[("Authorization", f"Bearer {SECRET}"), ("Cookie", f"sid={SECRET}")],
            body_preview=b"req-body",
            body_size=8,
        ),
        **kw,  # type: ignore[arg-type]
    )


def test_completed_from_response_copies_data() -> None:
    resp = response()
    event = RequestCompleted.from_response("r1", resp, request_name="Get pet")
    assert event.request_id == "r1"
    assert event.request_name == "Get pet"
    assert (event.method, event.status, event.reason) == ("GET", 200, "OK")
    assert event.body_preview == b"hello"
    assert event.body_size == 5
    assert not event.body_truncated
    assert event.response_headers == (
        ("Content-Type", "text/plain"),
        ("Set-Cookie", f"sid={SECRET}"),
    )
    assert event.timings.total == 12.5
    assert event.network.remote_address == "127.0.0.1:80"
    assert [hop.status for hop in event.redirects] == [302]
    # deep copies: later changes of the response do not leak into the event
    resp.request_sent.headers.append(("X", "y"))
    resp.timings.total = 99.0
    assert len(event.sent.headers) == 2
    assert event.timings.total == 12.5


def test_completed_truncates_the_body_preview() -> None:
    body = b"x" * (DEFAULT_BODY_PREVIEW_LIMIT + 10)
    event = RequestCompleted.from_response("r", response(body))
    assert len(event.body_preview) == DEFAULT_BODY_PREVIEW_LIMIT
    assert event.body_truncated
    assert event.body_size == len(body)

    small = RequestCompleted.from_response("r", response(b"abcdef"), preview_limit=3)
    assert small.body_preview == b"abc"
    assert small.body_truncated

    exact = RequestCompleted.from_response("r", response(b"abc"), preview_limit=3)
    assert exact.body_preview == b"abc"
    assert not exact.body_truncated


def test_completed_for_a_streamed_body() -> None:
    resp = response(None, body_file="C:/tmp/body.bin")
    resp.body_size = 1000
    event = RequestCompleted.from_response("r", resp)
    assert event.body_preview == b""
    assert event.body_truncated
    assert event.body_file == "C:/tmp/body.bin"

    empty = response(None)
    assert not RequestCompleted.from_response("r", empty).body_truncated


def test_failed_from_error() -> None:
    err = TransportError(
        TransportErrorKind.DNS, "dns failed", user_message="Could not resolve host", details="x"
    )
    event = RequestFailed.from_error("r", err, method="POST", url="http://h/", request_name="n")
    assert event.kind is TransportErrorKind.DNS
    assert event.user_message == "Could not resolve host"
    assert event.details == "x"
    assert event.level is EventLevel.ERROR
    assert event.is_network


def test_script_events_from_models() -> None:
    log = ScriptLogEvent.from_log(
        ScriptLog(level="warn", text="hi", source="Get pet / Pre-request", line=3), request_id="r"
    )
    assert (log.text, log.script_level, log.source, log.line, log.request_id) == (
        "hi",
        "warn",
        "Get pet / Pre-request",
        3,
        "r",
    )
    err = ScriptErrorEvent.from_info(
        ScriptErrorInfo(source="s", type="NameError", message="m", line=7, traceback="tb")
    )
    assert (err.error_type, err.message, err.line, err.traceback) == ("NameError", "m", 7, "tb")
    assert err.level is EventLevel.ERROR


@pytest.mark.parametrize(
    ("script_level", "level"),
    [
        ("log", EventLevel.LOG),
        ("info", EventLevel.INFO),
        ("warn", EventLevel.WARNING),
        ("error", EventLevel.ERROR),
    ],
)
def test_script_log_levels(script_level: str, level: EventLevel) -> None:
    assert ScriptLogEvent(text="x", script_level=script_level).level is level  # type: ignore[arg-type]


def test_levels_and_flags() -> None:
    started = RequestStarted(request_id="r", method="GET", url="u")
    assert started.is_network and started.shown_in_console
    assert WarningEvent(message="w").level is EventLevel.WARNING
    assert not WarningEvent(message="w").is_network
    progress = RunnerProgress(run_id="1", stage="started")
    assert not progress.shown_in_console
    assert progress.level is EventLevel.INFO
    assert RunnerProgress(run_id="1", stage="error").level is EventLevel.ERROR


def test_unresolved_variables_warning_lists_names() -> None:
    event = WarningEvent.unresolved_variables(["a", "b"], source="Get pet", request_id="r")
    assert event.message == "Unresolved variables: a, b"
    assert event.variables == ("a", "b")


def test_timestamps_are_aware_and_monotonic() -> None:
    a = WarningEvent(message="1")
    b = WarningEvent(message="2")
    assert a.timestamp.tzinfo is not None
    assert a.timestamp <= b.timestamp


def test_events_are_frozen() -> None:
    event = WarningEvent(message="w")
    with pytest.raises(AttributeError):
        event.message = "other"  # type: ignore[misc]


def test_repr_never_contains_secrets() -> None:
    sent = RequestStarted(request_id="r", method="GET", url=f"http://h/p?token={SECRET}&a=1")
    done = RequestCompleted.from_response("r", response(b"body-" + SECRET.encode()))
    failed = RequestFailed(
        request_id="r", method="GET", url=f"http://u:{SECRET}@h/?password={SECRET}"
    )
    script = ScriptLogEvent(text=f"token is {SECRET}")
    error = ScriptErrorEvent(message=f"bad {SECRET}", error_type="ValueError", traceback=SECRET)
    for event in (sent, done, failed, script, error):
        assert SECRET not in repr(event), repr(event)
        assert SECRET not in str(event)
    assert f"token={MASK}" in repr(sent)
    assert "a=1" in repr(sent)
    assert "Set-Cookie" in repr(done)
    assert "Content-Type" in repr(done)


def test_repr_shows_type_and_ids() -> None:
    text = repr(RequestStarted(request_id="r-1", method="GET", url="http://h/"))
    assert text.startswith("RequestStarted(")
    assert "r-1" in text


def test_search_text_has_no_bodies_or_headers() -> None:
    done = RequestCompleted.from_response(
        "r", response(b"body-" + SECRET.encode()), request_name="Get pet"
    )
    assert "Get pet" in done.search_text
    assert "200" in done.search_text
    assert "body-" not in done.search_text
    assert "Bearer" not in done.search_text
