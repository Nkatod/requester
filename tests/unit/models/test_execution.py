"""Execution data models (docs/DATA_MODEL.md section 2.9)."""

import copy
import json
from datetime import UTC, datetime

import pytest

from requester.core.errors import TransportError, TransportErrorKind, ValidationError
from requester.core.models import (
    AutoHeader,
    BodyPayload,
    CookieData,
    ExecutionResult,
    MultipartPart,
    NetworkInfo,
    PreparedRequest,
    RedirectHop,
    ResponseData,
    ScopeChanges,
    ScriptErrorInfo,
    ScriptLog,
    SentRequest,
    TestResult,
    Timings,
    VariableChanges,
    from_json,
    to_json,
)

T0 = datetime(2026, 12, 13, 19, 48, tzinfo=UTC)
BINARY = bytes(range(256))  # not valid UTF-8


def full_prepared() -> PreparedRequest:
    return PreparedRequest(
        method="POST",
        url="https://example.com/a?b=1",
        headers=[("Accept", "*/*"), ("X-Dup", "1"), ("X-Dup", "2")],
        body=BodyPayload(
            kind="multipart",
            boundary="----b",
            parts=[
                MultipartPart(name="f", data=b"text", content_type="text/plain"),
                MultipartPart(name="file", filename="a.bin", file_path="C:/a.bin"),
            ],
        ),
        auto_headers=[AutoHeader(name="Host", value="example.com", enabled=False)],
        unresolved_variables=["missing"],
        auth_source="Collection 'Petstore'",
    )


def full_response() -> ResponseData:
    return ResponseData(
        status=200,
        reason="OK",
        http_version="HTTP/2",
        headers=[("Set-Cookie", "a=1"), ("set-cookie", "b=2"), ("Content-Type", "x/y")],
        body=BINARY,
        body_size=256,
        body_size_compressed=100,
        headers_size=80,
        content_type="x/y",
        charset="utf-8",
        timings=Timings(dns=1.5, tcp=2.0, total=10.25),
        network=NetworkInfo(
            http_version="HTTP/2",
            remote_address="1.2.3.4:443",
            tls_version="TLSv1.3",
            cert_subject_cn="example.com",
            cert_valid_from=T0,
            cert_valid_to=T0.replace(year=2027),
            cert_san=["example.com", "*.example.com"],
        ),
        redirects=[
            RedirectHop(url="http://example.com/", status=301, headers=[("Location", "/x")])
        ],
        request_sent=SentRequest(
            method="GET", url="https://example.com/", headers=[("Host", "example.com")]
        ),
        cookies=[
            CookieData(
                name="a",
                value="1",
                domain="example.com",
                host_only=False,
                expires=T0,
                secure=True,
                http_only=True,
                same_site="Lax",
                created_at=T0,
            )
        ],
    )


def full_result() -> ExecutionResult:
    return ExecutionResult(
        response=full_response(),
        tests=[
            TestResult(name="ok", status="passed", source="Req / Tests"),
            TestResult(name="bad", status="failed", message="assert 1 == 2"),
        ],
        logs=[ScriptLog(level="warn", text="hm", source="c", line=3), ScriptLog(text="x")],
        script_errors=[
            ScriptErrorInfo(source="s", type="KeyError", message="'a'", line=5, traceback="tb")
        ],
        variable_changes=VariableChanges(
            globals_=ScopeChanges(set={"a": "1"}, unset=["b"]),
            environment=ScopeChanges(set={"token": "t"}),
        ),
        skipped=False,
    )


@pytest.mark.parametrize(
    "model",
    [
        full_prepared(),
        full_response(),
        full_response().request_sent,
        full_response().cookies[0],
        full_response().network,
        full_result(),
        VariableChanges(),
        TestResult(name="n", status="skipped"),
    ],
    ids=lambda m: type(m).__name__,
)
def test_roundtrip(model: object) -> None:
    text = to_json(model)  # type: ignore[arg-type]
    assert text.endswith("\n")
    assert from_json(text, type(model)) == model  # type: ignore[type-var]


def test_bytes_roundtrip_is_lossless() -> None:
    restored = from_json(to_json(full_response()), ResponseData)
    assert restored.body == BINARY
    sent = SentRequest(method="PUT", url="u", body_preview=BINARY[:64], body_size=1000)
    assert from_json(to_json(sent), SentRequest).body_preview == BINARY[:64]


