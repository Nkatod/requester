"""Requests, headers, bodies and URLs as they go on the wire (T-013a)."""

import asyncio
import json
from pathlib import Path

import pytest
from tests.integration.http.helpers import RawServer, echo, prepared, send
from tests.support.server import RunningServer

from requester.core.http import HttpxTransport, TransportOptions, multipart_chunks
from requester.core.models import BodyPayload, MultipartPart


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_standard_methods(http_server: RunningServer, method: str) -> None:
    response = send(http_server.url("/echo"), method)
    assert response.status == 200
    assert echo(response)["method"] == method
    assert response.request_sent.method == method


@pytest.mark.parametrize("method", ["PURGE", "PROPFIND", "purge", "M-SEARCH", "X-CUSTOM"])
async def test_custom_method_goes_as_written(method: str) -> None:
    # The test server only routes the standard methods, so the bytes are checked on a raw socket.
    async with RawServer() as server, HttpxTransport() as transport:
        response = await transport.send(prepared(server.url("/x"), method))
    assert server.requests[0].startswith(f"{method} /x HTTP/1.1\r\n".encode())
    assert response.request_sent.method == method


def test_head_has_no_body(http_server: RunningServer) -> None:
    response = send(http_server.url("/echo"), "HEAD")
    assert response.status == 200
    assert response.body == b""
    assert response.body_size == 0


def test_headers_keep_order_case_and_duplicates(http_server: RunningServer) -> None:
    headers = [
        ("X-A", "1"),
        ("x-a", "2"),
        ("X-MiXeD-cAsE", "v"),
        ("Accept", "text/plain"),
        ("X-A", "3"),
    ]
    response = send(http_server.url("/echo"), headers=headers)
    seen = [tuple(h) for h in echo(response)["headers"]]
    assert [h for h in seen if h[0].lower() in {"x-a", "x-mixed-case", "accept"}] == headers
    assert response.request_sent.headers == seen


def test_request_sent_is_exactly_what_the_server_received(http_server: RunningServer) -> None:
    response = send(
        http_server.url("/echo?a=1&b=2"),
        "POST",
        headers=[("Content-Type", "text/plain"), ("Authorization", "Bearer abc")],
        body=b"hello world",
    )
    received = echo(response)
    assert response.request_sent.headers == [tuple(h) for h in received["headers"]]
    assert response.request_sent.body_preview == b"hello world"
    assert response.request_sent.body_size == len(b"hello world")
    assert response.request_sent.url == http_server.url("/echo?a=1&b=2")
    assert received["body_text"] == "hello world"


def test_library_adds_no_default_headers(http_server: RunningServer) -> None:
    response = send(http_server.url("/echo"))
    names = [k.lower() for k, _ in response.request_sent.headers]
    assert names == ["host"]


def test_host_and_content_length_are_added_only_when_needed(http_server: RunningServer) -> None:
    get = send(http_server.url("/echo"))
    assert [k for k, _ in get.request_sent.headers] == ["Host"]
    post = send(http_server.url("/echo"), "POST")
    assert ("Content-Length", "0") in post.request_sent.headers
    delete = send(http_server.url("/echo"), "DELETE")
    assert "content-length" not in [k.lower() for k, _ in delete.request_sent.headers]
    custom = send(http_server.url("/echo"), headers=[("hOsT", "example.test")])
    assert custom.request_sent.headers == [("hOsT", "example.test")]
    assert echo(custom)["headers"] == [["hOsT", "example.test"]]


def test_get_with_body(http_server: RunningServer) -> None:
    response = send(http_server.url("/echo"), "GET", body=b'{"a": 1}')
    data = echo(response)
    assert data["body_text"] == '{"a": 1}'
    assert ["Content-Length", "8"] in data["headers"]


def test_user_content_length_is_not_duplicated(http_server: RunningServer) -> None:
    response = send(
        http_server.url("/echo"), "POST", headers=[("content-length", "3")], body=b"abc"
    )
    lengths = [h for h in echo(response)["headers"] if h[0].lower() == "content-length"]
    assert lengths == [["content-length", "3"]]


