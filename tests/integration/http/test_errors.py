"""Every failure becomes a TransportError of the right kind with a readable message (T-013a)."""

import asyncio
import logging
import socket
import ssl
import time
import traceback
from collections.abc import Callable

import httpcore2
import pytest
from tests.integration.http.helpers import RawServer, prepared, send
from tests.support.server import RunningServer

from requester.core.errors import TransportError, TransportErrorKind
from requester.core.http import HttpxTransport, TransportOptions, map_exception

SECRET = "s3cr3t-token-value"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def assert_clean(error: TransportError) -> None:
    for text in (str(error), error.user_message, error.details, repr(error)):
        assert SECRET not in text


def test_dns_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> list[object]:
        raise socket.gaierror(11001, "getaddrinfo failed")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(TransportError) as info:
        send("http://no-such-host.example.test:8080/x", headers=[("Authorization", SECRET)])
    error = info.value
    assert error.kind is TransportErrorKind.DNS
    assert "no-such-host.example.test" in error.user_message
    assert "gaierror" in error.details
    assert_clean(error)


def test_connection_refused() -> None:
    port = free_port()
    with pytest.raises(TransportError) as info:
        send(f"http://127.0.0.1:{port}/", headers=[("Authorization", SECRET)])
    error = info.value
    assert error.kind is TransportErrorKind.CONNECT
    assert f"127.0.0.1:{port}" in error.user_message
    assert "refused" in error.user_message
    assert_clean(error)


def test_total_timeout(slow_server: RunningServer) -> None:
    started = time.perf_counter()
    with pytest.raises(TransportError) as info:
        send(slow_server.url("/delay/3000"), options=TransportOptions(timeout_ms=300))
    assert time.perf_counter() - started < 2.0
    assert info.value.kind is TransportErrorKind.TIMEOUT
    assert "300 ms" in info.value.user_message


def test_total_timeout_covers_the_body(slow_server: RunningServer) -> None:
    started = time.perf_counter()
    with pytest.raises(TransportError) as info:
        send(
            slow_server.url("/drip?duration=3&numbytes=30"),
            options=TransportOptions(timeout_ms=400),
        )
    assert time.perf_counter() - started < 2.0
    assert info.value.kind is TransportErrorKind.TIMEOUT


def test_read_timeout_is_silence_not_total_time(slow_server: RunningServer) -> None:
    options = TransportOptions(read_timeout_ms=300)
    with pytest.raises(TransportError) as info:
        send(slow_server.url("/delay/2000"), options=options)
    assert info.value.kind is TransportErrorKind.TIMEOUT
    # a slow but steady stream is fine: bytes keep arriving more often than every 300 ms
    response = send(slow_server.url("/drip?duration=1&numbytes=10"), options=options)
    assert response.body_size == 10


class _HangingBackend(httpcore2.AnyIOBackend):
    """Network backend whose connect never finishes; records the timeout it was given."""

    timeouts: list[float | None]

    def __init__(self) -> None:
        super().__init__()
        self.timeouts = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore2 backend signature
        **kwargs: object,
    ):  # type: ignore[no-untyped-def, override]
        self.timeouts.append(timeout)
        await asyncio.sleep(timeout if timeout is not None else 3600)
        raise httpcore2.ConnectTimeout("connect timed out")


def test_connect_timeout_is_passed_to_the_network_backend() -> None:
    backend = _HangingBackend()

    async def run() -> None:
        async with HttpxTransport(network_backend=lambda: backend) as transport:
            await transport.send(
                prepared("http://127.0.0.1:9/"), TransportOptions(connect_timeout_ms=250)
            )

    with pytest.raises(TransportError) as info:
        asyncio.run(run())
    assert backend.timeouts == [0.25]
    assert info.value.kind is TransportErrorKind.TIMEOUT
    assert "127.0.0.1:9" in info.value.user_message


def test_total_timeout_while_connecting() -> None:
    backend = _HangingBackend()

    async def run() -> None:
        async with HttpxTransport(network_backend=lambda: backend) as transport:
            await transport.send(prepared("http://127.0.0.1:9/"), TransportOptions(timeout_ms=200))

    started = time.perf_counter()
    with pytest.raises(TransportError) as info:
        asyncio.run(run())
    assert time.perf_counter() - started < 2.0
    assert info.value.kind is TransportErrorKind.TIMEOUT


def test_untrusted_certificate(https_server: RunningServer) -> None:
    with pytest.raises(TransportError) as info:
        send(https_server.url("/echo"), headers=[("Authorization", SECRET)])
    error = info.value
    assert error.kind is TransportErrorKind.TLS
    assert "certificate" in error.user_message.lower()
    assert "verification" in error.user_message.lower()
    assert_clean(error)


