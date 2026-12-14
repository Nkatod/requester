"""Local lab for the T-002 spike: certificates, raw TCP/TLS server, ASGI server, proxy.

Only 127.0.0.1 is used. Nothing here touches the external network.
"""

import asyncio
import contextlib
import datetime
import gzip
import json
import socket
import ssl
import tempfile
import threading
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import brotli
import trustme
import zstandard
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

PFX_PASSWORD = b"pfx-pass"
KEY_PASSWORD = b"key-pass"


def free_port() -> int:
    """Return a free TCP port on 127.0.0.1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# --------------------------------------------------------------------------- certificates


class Certs:
    """CA, server cert (localhost / 127.0.0.1), client cert (PEM, encrypted PEM, PFX)."""

    def __init__(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="t002-certs-"))
        self.ca = trustme.CA()
        self.other_ca = trustme.CA()  # not trusted by anyone
        server = self.ca.issue_cert("localhost", "127.0.0.1")
        bad_server = self.other_ca.issue_cert("localhost", "127.0.0.1")
        wrong = self.ca.issue_cert("other.example")
        client = self.ca.issue_cert("client@example.com", common_name="spike-client")

        self.ca_pem = self.dir / "ca.pem"
        self.ca.cert_pem.write_to_path(str(self.ca_pem))
        self.server_pem = self.dir / "server.pem"
        server.private_key_and_cert_chain_pem.write_to_path(str(self.server_pem))
        self.server_crt = self.dir / "server.crt"
        self.server_key = self.dir / "server.key"
        server.cert_chain_pems[0].write_to_path(str(self.server_crt))
        server.private_key_pem.write_to_path(str(self.server_key))
        self.wrong_name_pem = self.dir / "wrong_name.pem"
        wrong.private_key_and_cert_chain_pem.write_to_path(str(self.wrong_name_pem))
        self.bad_server_pem = self.dir / "bad_server.pem"
        bad_server.private_key_and_cert_chain_pem.write_to_path(str(self.bad_server_pem))

        self.client_crt = self.dir / "client.crt"
        self.client_key = self.dir / "client.key"
        client.cert_chain_pems[0].write_to_path(str(self.client_crt))
        client.private_key_pem.write_to_path(str(self.client_key))

        key = serialization.load_pem_private_key(client.private_key_pem.bytes(), password=None)
        self.client_key_enc = self.dir / "client.enc.key"
        self.client_key_enc.write_bytes(
            key.private_bytes(  # type: ignore[union-attr]
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.BestAvailableEncryption(KEY_PASSWORD),
            )
        )
        cert = x509.load_pem_x509_certificate(client.cert_chain_pems[0].bytes())
        self.client_pfx = self.dir / "client.pfx"
        self.client_pfx.write_bytes(
            pkcs12.serialize_key_and_certificates(
                b"spike-client",
                key,  # type: ignore[arg-type]
                cert,
                None,
                serialization.BestAvailableEncryption(PFX_PASSWORD),
            )
        )

    def server_ssl_context(
        self,
        *,
        require_client_cert: bool = False,
        alpn: list[str] | None = None,
        bad: bool = False,
        wrong_name: bool = False,
    ) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        pem = self.wrong_name_pem if wrong_name else self.bad_server_pem if bad else self.server_pem
        ctx.load_cert_chain(str(pem))
        if require_client_cert:
            ctx.verify_mode = ssl.CERT_REQUIRED
            ctx.load_verify_locations(str(self.ca_pem))
        if alpn:
            ctx.set_alpn_protocols(alpn)
        return ctx


def self_signed_ec_cert(cn: str = "spike") -> tuple[bytes, bytes]:
    """Generate a throw-away self-signed cert (PEM cert, PEM key) without trustme."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )


# --------------------------------------------------------------------------- thread-hosted loop