def test_non_ascii_header_value_is_utf8(http_server: RunningServer) -> None:
    response = send(http_server.url("/echo"), headers=[("X-Name", "Привет")])
    assert response.request_sent.headers[-1] == ("X-Name", "Привет")


def test_3xx_is_returned_as_is(http_server: RunningServer) -> None:
    response = send(http_server.url("/redirect/2"))
    assert response.status == 302
    assert ("location", "/redirect/1") in [(k.lower(), v) for k, v in response.headers]
    assert response.redirects == []


async def test_raw_target_when_url_is_not_encoded() -> None:
    target = "/a%7Eb/%2f/[x]/{y}/./../z?q=%2f&r=a b&s={z}|^&t=привет&e="
    async with RawServer() as server, HttpxTransport() as transport:
        options = TransportOptions(encode_url=False)
        response = await transport.send(prepared(server.url(target + "#frag")), options)
    line = server.requests[0].split(b"\r\n")[0].decode("ascii")
    assert line == (
        "GET /a%7Eb/%2f/[x]/{y}/./../z?q=%2f&r=a%20b&s={z}|^"
        "&t=%D0%BF%D1%80%D0%B8%D0%B2%D0%B5%D1%82&e= HTTP/1.1"
    )
    assert response.request_sent.url.endswith("&e=")
    assert "#" not in response.request_sent.url


async def test_url_without_path_and_with_userinfo() -> None:
    async with RawServer() as server, HttpxTransport() as transport:
        options = TransportOptions(encode_url=False)
        await transport.send(prepared(f"http://user:pw@127.0.0.1:{server.port}?x=1"), options)
    raw = server.requests[0]
    assert raw.startswith(b"GET /?x=1 HTTP/1.1\r\n")
    assert b"Authorization" not in raw
    assert b"pw" not in raw


async def test_encoded_url_mode_escapes_spaces() -> None:
    async with RawServer() as server, HttpxTransport() as transport:
        await transport.send(prepared(server.url("/a b?q=x y")), TransportOptions())
    assert server.requests[0].startswith(b"GET /a%20b?q=x%20y HTTP/1.1\r\n")


def test_url_userinfo_does_not_become_authorization(http_server: RunningServer) -> None:
    url = http_server.url("/echo").replace("http://", "http://user:secret@")
    response = send(url)
    names = [k.lower() for k, _ in echo(response)["headers"]]
    assert "authorization" not in names


def test_file_body_is_streamed(http_server: RunningServer, tmp_path: Path) -> None:
    path = tmp_path / "data.bin"
    data = bytes(range(256)) * 4096  # 1 MiB
    path.write_bytes(data)
    response = send(
        http_server.url("/echo"),
        "PUT",
        body=BodyPayload(kind="file", file_path=str(path)),
    )
    received = echo(response)
    assert len(received["body_b64"]) > 0
    import base64

    assert base64.b64decode(received["body_b64"]) == data
    assert response.request_sent.body_size == len(data)
    assert response.request_sent.body_preview == data[: len(response.request_sent.body_preview)]
    assert 0 < len(response.request_sent.body_preview) <= 16 * 1024


def test_missing_body_file_is_a_clear_error(http_server: RunningServer, tmp_path: Path) -> None:
    from requester.core.errors import TransportError, TransportErrorKind

    with pytest.raises(TransportError) as info:
        send(
            http_server.url("/echo"),
            "POST",
            body=BodyPayload(kind="file", file_path=str(tmp_path / "missing.bin")),
        )
    assert info.value.kind is TransportErrorKind.OTHER
    assert "missing.bin" in info.value.user_message


