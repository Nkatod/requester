"""Helpers for the transport integration tests."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from requester.core.http import HttpxTransport, TransportOptions
from requester.core.models import BodyPayload, PreparedRequest, ResponseData


def prepared(
    url: str,
    method: str = "GET",
    headers: list[tuple[str, str]] | None = None,
    body: bytes | BodyPayload | None = None,
) -> PreparedRequest:
    """A ``PreparedRequest`` with a raw ``bytes`` body (or a ready ``BodyPayload``)."""
    if isinstance(body, bytes):
        payload = BodyPayload(kind="bytes", data=body)
    else:
        payload = body or BodyPayload()
    return PreparedRequest(method=method, url=url, headers=headers or [], body=payload)


def send(
    url: str,
    method: str = "GET",
    headers: list[tuple[str, str]] | None = None,
    body: bytes | BodyPayload | None = None,
    options: TransportOptions | None = None,
) -> ResponseData:
    """Send one request through a fresh transport (own event loop)."""

    async def run() -> ResponseData:
        async with HttpxTransport() as transport:
            return await transport.send(prepared(url, method, headers, body), options)

    return asyncio.run(run())


def echo(response: ResponseData) -> dict[str, Any]:
    """Parse the ``/echo`` JSON body."""
    assert response.body is not None
    data: dict[str, Any] = json.loads(response.body)
    return data


@dataclass(slots=True)
class RawServer:
    """A tiny asyncio HTTP/1.1 server that records raw requests and answers with fixed bytes.

    ``responder(raw_request)`` returns the bytes to write (``None`` = keep the connection
    silent). ``after`` (if set) is awaited with the writer after the response is written, e.g. to
    close the connection. Runs in the loop of the test; must be started inside it.
    """

    responder: Callable[[bytes], bytes | None] = lambda raw: (
        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
    )
    after: Callable[[asyncio.StreamWriter], Awaitable[None]] | None = None
    requests: list[bytes] = field(default_factory=list)
    connections: int = 0
    disconnects: int = 0
    request_seen: asyncio.Event = field(default_factory=asyncio.Event)
    disconnected: asyncio.Event = field(default_factory=asyncio.Event)
    _server: asyncio.Server | None = None
    port: int = 0

    async def __aenter__(self) -> RawServer:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.close()
        self._server.close_clients()
        await self._server.wait_closed()

    def url(self, path: str = "/") -> str:
        """Absolute URL of the server."""
        return f"http://127.0.0.1:{self.port}{path}"

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                length = 0
                for line in head.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":", 1)[1])
                body = await reader.readexactly(length) if length else b""
                raw = head + body
                self.requests.append(raw)
                self.request_seen.set()
                reply = self.responder(raw)
                if reply is not None:
                    writer.write(reply)
                    await writer.drain()
                if self.after is not None:
                    await self.after(writer)
                    return
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            self.disconnects += 1
            self.disconnected.set()
            writer.close()