class LoopThread:
    """An asyncio loop in a daemon thread."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self._ready.wait()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.call_soon(self._ready.set)
        self.loop.run_forever()

    def submit[T](self, coro: Any) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=60)  # type: ignore[no-any-return]

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)


# --------------------------------------------------------------------------- raw server


@dataclass
class Hang:
    """Responder result: keep the connection open without answering."""

    seconds: float = 30.0


@dataclass
class ConnRecord:
    """What the raw server saw on one TCP connection."""

    requests: list[bytes] = field(default_factory=list)  # head + body, raw bytes
    peer_cert: dict[str, Any] | None = None
    alpn: str | None = None
    tls_version: str | None = None
    closed_by_peer_at: float | None = None
    opened_at: float = 0.0
    connect_via_proxy: bool = False


Responder = Callable[[bytes, bytes, ConnRecord], bytes | Hang]


def http_response(
    body: bytes = b"ok",
    status: str = "200 OK",
    headers: list[tuple[str, str]] | None = None,
) -> bytes:
    """Build raw HTTP/1.1 response bytes. Headers are emitted in the given order and case."""
    hs = list(headers or [])
    if not any(k.lower() == "content-length" for k, _ in hs):
        hs.append(("Content-Length", str(len(body))))
    head = f"HTTP/1.1 {status}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hs) + "\r\n"
    return head.encode("latin-1") + body


class RawServer:
    """Byte-level HTTP/1.1 server that records exactly what the client sent."""

    def __init__(
        self,
        responder: Responder | None = None,
        *,
        ssl_ctx: ssl.SSLContext | None = None,
        port: int = 0,
    ) -> None:
        self.responder: Responder = responder or (lambda h, b, c: http_response(b"ok"))
        self.ssl_ctx = ssl_ctx
        self.conns: list[ConnRecord] = []
        self.lt = LoopThread()
        self.server: asyncio.Server = self.lt.submit(self._start(port))
        self.port: int = self.server.sockets[0].getsockname()[1]

    @property
    def scheme(self) -> str:
        return "https" if self.ssl_ctx else "http"

    def url(self, path: str = "/", host: str = "127.0.0.1") -> str:
        return f"{self.scheme}://{host}:{self.port}{path}"

    @property
    def requests(self) -> list[bytes]:
        return [r for c in self.conns for r in c.requests]

    async def _start(self, port: int) -> asyncio.Server:
        return await asyncio.start_server(self._handle, "127.0.0.1", port, ssl=self.ssl_ctx)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        rec = ConnRecord(opened_at=time.perf_counter())
        self.conns.append(rec)
        sslobj = writer.get_extra_info("ssl_object")
        if sslobj is not None:
            rec.alpn = sslobj.selected_alpn_protocol()
            rec.tls_version = sslobj.version()
            rec.peer_cert = sslobj.getpeercert()
        try:
            while True:
                try:
                    head = await reader.readuntil(b"\r\n\r\n")
                except asyncio.IncompleteReadError, ConnectionError:
                    rec.closed_by_peer_at = time.perf_counter()
                    return
                lower = head.lower()
                body = b""
                if b"\r\ntransfer-encoding: chunked" in lower:
                    body = await reader.readuntil(b"0\r\n\r\n")
                elif b"\r\ncontent-length:" in lower:
                    n = int(lower.split(b"\r\ncontent-length:")[1].split(b"\r\n")[0])
                    body = await reader.readexactly(n)
                rec.requests.append(head + body)
                result = self.responder(head, body, rec)
                if isinstance(result, Hang):
                    # Wait until the client goes away (cancel / timeout) or time is up.
                    try:
                        await asyncio.wait_for(reader.read(1), timeout=result.seconds)
                    except TimeoutError:
                        pass
                    rec.closed_by_peer_at = time.perf_counter()
                    return
                writer.write(result)
                await writer.drain()
        except ConnectionError, ssl.SSLError:
            rec.closed_by_peer_at = time.perf_counter()
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    def close(self) -> None:
        self.lt.loop.call_soon_threadsafe(self.server.close)
        time.sleep(0.05)
        self.lt.stop()


# --------------------------------------------------------------------------- proxy


class Proxy:
    """Tiny HTTP proxy: absolute-URI forwarding + CONNECT, optional Basic auth, request log."""

    def __init__(self, *, auth: tuple[str, str] | None = None, challenge: str = "Basic") -> None:
        import base64

        self.expected = (
            "Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode() if auth else None
        )
        self.challenge = challenge
        self.log: list[str] = []  # "METHOD target"
        self.denied = 0
        self.lt = LoopThread()
        self.server: asyncio.Server = self.lt.submit(self._start())
        self.port: int = self.server.sockets[0].getsockname()[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def _start(self) -> asyncio.Server:
        return await asyncio.start_server(self._handle, "127.0.0.1", 0)

    @staticmethod
    async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            while data := await r.read(65536):
                w.write(data)
                await w.drain()
        except ConnectionError:
            pass
        finally:
            with contextlib.suppress(Exception):
                w.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError, ConnectionError:
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        method, target, _ = lines[0].split(" ", 2)
        hdrs = {k.lower(): v for k, v in (ln.split(": ", 1) for ln in lines[1:] if ": " in ln)}
        self.log.append(f"{method} {target}")
        if self.expected and hdrs.get("proxy-authorization") != self.expected:
            self.denied += 1
            writer.write(
                http_response(
                    b"",
                    "407 Proxy Authentication Required",
                    [("Proxy-Authenticate", self.challenge), ("Connection", "close")],
                )
            )
            await writer.drain()
            writer.close()
            return
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            ur, uw = await asyncio.open_connection(host, int(port))
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            await asyncio.gather(self._pipe(reader, uw), self._pipe(ur, writer))
            return
        # plain forwarding of an absolute-URI request
        from urllib.parse import urlsplit

        u = urlsplit(target)
        ur, uw = await asyncio.open_connection(u.hostname, u.port or 80)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        new_head = (
            f"{method} {path} HTTP/1.1\r\n"
            + "".join(
                f"{ln}\r\n"
                for ln in lines[1:-2]
                if not ln.lower().startswith(("proxy-", "connection:"))
            )
            + "Connection: close\r\n\r\n"
        )
        uw.write(new_head.encode("latin-1"))
        n = int(hdrs.get("content-length", "0"))
        if n:
            uw.write(await reader.readexactly(n))
        await uw.drain()
        await asyncio.gather(self._pipe(ur, writer), asyncio.sleep(0))
        with contextlib.suppress(Exception):
            writer.close()

    def close(self) -> None:
        self.lt.loop.call_soon_threadsafe(self.server.close)
        time.sleep(0.05)
        self.lt.stop()


# --------------------------------------------------------------------------- ASGI app + server

LOREM = (b"The quick brown fox jumps over the lazy dog. " * 2000)[:90_000]


async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
    """ASGI app used with hypercorn (HTTP/1.1 and HTTP/2)."""
    if scope["type"] != "http":
        return
    path: str = scope["path"]
    qs = parse_qs(scope["query_string"].decode())
    body = b""
    while True:
        msg = await receive()
        body += msg.get("body", b"")
        if not msg.get("more_body"):
            break

    async def respond(
        status: int, payload: bytes, headers: list[tuple[bytes, bytes]] | None = None
    ) -> None:
        hs = list(headers or [])
        hs.append((b"content-length", str(len(payload)).encode()))
        await send({"type": "http.response.start", "status": status, "headers": hs})
        await send({"type": "http.response.body", "body": payload})

    if path == "/echo":
        data = {
            "method": scope["method"],
            "http_version": scope["http_version"],
            "path": path,
            "raw_path": scope["raw_path"].decode() if scope.get("raw_path") else None,
            "query": scope["query_string"].decode(),
            "headers": [[k.decode(), v.decode()] for k, v in scope["headers"]],
            "body_len": len(body),
        }
        await respond(200, json.dumps(data).encode(), [(b"content-type", b"application/json")])
    elif path in ("/gzip", "/deflate", "/br", "/zstd"):
        enc = {
            "/gzip": ("gzip", lambda b: gzip.compress(b)),
            "/deflate": ("deflate", lambda b: zlib.compress(b)),
            "/br": ("br", lambda b: brotli.compress(b)),
            "/zstd": ("zstd", lambda b: zstandard.ZstdCompressor().compress(b)),
        }[path]
        await respond(200, enc[1](LOREM), [(b"content-encoding", enc[0].encode())])
    elif path == "/redirect":
        code = int(qs.get("code", ["302"])[0])
        to = qs["to"][0]
        await respond(code, b"", [(b"location", to.encode())])
    elif path == "/slow":
        await asyncio.sleep(float(qs.get("delay", ["1"])[0]))
        await respond(200, b"slow-ok")
    elif path == "/drip":
        n = int(qs.get("n", ["10"])[0])
        interval = float(qs.get("interval", ["0.2"])[0])
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-length", str(n).encode())],
            }
        )
        for i in range(n):
            await asyncio.sleep(interval)
            try:
                await send({"type": "http.response.body", "body": b"d", "more_body": i < n - 1})
            except Exception:
                return
    elif path == "/stream":
        size = int(qs.get("size", ["1000000"])[0])
        chunk = int(qs.get("chunk", ["65536"])[0])
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-length", str(size).encode())],
            }
        )
        sent = 0
        while sent < size:
            n = min(chunk, size - sent)
            sent += n
            try:
                await send(
                    {"type": "http.response.body", "body": b"x" * n, "more_body": sent < size}
                )
            except Exception:
                return
    else:
        await respond(404, b"not found")


class AsgiServer:
    """hypercorn in a thread: h1 + h2 over TLS (ALPN), h1 over plain TCP."""

    def __init__(self, *, ssl_files: tuple[Path, Path] | None = None) -> None:
        from hypercorn.asyncio import serve
        from hypercorn.config import Config

        self.port = free_port()
        cfg = Config()
        cfg.bind = [f"127.0.0.1:{self.port}"]
        cfg.accesslog = None
        cfg.errorlog = None
        if ssl_files:
            cfg.certfile = str(ssl_files[0])
            cfg.keyfile = str(ssl_files[1])
        self.scheme = "https" if ssl_files else "http"
        self.lt = LoopThread()
        self._stop = asyncio.Event
        self.shutdown: asyncio.Event = self.lt.submit(self._mk_event())
        self.task = asyncio.run_coroutine_threadsafe(
            serve(app, cfg, shutdown_trigger=self.shutdown.wait),  # type: ignore[arg-type]
            self.lt.loop,
        )
        for _ in range(100):
            with (
                contextlib.suppress(OSError),
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2),
            ):
                break
            time.sleep(0.05)

    @staticmethod
    async def _mk_event() -> asyncio.Event:
        return asyncio.Event()

    def url(self, path: str = "/") -> str:
        return f"{self.scheme}://127.0.0.1:{self.port}{path}"

    def close(self) -> None:
        self.lt.loop.call_soon_threadsafe(self.shutdown.set)
        with contextlib.suppress(Exception):
            self.task.result(timeout=5)
        self.lt.stop()


class BlackholeListener:
    """A listening socket whose accept backlog is exhausted: new connects hang (SYN dropped)."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(0)
        self.port: int = self.sock.getsockname()[1]
        self.fillers: list[socket.socket] = []
        for _ in range(8):  # exhaust the backlog
            s = socket.socket()
            s.setblocking(False)
            s.connect_ex(("127.0.0.1", self.port))
            self.fillers.append(s)
        time.sleep(0.2)

    def close(self) -> None:
        for s in self.fillers:
            s.close()
        self.sock.close()