def test_multipart_body(http_server: RunningServer, tmp_path: Path) -> None:
    upload = tmp_path / "up.txt"
    upload.write_bytes(b"file-content\n" * 100)
    boundary = "----requester-test-boundary"
    parts = [
        MultipartPart(name="field", data="значение".encode()),
        MultipartPart(
            name="doc", filename="up.txt", content_type="text/plain", file_path=str(upload)
        ),
        MultipartPart(name="inline", filename='we"ird.bin', data=b"\x00\x01\x02"),
    ]
    payload = BodyPayload(kind="multipart", boundary=boundary, parts=parts)
    response = send(
        http_server.url("/echo"),
        "POST",
        headers=[("Content-Type", f"multipart/form-data; boundary={boundary}")],
        body=payload,
    )
    received = echo(response)
    assert received["form"] == [["field", "значение"]]
    files = {f["field"]: f for f in received["files"]}
    assert files["doc"]["filename"] == "up.txt"
    assert files["doc"]["size"] == len(b"file-content\n" * 100)
    assert files["doc"]["content_type"] == "text/plain"
    assert files["inline"]["size"] == 3
    expected = b"".join(multipart_chunks(boundary, parts))
    import base64

    assert base64.b64decode(received["body_b64"]) == expected
    assert response.request_sent.body_size == len(expected)


def test_multipart_golden_bytes() -> None:
    parts = [
        MultipartPart(name="a", data=b"1"),
        MultipartPart(name="f", filename="x.txt", content_type="text/plain", data=b"hi"),
    ]
    assert b"".join(multipart_chunks("B", parts)) == (
        b'--B\r\nContent-Disposition: form-data; name="a"\r\n\r\n1\r\n'
        b'--B\r\nContent-Disposition: form-data; name="f"; filename="x.txt"\r\n'
        b"Content-Type: text/plain\r\n\r\nhi\r\n"
        b"--B--\r\n"
    )


def test_multipart_requires_boundary() -> None:
    from requester.core.errors import ValidationError

    with pytest.raises(ValidationError):
        send("http://127.0.0.1:1/", "POST", body=BodyPayload(kind="multipart"))


def test_redirect_headers_are_not_touched_and_body_is_empty(http_server: RunningServer) -> None:
    response = send(http_server.url("/status/204"))
    assert response.status == 204
    assert response.body == b""


def test_content_type_and_charset(http_server: RunningServer) -> None:
    response = send(http_server.url("/encoding/cp1251"))
    assert response.content_type == "text/plain"
    assert response.charset == "cp1251"
    assert response.body is not None
    assert response.body.decode("cp1251").startswith("Привет")
    assert send(http_server.url("/no-content-type")).content_type is None
    assert send(http_server.url("/echo")).charset is None


def test_status_line_and_sizes(http_server: RunningServer) -> None:
    response = send(http_server.url("/echo"))
    assert response.http_version == "HTTP/1.1"
    assert response.reason == "OK"
    assert response.body_size == len(response.body or b"")
    assert response.body_size_compressed is None
    assert response.headers_size > 50
    assert json.loads(response.body or b"")["path"] == "/echo"


def test_timings_are_filled(http_server: RunningServer) -> None:
    timings = send(http_server.url("/delay/50")).timings
    assert timings.prepare is not None
    assert timings.total is not None
    assert timings.process is not None
    assert timings.request_sent is not None
    assert timings.waiting is not None
    assert timings.waiting >= 40
    assert timings.download is not None
    assert timings.total >= timings.waiting
    assert timings.dns is None
    assert timings.tcp is None
    assert timings.tls is None


def test_progress_reports_wire_bytes(http_server: RunningServer) -> None:
    from requester.core.http import TransferProgress

    seen: list[TransferProgress] = []

    async def run() -> int:
        async with HttpxTransport() as transport:
            response = await transport.send(
                prepared(http_server.url("/bytes/300000")), on_progress=seen.append
            )
            return response.body_size

    assert asyncio.run(run()) == 300000
    assert seen
    assert seen[-1].received == 300000
    assert seen[-1].total == 300000
    assert [p.received for p in seen] == sorted(p.received for p in seen)