def test_certificate_verification_can_be_turned_off(https_server: RunningServer) -> None:
    response = send(https_server.url("/echo"), options=TransportOptions(verify_ssl=False))
    assert response.status == 200
    assert response.request_sent.url == https_server.url("/echo")


def test_tls_to_a_plain_http_port(http_server: RunningServer) -> None:
    with pytest.raises(TransportError) as info:
        send(
            f"https://127.0.0.1:{http_server.port}/",
            options=TransportOptions(verify_ssl=False),
        )
    assert info.value.kind in {TransportErrorKind.TLS, TransportErrorKind.PROTOCOL}


def test_plain_http_to_a_tls_port(https_server: RunningServer) -> None:
    with pytest.raises(TransportError) as info:
        send(f"http://127.0.0.1:{https_server.port}/")
    assert info.value.kind in {TransportErrorKind.PROTOCOL, TransportErrorKind.CONNECT}


def test_server_closes_without_a_response(http_server: RunningServer) -> None:
    with pytest.raises(TransportError) as info:
        send(http_server.url("/close"))
    assert info.value.kind is TransportErrorKind.PROTOCOL
    assert "closed the connection" in info.value.user_message


async def test_connection_dropped_in_the_middle_of_the_body() -> None:
    reply = b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\npartial"

    async def close(writer: asyncio.StreamWriter) -> None:
        writer.close()

    async with (
        RawServer(responder=lambda raw: reply, after=close) as server,
        HttpxTransport() as transport,
    ):
        with pytest.raises(TransportError) as info:
            await transport.send(prepared(server.url()))
    assert info.value.kind is TransportErrorKind.PROTOCOL
    assert "lost before the response was complete" in info.value.user_message


async def test_garbage_instead_of_http() -> None:
    async def close(writer: asyncio.StreamWriter) -> None:
        writer.close()

    async with (
        RawServer(responder=lambda raw: b"NOT HTTP AT ALL\r\n\r\n", after=close) as server,
        HttpxTransport() as transport,
    ):
        with pytest.raises(TransportError) as info:
            await transport.send(prepared(server.url()))
    assert info.value.kind is TransportErrorKind.PROTOCOL


@pytest.mark.parametrize("url", ["ftp://example.com/file", "example.com/path", "http://", "://x"])
def test_unusable_urls(url: str) -> None:
    with pytest.raises(TransportError) as info:
        send(url)
    assert info.value.kind in {TransportErrorKind.OTHER, TransportErrorKind.PROTOCOL}
    assert info.value.user_message


def test_invalid_header_does_not_leak_its_value(http_server: RunningServer) -> None:
    with pytest.raises(TransportError) as info:
        send(http_server.url("/echo"), headers=[("X-Bad", f"{SECRET}\r\nInjected: 1")])
    assert info.value.kind is TransportErrorKind.PROTOCOL
    assert_clean(info.value)


@pytest.mark.parametrize(
    ("make", "kind"),
    [
        (lambda: socket.gaierror(-2, "Name or service not known"), TransportErrorKind.DNS),
        (lambda: TimeoutError("x"), TransportErrorKind.TIMEOUT),
        (lambda: ConnectionRefusedError(10061, "refused"), TransportErrorKind.CONNECT),
        (
            lambda: ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number"),
            TransportErrorKind.TLS,
        ),
    ],
)
def test_mapping_of_wrapped_causes(
    make: Callable[[], BaseException], kind: TransportErrorKind
) -> None:
    import httpx2

    try:
        try:
            raise make()
        except OSError as inner:
            raise httpx2.ConnectError("wrapped") from inner
    except httpx2.ConnectError as outer:
        assert map_exception(outer, host="h", port=1).kind is kind


def test_mapping_looks_into_exception_groups() -> None:
    import httpx2

    group = ExceptionGroup("all attempts failed", [ConnectionRefusedError(10061, "refused")])
    outer = httpx2.ConnectError("All connection attempts failed")
    outer.__cause__ = group
    assert map_exception(outer, host="localhost", port=80).kind is TransportErrorKind.CONNECT


# ------------------------------------------------------------------ review fixes (iteration 1)


def test_read_timeout_over_tls_is_a_timeout_not_a_tls_error(https_server: RunningServer) -> None:
    options = TransportOptions(verify_ssl=False, read_timeout_ms=300)
    with pytest.raises(TransportError) as info:
        send(https_server.url("/delay/3000"), options=options)
    assert info.value.kind is TransportErrorKind.TIMEOUT


def test_total_timeout_over_tls(https_server: RunningServer) -> None:
    options = TransportOptions(verify_ssl=False, timeout_ms=300)
    with pytest.raises(TransportError) as info:
        send(https_server.url("/delay/3000"), options=options)
    assert info.value.kind is TransportErrorKind.TIMEOUT


