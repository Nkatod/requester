"""Cancellation, connection pools, cookies, logging and options (T-013a)."""

import asyncio
import logging
import ssl
import time
from pathlib import Path

import pytest
from tests.integration.http.helpers import RawServer, echo, prepared, send
from tests.support.fakes import FakeTransport
from tests.support.server import RunningServer

from requester.core.errors import TransportError, TransportErrorKind
from requester.core.http import (
    HttpTransport,
    HttpxTransport,
    RequestCancelled,
    TransportOptions,
)
from requester.core.http.options import ClientCertOption, ProxyOptions
from requester.core.http.tls import build_ssl_context
from requester.core.models import AppSettings, ProxySettings, RequestSettings


async def test_cancel_closes_the_connection_and_marks_the_task_cancelled() -> None:
    async with RawServer(responder=lambda raw: None) as server, HttpxTransport() as transport:
        task = asyncio.create_task(transport.send(prepared(server.url("/hang"))))
        await asyncio.wait_for(server.request_seen.wait(), 5)
        cancelled_at = time.perf_counter()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()
        assert time.perf_counter() - cancelled_at < 0.5
        await asyncio.wait_for(server.disconnected.wait(), 2)
        assert server.disconnects == 1
        # the transport stays usable
        async with RawServer() as other:
            assert (await transport.send(prepared(other.url()))).status == 200


async def test_cancellation_error_is_a_transport_error_of_kind_cancelled() -> None:
    caught: list[TransportError] = []

    async def pipeline(transport: HttpxTransport, url: str) -> None:
        try:
            await transport.send(prepared(url))
        except TransportError as exc:
            caught.append(exc)
            raise

    async with RawServer(responder=lambda raw: None) as server, HttpxTransport() as transport:
        task = asyncio.create_task(pipeline(transport, server.url()))
        await asyncio.wait_for(server.request_seen.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert len(caught) == 1
    assert isinstance(caught[0], RequestCancelled)
    assert caught[0].kind is TransportErrorKind.CANCELLED
    assert caught[0].user_message == "Request cancelled"


async def test_cancel_while_downloading(slow_server: RunningServer) -> None:
    async with HttpxTransport() as transport:
        task = asyncio.create_task(
            transport.send(prepared(slow_server.url("/drip?duration=10&numbytes=100")))
        )
        await asyncio.sleep(0.4)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (await transport.send(prepared(slow_server.url("/echo")))).status == 200


async def test_cancel_before_a_connection_exists() -> None:
    async with HttpxTransport() as transport:
        task = asyncio.create_task(transport.send(prepared("http://127.0.0.1:9/")))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def test_keep_alive_reuses_the_connection() -> None:
    async with RawServer() as server, HttpxTransport() as transport:
        for _ in range(3):
            assert (await transport.send(prepared(server.url()))).status == 200
        assert server.connections == 1
        # timeouts and size limits are per request: same pool
        await transport.send(prepared(server.url()), TransportOptions(timeout_ms=5000))
        await transport.send(prepared(server.url()), TransportOptions(max_response_size=100))
        assert server.connections == 1
        assert transport.pool_count == 1


async def test_different_connection_options_get_different_pools(
    https_server: RunningServer,
) -> None:
    async with HttpxTransport() as transport:
        await transport.send(
            prepared(https_server.url("/echo")), TransportOptions(verify_ssl=False)
        )
        with pytest.raises(TransportError):
            await transport.send(prepared(https_server.url("/echo")), TransportOptions())
        assert transport.pool_count == 2


async def test_close_is_final_and_idempotent() -> None:
    transport = HttpxTransport()
    async with RawServer() as server:
        await transport.send(prepared(server.url()))
        await transport.close()
        await transport.close()
        with pytest.raises(TransportError):
            await transport.send(prepared(server.url()))


def test_library_cookie_jar_is_off(http_server: RunningServer) -> None:
    async def run() -> tuple[int, dict[str, str], int]:
        async with HttpxTransport() as transport:
            first = await transport.send(prepared(http_server.url("/cookies/set?sid=abc")))
            second = await transport.send(prepared(http_server.url("/cookies")))
            jar_size = sum(len(c.cookies.jar) for c in transport._clients.values())
            assert second.body is not None
            import json

            return first.status, json.loads(second.body)["cookies"], jar_size

    status, cookies, jar_size = asyncio.run(run())
    assert status == 302
    assert cookies == {}
    assert jar_size == 0


def test_set_cookie_headers_are_returned_untouched(http_server: RunningServer) -> None:
    response = send(http_server.url("/cookies/set?sid=abc"))
    values = [v for k, v in response.headers if k.lower() == "set-cookie"]
    assert len(values) == 1
    assert values[0].startswith("sid=abc")
    assert response.cookies == []  # parsing Set-Cookie is core.cookies' job (T-016)


def test_explicit_cookie_header_is_sent_as_is(http_server: RunningServer) -> None:
    response = send(http_server.url("/cookies"), headers=[("Cookie", "a=1; b=2")])
    assert response.body is not None
    assert b'"a":"1"' in response.body.replace(b" ", b"")


@pytest.mark.parametrize("verify", [True, False])
def test_keylog_file_is_never_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, verify: bool
) -> None:
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "keys.log"))
    # sanity: the standard factory would pick the variable up
    assert ssl.create_default_context().keylog_filename == str(tmp_path / "keys.log")
    context = build_ssl_context(TransportOptions(verify_ssl=verify))
    assert context.keylog_filename is None
    assert (context.verify_mode == ssl.CERT_REQUIRED) is verify
    assert context.check_hostname is verify


