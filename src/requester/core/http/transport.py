"""HTTP transport on httpx2 (ADR-002, docs/spikes/http-engine.md section 5).

One :class:`HttpxTransport` owns a pool of ``httpx2.AsyncClient`` objects, one per
``TransportOptions.connection_key()``, so repeated requests with the same options share
keep-alive connections and different options never mix. Clients are bound to the event loop that
first used them: use one transport per loop (the application has a single ``AsyncLoopThread``).

What the transport promises:

* the request goes out exactly as prepared - header order, letter case, duplicates and the method
  as written; the only headers it adds are the ones HTTP needs and that are missing: ``Host``
  and ``Content-Length`` (computed from the body); ``User-Agent``, ``Accept``, ``Accept-Encoding``,
  ``Connection`` and cookies come from ``core.prepare`` / ``core.cookies``, never from here;
* nothing in the library acts on its own: no cookie jar, no ``.netrc``/URL-userinfo
  authorization, no environment proxies, no redirects (T-013a returns 3xx as they are);
* ``SentRequest`` is recorded from what httpcore2 hands to the wire layer;
* every failure is a :class:`TransportError`; cancelling the task closes the connection and raises
  :class:`RequestCancelled`;
* header/body values never reach logs or error messages (the ``httpx2`` and ``httpcore2``
  loggers are pinned to WARNING because at INFO/DEBUG they print URLs and headers).
"""

import asyncio
import http.cookiejar
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Self

import httpcore2
import httpx2

from ..errors import RequesterError, TransportError, TransportErrorKind
from ..events.redaction import redact_url
from ..models import PreparedRequest, ResponseData, SentRequest, Timings
from .body import PreparedBody
from .errors import (
    RequestCancelled,
    is_sensitive_chain,
    is_user_error,
    map_exception,
    timeout_error,
    too_large_error,
)
from .options import TransportOptions
from .protocol import ProgressCallback, TransferProgress
from .response import (
    decode_header_bytes,
    decode_headers,
    encodings_of,
    estimate_headers_size,
    is_compressed,
    split_content_type,
)
from .target import build_url, format_sent_url
from .tls import build_ssl_context

__all__ = ["HttpxTransport", "NetworkBackendFactory", "TransportSetupError"]

logger = logging.getLogger(__name__)

# httpx2 logs "HTTP Request: <method> <url>" at INFO and httpcore2 logs headers at DEBUG.
# hpack (via h2) logs header names and values, anyio/h11/h2 log connection internals. Pinned here,
# in one place; app/logging_setup.py keeps its own list for the application loggers.
for _name in ("httpx2", "httpcore2", "h2", "hpack", "h11", "anyio"):
    logging.getLogger(_name).setLevel(logging.WARNING)

type NetworkBackendFactory = Callable[[], httpcore2.AsyncNetworkBackend]

_KEEPALIVE_EXPIRY = 15.0
_PROGRESS_INTERVAL = 0.05
_BODY_METHODS_WITH_LENGTH = frozenset({"POST", "PUT", "PATCH", "QUERY"})
_H2_DROPPED_HEADERS = frozenset({b"host", b"transfer-encoding"})


class TransportSetupError(RuntimeError):
    """Broken installation or library change (not a network failure); never wrapped."""


class _NoAuth(httpx2.Auth):
    """Disables httpx2's own authorization (userinfo of the URL, ``.netrc``)."""

    def auth_flow(self, request: httpx2.Request) -> Any:
        yield request


_NO_AUTH = _NoAuth()


@dataclass(slots=True)
class _Trace:
    """Collects httpcore2 trace events: timestamps and the request as handed to the wire layer."""

    marks: dict[str, float] = field(default_factory=dict)
    request: httpcore2.Request | None = None
    http2: bool = False

    async def __call__(self, name: str, info: dict[str, Any]) -> None:
        protocol, _, event = name.partition(".")
        self.marks.setdefault(event, time.perf_counter())
        if event == "send_request_headers.started":
            self.request = info.get("request")
            self.http2 = protocol == "http2"

    def interval(self, start: str, end: str) -> float | None:
        """Milliseconds between two events (``None`` when either did not happen)."""
        a, b = self.marks.get(start), self.marks.get(end)
        return None if a is None or b is None else max(0.0, (b - a) * 1000.0)


def _has_header(headers: list[tuple[str, str]], name: str) -> bool:
    lowered = name.lower()
    return any(k.lower() == lowered for k, _ in headers)


def _host_header(url: httpx2.URL) -> str:
    host = url.raw_host.decode("ascii", errors="replace")
    if ":" in host:
        host = f"[{host}]"
    return host if url.port is None else f"{host}:{url.port}"