@pytest.mark.http2
def test_read_timeout_over_http2(http2_server: RunningServer) -> None:
    options = TransportOptions(verify_ssl=False, read_timeout_ms=300)
    with pytest.raises(TransportError) as info:
        send(http2_server.url("/delay/3000"), options=options)
    assert info.value.kind is TransportErrorKind.TIMEOUT


async def test_connect_timeout_during_a_silent_tls_handshake() -> None:
    # a TCP listener that never answers the ClientHello
    async with RawServer(responder=lambda raw: None) as server, HttpxTransport() as transport:
        with pytest.raises(TransportError) as info:
            await transport.send(
                prepared(f"https://127.0.0.1:{server.port}/"),
                TransportOptions(verify_ssl=False, connect_timeout_ms=300),
            )
    assert info.value.kind is TransportErrorKind.TIMEOUT


@pytest.mark.parametrize("port", ["99999", "0", "-1", "65536"])
def test_invalid_port_fails_immediately(port: str) -> None:
    started = time.perf_counter()
    with pytest.raises(TransportError) as info:
        send(f"http://127.0.0.1:{port}/")
    assert time.perf_counter() - started < 1.0
    assert info.value.kind is TransportErrorKind.OTHER
    assert "port" in info.value.user_message


@pytest.mark.parametrize(
    ("method", "headers", "body"),
    [
        ("POST", [("Content-Length", "3")], b"abcdef"),  # too much data
        ("POST", [("Content-Length", "10")], b"abc"),  # too little data
        ("GET", [("Content-Length", "5")], None),  # declared, nothing to send
    ],
)
def test_content_length_mismatch_is_a_protocol_error(
    http_server: RunningServer,
    caplog: pytest.LogCaptureFixture,
    method: str,
    headers: list[tuple[str, str]],
    body: bytes | None,
) -> None:
    with pytest.raises(TransportError) as info:
        send(http_server.url("/echo"), method, headers=headers, body=body)
    assert info.value.kind is TransportErrorKind.PROTOCOL
    assert "Content-Length" in info.value.user_message
    assert not [
        r for r in caplog.records if r.levelno >= logging.WARNING and r.name.startswith("requester")
    ]


def test_unsupported_protocol_is_a_user_error_without_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with pytest.raises(TransportError) as info:
        send("ftp://example.com/file")
    assert info.value.kind is TransportErrorKind.OTHER
    assert "Unsupported protocol" in info.value.user_message
    assert not [
        r for r in caplog.records if r.levelno >= logging.WARNING and r.name.startswith("requester")
    ]


@pytest.mark.parametrize(
    "case",
    [
        {"headers": [("X-Bad", f"{SECRET}\r\nInjected: 1")]},
        {"headers": [("X-Bad\r\n", SECRET)]},
        {"url": f"http://exa mple.com:{SECRET}/"},
    ],
)
def test_traceback_does_not_show_quoted_secrets(
    http_server: RunningServer, case: dict[str, object]
) -> None:
    url = str(case.get("url", http_server.url("/echo")))
    headers = case.get("headers", [])
    assert isinstance(headers, list)
    with pytest.raises(TransportError) as info:
        send(url, headers=headers)
    text = "".join(traceback.format_exception(info.value))
    assert SECRET not in text
    assert SECRET not in "".join(traceback.format_exception(info.value, chain=True))
    assert info.value.__cause__ is None
    assert_clean(info.value)


def test_secrets_stay_out_of_logs_on_http2(
    http2_server: RunningServer, caplog: pytest.LogCaptureFixture
) -> None:
    logging.getLogger().setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    response = send(
        http2_server.url("/echo?token=h2-query-secret"),
        headers=[("X-Api-Key", "h2-header-secret"), ("Authorization", "Bearer h2-bearer-secret")],
        options=TransportOptions(verify_ssl=False),
    )
    assert response.http_version == "HTTP/2"
    for secret in ("h2-query-secret", "h2-header-secret", "h2-bearer-secret"):
        assert secret not in caplog.text


def test_missing_pool_attribute_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx2

    original = httpx2.AsyncHTTPTransport.__init__

    def init_without_backend(
        self: httpx2.AsyncHTTPTransport, *args: object, **kwargs: object
    ) -> None:
        original(self, *args, **kwargs)  # type: ignore[arg-type]
        del self._pool._network_backend  # simulates a renamed httpcore2 attribute

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "__init__", init_without_backend)

    async def run() -> None:
        async with HttpxTransport(network_backend=_HangingBackend) as transport:
            await transport.send(prepared("http://127.0.0.1:9/"), TransportOptions(timeout_ms=3000))

    with pytest.raises(RuntimeError, match="network backend"):
        asyncio.run(run())