def test_secrets_stay_out_of_logs(
    http_server: RunningServer, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    secrets = ["Bearer top-secret-bearer", "sid=secret-cookie", "query-secret-123"]
    response = send(
        http_server.url("/echo?token=query-secret-123&x=1"),
        "POST",
        headers=[("Authorization", secrets[0]), ("Cookie", secrets[1])],
        body=b"body-secret-456",
    )
    assert response.status == 200
    text = caplog.text
    assert "/echo" in text  # the transport itself logs at DEBUG
    for secret in (*secrets, "body-secret-456"):
        assert secret not in text


def test_secrets_stay_out_of_logs_on_failure(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(TransportError):
        send(
            "http://127.0.0.1:9/?access_token=zzz-secret",
            headers=[("Authorization", "Bearer failing-secret")],
            options=TransportOptions(timeout_ms=3000),
        )
    assert "failing-secret" not in caplog.text
    assert "zzz-secret" not in caplog.text


def test_library_loggers_are_pinned_to_warning() -> None:
    assert logging.getLogger("httpx2").level == logging.WARNING
    assert logging.getLogger("httpcore2").level == logging.WARNING


def test_options_repr_hides_secrets() -> None:
    options = TransportOptions(
        client_certs=(ClientCertOption("h", crt_path="c.pem", passphrase="pass-secret"),),
        proxy=ProxyOptions("http://p:3128", "user", "proxy-secret"),
    )
    text = repr(options)
    assert "pass-secret" not in text
    assert "proxy-secret" not in text


def test_options_from_settings_merge() -> None:
    app = AppSettings()
    app.general.request_timeout_ms = 3000
    app.general.verify_ssl = False
    app.general.max_response_size_mb = 2
    app.general.follow_redirects = True
    app.proxy = ProxySettings(custom_enabled=True, custom_host="proxy.local", custom_port=3128)

    inherited = TransportOptions.from_settings(app)
    assert inherited.timeout_ms == 3000
    assert inherited.verify_ssl is False
    assert inherited.max_response_size == 2 * 1024 * 1024
    assert inherited.follow_redirects is True
    assert inherited.proxy is not None
    assert inherited.proxy.url == "http://proxy.local:3128"

    overridden = TransportOptions.from_settings(
        app,
        RequestSettings(
            timeout_ms=0,
            verify_ssl=True,
            follow_redirects=False,
            encode_url=False,
            http_version="http1",
        ),
    )
    assert overridden.timeout_ms == 0
    assert overridden.verify_ssl is True
    assert overridden.follow_redirects is False
    assert overridden.encode_url is False
    assert overridden.http_version == "http1"


def test_connection_key_ignores_per_request_options() -> None:
    base = TransportOptions()
    assert (
        base.connection_key()
        == TransportOptions(timeout_ms=10, max_response_size=5).connection_key()
    )
    assert base.connection_key() != TransportOptions(verify_ssl=False).connection_key()
    assert base.connection_key() != TransportOptions(http_version="http1").connection_key()
    assert hash(base.connection_key()) is not None


def test_fake_transport_follows_the_protocol() -> None:
    assert isinstance(FakeTransport(), HttpTransport)
    assert isinstance(HttpxTransport(), HttpTransport)


def test_echo_of_a_second_request_is_independent(http_server: RunningServer) -> None:
    async def run() -> list[str]:
        async with HttpxTransport() as transport:
            out = []
            for name in ("one", "two"):
                response = await transport.send(
                    prepared(http_server.url("/echo"), headers=[("X-Name", name)])
                )
                out.append(dict(echo(response)["headers"])["X-Name"])
            return out

    assert asyncio.run(run()) == ["one", "two"]