def _final_headers(
    prepared: PreparedRequest, url: httpx2.URL, body: PreparedBody
) -> list[tuple[str, str]]:
    """The prepared headers plus the mandatory ``Host`` and ``Content-Length`` if absent."""
    headers = list(prepared.headers)
    if not _has_header(headers, "host"):
        headers.insert(0, ("Host", _host_header(url)))
    framed = _has_header(headers, "content-length") or _has_header(headers, "transfer-encoding")
    if not framed and (body.size > 0 or prepared.method.upper() in _BODY_METHODS_WITH_LENGTH):
        headers.append(("Content-Length", str(body.size)))
    return headers


def _timeout_extension(options: TransportOptions) -> dict[str, float | None]:
    def seconds(ms: int) -> float | None:
        return ms / 1000.0 if ms > 0 else None

    return httpx2.Timeout(
        None,
        connect=seconds(options.connect_timeout_ms),
        read=seconds(options.read_timeout_ms),
    ).as_dict()


def _sent_request(
    trace: _Trace, fallback_method: str, fallback_url: str, body: PreparedBody, preview: bytes
) -> SentRequest:
    request = trace.request
    if request is None:  # cannot happen once a response arrived; keep the model valid anyway
        return SentRequest(
            method=fallback_method, url=fallback_url, body_preview=preview, body_size=body.size
        )
    raw_headers = list(request.headers)
    if trace.http2:
        raw_headers = [
            (k.lower(), v) for k, v in raw_headers if k.lower() not in _H2_DROPPED_HEADERS
        ]
    url = format_sent_url(
        request.url.scheme.decode("ascii"),
        request.url.host.decode("ascii", errors="replace"),
        request.url.port,
        decode_header_bytes(request.url.target),
    )
    return SentRequest(
        method=decode_header_bytes(request.method),
        url=url,
        headers=decode_headers(raw_headers),
        body_preview=preview,
        body_size=body.size,
    )