def test_headers_keep_order_case_and_duplicates() -> None:
    restored = from_json(to_json(full_prepared()), PreparedRequest)
    assert restored.headers == [("Accept", "*/*"), ("X-Dup", "1"), ("X-Dup", "2")]
    resp = from_json(to_json(full_response()), ResponseData)
    assert [n for n, _ in resp.headers] == ["Set-Cookie", "set-cookie", "Content-Type"]


def test_defaults() -> None:
    p = PreparedRequest(url="http://x")
    assert (p.method, p.headers, p.auto_headers, p.unresolved_variables) == ("GET", [], [], [])
    assert p.body == BodyPayload(kind="none")
    assert p.auth_source is None
    assert AutoHeader(name="Host", value="h").enabled is True
    t = Timings()
    assert all(v is None for v in t.model_dump().values())
    r = ResponseData(status=204, request_sent=SentRequest(method="GET", url="u"))
    assert r.body is None
    assert r.body_file is None
    assert r.body_size == 0
    assert r.body_size_compressed is None
    assert r.redirects == []
    assert r.cookies == []
    assert r.network == NetworkInfo()
    e = ExecutionResult()
    assert e.response is None
    assert e.error is None
    assert (e.tests, e.logs, e.script_errors) == ([], [], [])
    assert e.variable_changes == VariableChanges()
    assert e.skipped is False
    assert CookieData(name="a", value="b").path == "/"
    assert CookieData(name="a", value="b").host_only is True


def test_defaults_are_not_shared() -> None:
    a, b = ExecutionResult(), ExecutionResult()
    a.tests.append(TestResult(name="x", status="passed"))
    a.variable_changes.local.set["k"] = "v"
    assert b.tests == []
    assert b.variable_changes.local.set == {}


def test_variable_changes_use_globals_key() -> None:
    vc = VariableChanges(globals_=ScopeChanges(set={"a": "1"}))
    assert json.loads(to_json(vc)) == {"globals": {"set": {"a": "1"}}}
    assert VariableChanges(globals=ScopeChanges(unset=["x"])).globals_.unset == ["x"]  # type: ignore[call-arg]


def test_literals_and_constraints_are_validated() -> None:
    with pytest.raises(ValidationError):
        from_json('{"name": "n", "status": "meh"}', TestResult)
    with pytest.raises(ValidationError):
        from_json('{"text": "t", "level": "debug"}', ScriptLog)
    with pytest.raises(ValidationError):
        from_json('{"name": "a", "value": "b", "same_site": "Weird"}', CookieData)
    with pytest.raises(ValidationError):
        from_json('{"kind": "stream"}', BodyPayload)
    with pytest.raises(ValidationError):
        from_json('{"status": -1, "request_sent": {"method": "GET", "url": "u"}}', ResponseData)
    with pytest.raises(ValidationError):
        from_json('{"url": "u", "bogus": 1}', PreparedRequest)
    with pytest.raises(ValidationError):
        from_json('{"method": "GET"}', PreparedRequest)  # url is required


def test_error_messages_do_not_leak_header_values() -> None:
    secret = "Bearer SECRET-TOKEN-XYZ"
    with pytest.raises(ValidationError) as info:
        from_json(
            json.dumps({"url": "u", "headers": [["Authorization", secret, "extra"]]}),
            PreparedRequest,
        )
    err = info.value
    assert secret not in str(err) + err.user_message + err.details


def test_execution_result_error_is_not_serialized() -> None:
    err = TransportError(TransportErrorKind.TIMEOUT, "timed out", user_message="Timed out")
    result = ExecutionResult(error=err, skipped=True)
    assert result.error is err
    assert json.loads(to_json(result)) == {"skipped": True}
    assert "error" not in json.loads(result.model_dump_json())


def test_execution_result_deep_copy_keeps_error() -> None:
    err = TransportError(TransportErrorKind.DNS, "no host", user_message="No such host")
    result = ExecutionResult(response=full_response(), error=err)
    for clone in (result.model_copy(deep=True), copy.deepcopy(result)):
        assert clone == result or clone.response == result.response
        assert clone.error is not err
        assert clone.error is not None
        assert clone.error.kind is TransportErrorKind.DNS
        assert clone.error.user_message == "No such host"
        assert clone.response is not result.response


def test_execution_result_rejects_non_transport_error() -> None:
    with pytest.raises(ValueError, match="error"):
        ExecutionResult(error=RuntimeError("x"))  # type: ignore[arg-type]


def test_validate_assignment() -> None:
    r = ExecutionResult()
    r.skipped = True
    with pytest.raises(ValueError, match="skipped"):
        r.skipped = "nope"  # type: ignore[assignment]
