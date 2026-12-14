"""Minimal asyncio HTTP forward proxy for tests: plain HTTP forwarding and ``CONNECT`` tunnels.

Optional Basic authentication (``Proxy-Authorization``); requests that fail it get ``407``.
Counters (``request_count``, ``connect_count``, ``log``) let tests assert that traffic really
went through the proxy. Listens on 127.0.0.1 only.
"""

import asyncio
import base64
import contextlib
import hmac
import threading
from dataclasses import dataclass, field
from urllib.parse import urlsplit

HEADER_LIMIT = 64 * 1024
CONNECT_TIMEOUT = 10.0


@dataclass(slots=True, frozen=True)
class ProxiedRequest:
    """One request seen by the proxy."""

    method: str
    target: str


@dataclass(slots=True)
class ProxyServer:
    """Handle of a running proxy."""

    host: str
    port: int
    username: str | None = None
    password: str | None = None
    log: list[ProxiedRequest] = field(default_factory=list)
    auth_failures: int = 0
    _loop: asyncio.AbstractEventLoop | None = None
    _stop_event: asyncio.Event | None = None
    _thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        """Proxy URL without credentials, e.g. ``http://127.0.0.1:3128``."""
        return f"http://{self.host}:{self.port}"

    @property
    def url_with_auth(self) -> str:
        """Proxy URL with ``user:password@`` when authentication is enabled."""
        if self.username is None:
            return self.url
        return f"http://{self.username}:{self.password}@{self.host}:{self.port}"

    @property
    def request_count(self) -> int:
        """Number of successfully authorised requests (plain HTTP and CONNECT)."""
        return len(self.log)

    @property
    def connect_count(self) -> int:
        """Number of ``CONNECT`` tunnels opened."""
        return sum(1 for item in self.log if item.method == "CONNECT")

    def reset(self) -> None:
        """Clear counters and the request log."""
        self.log.clear()
        self.auth_failures = 0

    def stop(self) -> None:
        """Stop the proxy and join its thread."""
        if self._loop is not None and self._stop_event is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread is not None:
            self._thread.join(timeout=10)


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError, OSError:
        pass
    finally:
        with contextlib.suppress(ConnectionError, OSError, RuntimeError):
            if writer.can_write_eof():
                writer.write_eof()


async def _read_head(reader: asyncio.StreamReader) -> tuple[str, list[tuple[str, str]]] | None:
    try:
        raw = await reader.readuntil(b"\r\n\r\n")
    except asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError:
        return None
    lines = raw.decode("latin-1").split("\r\n")
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        if not line:
            continue
        name, _, value = line.partition(":")
        headers.append((name.strip(), value.strip()))
    return lines[0], headers


def _authorised(proxy: ProxyServer, headers: list[tuple[str, str]]) -> bool:
    if proxy.username is None:
        return True
    for name, value in headers:
        if name.lower() == "proxy-authorization":
            scheme, _, token = value.partition(" ")
            if scheme.lower() != "basic":
                return False
            expected = base64.b64encode(f"{proxy.username}:{proxy.password}".encode()).decode()
            return hmac.compare_digest(token.strip(), expected)
    return False


async def _respond(writer: asyncio.StreamWriter, status_line: str, *headers: str) -> None:
    head = "\r\n".join([f"HTTP/1.1 {status_line}", *headers, "Content-Length: 0", ""]) + "\r\n"
    writer.write(head.encode("latin-1"))
    await writer.drain()


async def _handle(
    proxy: ProxyServer, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    upstream_writer: asyncio.StreamWriter | None = None
    try:
        head = await _read_head(reader)
        if head is None:
            return
        request_line, headers = head
        method, _, rest = request_line.partition(" ")
        target = rest.rpartition(" ")[0]
        if not _authorised(proxy, headers):
            proxy.auth_failures += 1
            await _respond(
                writer,
                "407 Proxy Authentication Required",
                'Proxy-Authenticate: Basic realm="requester-proxy"',
                "Connection: close",
            )
            return
        proxy.log.append(ProxiedRequest(method, target))

        if method == "CONNECT":
            host, _, port_text = target.rpartition(":")
            try:
                upstream_reader, upstream_writer = await asyncio.wait_for(
                    asyncio.open_connection(host.strip("[]"), int(port_text)), CONNECT_TIMEOUT
                )
            except OSError, ValueError, TimeoutError:
                await _respond(writer, "502 Bad Gateway", "Connection: close")
                return
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            await asyncio.gather(_pipe(reader, upstream_writer), _pipe(upstream_reader, writer))
            return

        parts = urlsplit(target)
        if not parts.hostname:
            await _respond(writer, "400 Bad Request", "Connection: close")
            return
        try:
            upstream_reader, upstream_writer = await asyncio.wait_for(
                asyncio.open_connection(parts.hostname, parts.port or 80), CONNECT_TIMEOUT
            )
        except OSError, TimeoutError:
            await _respond(writer, "502 Bad Gateway", "Connection: close")
            return
        origin_target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        forwarded = [f"{method} {origin_target} HTTP/1.1"]
        for name, value in headers:
            if name.lower() in ("proxy-authorization", "proxy-connection", "connection"):
                continue
            forwarded.append(f"{name}: {value}")
        forwarded.append("Connection: close")
        upstream_writer.write(("\r\n".join(forwarded) + "\r\n\r\n").encode("latin-1"))
        await upstream_writer.drain()
        body_task = asyncio.create_task(_pipe(reader, upstream_writer))
        try:
            await _pipe(upstream_reader, writer)
        finally:
            body_task.cancel()
    except ConnectionError, OSError, asyncio.CancelledError:
        pass
    finally:
        for w in (upstream_writer, writer):
            if w is not None:
                with contextlib.suppress(ConnectionError, OSError, RuntimeError):
                    w.close()


def start_proxy(username: str | None = None, password: str | None = None) -> ProxyServer:
    """Start a proxy on a free port in a background thread (Basic auth if ``username`` given)."""
    proxy = ProxyServer(host="127.0.0.1", port=0, username=username, password=password)
    ready = threading.Event()
    failure: list[BaseException] = []

    def run() -> None:
        async def main() -> None:
            proxy._loop = asyncio.get_running_loop()
            proxy._stop_event = asyncio.Event()
            try:
                server = await asyncio.start_server(
                    lambda r, w: _handle(proxy, r, w), "127.0.0.1", 0
                )
            except OSError as exc:
                failure.append(exc)
                ready.set()
                return
            proxy.port = server.sockets[0].getsockname()[1]
            ready.set()
            await proxy._stop_event.wait()
            server.close()
            server.close_clients()

        asyncio.run(main())

    thread = threading.Thread(target=run, name="test-proxy", daemon=True)
    proxy._thread = thread
    thread.start()
    if not ready.wait(10) or failure:
        raise RuntimeError(f"test proxy failed to start: {failure}")
    return proxy