class HttpxTransport:
    """:class:`~requester.core.http.protocol.HttpTransport` implemented with httpx2."""

    def __init__(self, *, network_backend: NetworkBackendFactory | None = None) -> None:
        """``network_backend`` supplies a custom httpcore2 network backend (tests, T-013b)."""
        self._network_backend = network_backend
        self._clients: dict[tuple[object, ...], httpx2.AsyncClient] = {}
        self._closed = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    @property
    def pool_count(self) -> int:
        """Number of connection pools currently held (one per distinct connection key)."""
        return len(self._clients)

    async def close(self) -> None:
        """Close every pool and its connections."""
        self._closed = True
        clients, self._clients = list(self._clients.values()), {}
        for client in clients:
            await client.aclose()

    # ------------------------------------------------------------------ pools

    def _client_for(self, options: TransportOptions) -> httpx2.AsyncClient:
        key = options.connection_key()
        client = self._clients.get(key)
        if client is None:
            client = self._make_client(options)
            self._clients[key] = client
        return client

    def _make_client(self, options: TransportOptions) -> httpx2.AsyncClient:
        transport = httpx2.AsyncHTTPTransport(
            verify=build_ssl_context(options),
            trust_env=False,
            http1=True,
            http2=options.http_version != "http1",
            limits=httpx2.Limits(
                max_connections=100,
                max_keepalive_connections=20,
                keepalive_expiry=_KEEPALIVE_EXPIRY,
            ),
        )
        if self._network_backend is not None:
            # httpx2 offers no public hook for the network backend of its transport.
            pool = transport._pool
            if not hasattr(pool, "_network_backend"):
                raise TransportSetupError(
                    "httpcore2 changed its connection pool: cannot install a network backend"
                )
            pool._network_backend = self._network_backend()
        client = httpx2.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx2.Timeout(None),
        )
        # The application owns cookies (core.cookies); the library must neither send nor keep any.
        client.cookies.jar.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))
        return client

    # ------------------------------------------------------------------ sending

    async def send(
        self,
        prepared: PreparedRequest,
        options: TransportOptions | None = None,
        *,
        on_progress: ProgressCallback | None = None,
    ) -> ResponseData:
        """Send ``prepared`` and return the response; see the module docstring."""
        if self._closed:
            raise TransportError(TransportErrorKind.OTHER, "transport is closed")
        options = options or TransportOptions()
        started = time.perf_counter()
        total = options.timeout_ms / 1000.0 if options.timeout_ms > 0 else None
        where: dict[str, Any] = {}
        scope = asyncio.timeout(total)
        try:
            async with scope:
                return await self._exchange(prepared, options, on_progress, started, where)
        except TimeoutError as exc:
            if scope.expired():
                raise timeout_error(options.timeout_ms) from exc
            raise map_exception(exc, **where) from exc
        except RequestCancelled:
            raise
        except asyncio.CancelledError as exc:
            raise RequestCancelled() from exc
        except TransportSetupError:
            raise
        except RequesterError:  # TransportError and ValidationError raised by us
            raise
        except Exception as exc:
            mapped = map_exception(exc, **where)
            if mapped.kind is TransportErrorKind.OTHER and not is_user_error(exc):
                logger.warning("unexpected transport failure: %s", type(exc).__name__)
            # Exceptions that quote header values must not stay reachable from the traceback.
            raise mapped from (None if is_sensitive_chain(exc) else exc)

    async def _exchange(
        self,
        prepared: PreparedRequest,
        options: TransportOptions,
        on_progress: ProgressCallback | None,
        started: float,
        where: dict[str, Any],
    ) -> ResponseData:
        url = build_url(prepared.url, encode_url=options.encode_url)
        where.update(host=url.host or None, port=url.port or _default_port(url.scheme))
        body = PreparedBody(prepared.body)
        stream = body.open()
        trace = _Trace()
        request = httpx2.Request(
            prepared.method,
            url,
            headers=[
                (k.encode("utf-8"), v.encode("utf-8"))
                for k, v in _final_headers(prepared, url, body)
            ],
            stream=stream if stream is not None else httpx2.ByteStream(b""),
            extensions={"timeout": _timeout_extension(options), "trace": trace},
        )
        request.method = prepared.method  # httpx2 upper-cases; custom methods go as written
        request.url = url  # keeps a RawURL subclass, which httpx2 would otherwise normalise
        client = self._client_for(options)
        logger.debug("sending %s %s", prepared.method, redact_url(prepared.url))
        prepared_at = time.perf_counter()
        response = await client.send(request, stream=True, auth=_NO_AUTH, follow_redirects=False)
        headers_at = time.perf_counter()
        try:
            data = await self._read_body(response, options, on_progress)
        finally:
            await asyncio.shield(response.aclose())
        done_at = time.perf_counter()

        headers = decode_headers(response.headers.raw)
        http_version = decode_header_bytes(response.extensions.get("http_version", b"HTTP/1.1"))
        reason = decode_header_bytes(response.extensions.get("reason_phrase", b""))
        content_type, charset = split_content_type(response.headers.get("content-type"))
        encodings = encodings_of(headers)
        preview = bytes(stream.preview) if stream is not None else b""
        result = ResponseData(
            status=response.status_code,
            reason=reason,
            http_version=http_version,
            headers=headers,
            body=data,
            body_size=len(data),
            body_size_compressed=response.num_bytes_downloaded
            if is_compressed(encodings)
            else None,
            headers_size=estimate_headers_size(http_version, response.status_code, reason, headers),
            content_type=content_type,
            charset=charset,
            request_sent=_sent_request(trace, prepared.method, prepared.url, body, preview),
        )
        finished = time.perf_counter()
        result.timings = Timings(
            prepare=(prepared_at - started) * 1000.0,
            request_sent=trace.interval(
                "send_request_headers.started", "send_request_body.complete"
            ),
            waiting=trace.interval(
                "send_request_body.complete", "receive_response_headers.complete"
            ),
            download=(done_at - headers_at) * 1000.0,
            process=(finished - done_at) * 1000.0,
            total=(finished - started) * 1000.0,
        )
        logger.debug("received %s for %s", result.status, redact_url(prepared.url))
        return result

    async def _read_body(
        self,
        response: httpx2.Response,
        options: TransportOptions,
        on_progress: ProgressCallback | None,
    ) -> bytes:
        limit = options.max_response_size
        declared = _declared_length(response)
        if (
            limit
            and declared is not None
            and declared > limit
            and not encodings_of(decode_headers(response.headers.raw))
        ):
            raise too_large_error(limit)
        chunks: list[bytes] = []
        size = 0
        last_report = 0.0
        async for chunk in _decoded(response):
            size += len(chunk)
            if limit and size > limit:
                raise too_large_error(limit)
            chunks.append(chunk)
            if on_progress is not None:
                now = time.perf_counter()
                if now - last_report >= _PROGRESS_INTERVAL:
                    last_report = now
                    on_progress(TransferProgress(response.num_bytes_downloaded, declared))
        if on_progress is not None:
            on_progress(TransferProgress(response.num_bytes_downloaded, declared))
        return b"".join(chunks)


async def _decoded(response: httpx2.Response) -> AsyncIterator[bytes]:
    async for chunk in response.aiter_bytes():
        yield chunk


def _declared_length(response: httpx2.Response) -> int | None:
    value = response.headers.get("content-length")
    if value is None or not value.strip().isdigit():
        return None
    return int(value.strip())


def _default_port(scheme: str) -> int | None:
    return {"http": 80, "https": 443}.get(scheme)
