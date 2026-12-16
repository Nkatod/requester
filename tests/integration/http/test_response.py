"""Response handling: decompression, sizes, headers, limits, HTTP versions (T-013a)."""

import asyncio
import gzip
import json
import zlib

import pytest
from tests.integration.http.helpers import RawServer, prepared, send
from tests.support.server import RunningServer

from requester.core.errors import TransportError, TransportErrorKind
from requester.core.http import HttpxTransport, TransportOptions

CODINGS = [
    ("/gzip", "gzip"),
    ("/deflate", "deflate"),
    ("/brotli", "br"),
    ("/zstd", "zstd"),
]


@pytest.mark.parametrize(("path", "coding"), CODINGS)
def test_decompression(http_server: RunningServer, path: str, coding: str) -> None:
    response = send(http_server.url(path))
    assert response.status == 200
    assert response.body is not None
    assert json.loads(response.body) == {"encoding": coding, "compressed": True, "method": "GET"}
    assert dict((k.lower(), v) for k, v in response.headers)["content-encoding"] == coding
    # sizes: the wire size is the Content-Length of the compressed payload
    wire = int(dict((k.lower(), v) for k, v in response.headers)["content-length"])
    assert response.body_size_compressed == wire
    assert response.body_size == len(response.body)
    assert response.body_size > 0
    assert response.body_size_compressed > 0
    assert response.body_size != response.body_size_compressed


def test_decompression_over_https(https_server: RunningServer) -> None:
    response = send(https_server.url("/gzip"), options=TransportOptions(verify_ssl=False))
    assert response.body is not None
    assert json.loads(response.body)["encoding"] == "gzip"


async def test_chunked_gzip_reports_payload_size_without_chunk_framing() -> None:
    payload = gzip.compress(b"A" * 100_000)
    reply = (
        b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nTransfer-Encoding: chunked\r\n\r\n"
        + f"{len(payload):x}\r\n".encode()
        + payload
        + b"\r\n0\r\n\r\n"
    )
    async with RawServer(responder=lambda raw: reply) as server, HttpxTransport() as transport:
        response = await transport.send(prepared(server.url()))
    assert response.body == b"A" * 100_000
    assert response.body_size == 100_000
    assert response.body_size_compressed == len(payload)


async def test_stacked_codings_are_undone_in_order() -> None:
    body = zlib.compress(gzip.compress(b"layered"))
    reply = (
        b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip, deflate\r\n"
        + f"Content-Length: {len(body)}\r\n\r\n".encode()
        + body
    )
    async with RawServer(responder=lambda raw: reply) as server, HttpxTransport() as transport:
        response = await transport.send(prepared(server.url()))
    assert response.body == b"layered"


def test_identity_response_has_no_compressed_size(http_server: RunningServer) -> None:
    response = send(http_server.url("/stream-bytes/5000"))
    assert response.body_size == 5000
    assert response.body_size_compressed is None


def test_broken_gzip_is_a_protocol_error(http_server: RunningServer) -> None:
    async def run() -> None:
        reply = b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 5\r\n\r\nnotgz"
        async with RawServer(responder=lambda raw: reply) as server, HttpxTransport() as transport:
            await transport.send(prepared(server.url()))

    with pytest.raises(TransportError) as info:
        asyncio.run(run())
    assert info.value.kind is TransportErrorKind.PROTOCOL
    assert "decompress" in info.value.user_message


def test_duplicate_headers_keep_order(http_server: RunningServer) -> None:
    response = send(http_server.url("/headers-multi"))
    pairs = [(k.lower(), v) for k, v in response.headers]
    assert [v for k, v in pairs if k == "set-cookie"] == [
        "a=1; Path=/",
        "b=2; Path=/",
        "c=3; Path=/",
    ]
    assert [v for k, v in pairs if k == "link"] == ['</next>; rel="next"', '</last>; rel="last"']
    assert [v for k, v in pairs if k == "x-dup"] == ["first", "second"]
    # order between different names is the order on the wire
    order = [k for k, _ in pairs if k in {"set-cookie", "link", "x-dup"}]
    assert order == ["set-cookie"] * 3 + ["link"] * 2 + ["x-dup"] * 2


def test_header_name_case_is_kept(http_server: RunningServer) -> None:
    response = send(http_server.url("/headers-case"))
    names = [k for k, _ in response.headers]
    assert "X-Mixed-Case" in names
    assert "x-LOWER-and-UPPER" in names
    assert "ETag" in names


async def test_interleaved_duplicates_keep_their_interleaving() -> None:
    reply = (
        b"HTTP/1.1 200 OK\r\nX-Dup: 1\r\nSet-Cookie: a=1\r\nx-dup: 2\r\nSET-COOKIE: b=2\r\n"
        b"Content-Length: 0\r\n\r\n"
    )
    async with RawServer(responder=lambda raw: reply) as server, HttpxTransport() as transport:
        response = await transport.send(prepared(server.url()))
    assert response.headers[:4] == [
        ("X-Dup", "1"),
        ("Set-Cookie", "a=1"),
        ("x-dup", "2"),
        ("SET-COOKIE", "b=2"),
    ]


def test_max_response_size_by_content_length(http_server: RunningServer) -> None:
    with pytest.raises(TransportError) as info:
        send(http_server.url("/bytes/200000"), options=TransportOptions(max_response_size=100_000))
    assert info.value.kind is TransportErrorKind.TOO_LARGE
    assert "larger" in info.value.user_message


def test_max_response_size_while_streaming(http_server: RunningServer) -> None:
    with pytest.raises(TransportError) as info:
        send(
            http_server.url("/stream-bytes/200000"),
            options=TransportOptions(max_response_size=100_000),
        )
    assert info.value.kind is TransportErrorKind.TOO_LARGE


def test_max_response_size_counts_decompressed_bytes() -> None:
    bomb = gzip.compress(b"\0" * 5_000_000)
    assert len(bomb) < 20_000

    async def run() -> None:
        reply = (
            b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\n"
            + f"Content-Length: {len(bomb)}\r\n\r\n".encode()
            + bomb
        )
        async with RawServer(responder=lambda raw: reply) as server, HttpxTransport() as transport:
            await transport.send(
                prepared(server.url()), TransportOptions(max_response_size=1_000_000)
            )

    with pytest.raises(TransportError) as info:
        asyncio.run(run())
    assert info.value.kind is TransportErrorKind.TOO_LARGE


def test_response_at_the_limit_is_accepted(http_server: RunningServer) -> None:
    response = send(
        http_server.url("/bytes/1000"), options=TransportOptions(max_response_size=1000)
    )
    assert response.body_size == 1000


@pytest.mark.http2
def test_http2_is_negotiated_by_default(http2_server: RunningServer) -> None:
    response = send(http2_server.url("/echo"), options=TransportOptions(verify_ssl=False))
    assert response.http_version == "HTTP/2"
    assert response.status == 200
    assert response.request_sent.method == "GET"
    assert all(k == k.lower() for k, _ in response.request_sent.headers)
    assert "host" not in [k for k, _ in response.request_sent.headers]


@pytest.mark.http2
def test_http1_can_be_forced(http2_server: RunningServer) -> None:
    options = TransportOptions(verify_ssl=False, http_version="http1")
    assert send(http2_server.url("/echo"), options=options).http_version == "HTTP/1.1"


def test_http2_is_not_used_on_plain_http(http_server: RunningServer) -> None:
    assert send(http_server.url("/echo")).http_version == "HTTP/1.1"
