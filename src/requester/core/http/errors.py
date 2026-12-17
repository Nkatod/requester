"""Normalisation of network-level failures into :class:`~requester.core.errors.TransportError`.

The mapping looks at the whole exception chain (``__cause__``, ``__context__`` and members of
exception groups) because httpx2/httpcore2 wrap the interesting ``OSError`` / ``ssl.SSLError`` /
``socket.gaierror`` one or two levels down.

Privacy: ``user_message`` and ``details`` never contain header or body values. Messages of
exceptions that may echo them (h11 ``LocalProtocolError`` quotes the offending header) are
reduced to the class name.
"""

import asyncio
import socket
import ssl
from collections.abc import Iterator

import httpcore2
import httpx2

from ..errors import TransportError, TransportErrorKind

__all__ = [
    "RequestCancelled",
    "is_sensitive_chain",
    "is_user_error",
    "map_exception",
    "timeout_error",
    "too_large_error",
]

_MAX_CHAIN = 24
_DETAIL_LIMIT = 300


class RequestCancelled(TransportError, asyncio.CancelledError):  # noqa: N818 - public contract
    """Raised by the transport when the awaiting task is cancelled.

    It is a ``TransportError(kind=CANCELLED)`` for code that classifies errors and, at the same
    time, an ``asyncio.CancelledError`` so that the cancelled task still ends as *cancelled*
    (``Task.cancelled()``, ``Job.cancelled``) instead of silently swallowing the cancellation.
    """

    default_user_message = "Request cancelled"

    def __init__(self) -> None:
        super().__init__(
            TransportErrorKind.CANCELLED, "request cancelled", user_message="Request cancelled"
        )


def timeout_error(timeout_ms: int) -> TransportError:
    """Error for an expired total timeout."""
    return TransportError(
        TransportErrorKind.TIMEOUT,
        f"request timed out after {timeout_ms} ms",
        user_message=f"The request timed out after {_format_ms(timeout_ms)}.",
    )


def too_large_error(limit: int) -> TransportError:
    """Error for a response that exceeds ``max_response_size``."""
    return TransportError(
        TransportErrorKind.TOO_LARGE,
        f"response exceeds {limit} bytes",
        user_message=f"The response is larger than the allowed size ({_format_size(limit)}).",
    )


def _format_ms(ms: int) -> str:
    return f"{ms / 1000:g} s" if ms >= 1000 else f"{ms} ms"


def _format_size(size: int) -> str:
    mb = size / (1024 * 1024)
    return f"{mb:g} MB" if mb >= 1 else f"{size / 1024:g} KB"


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """Yield ``exc`` and everything reachable through causes, contexts and exception groups."""
    seen: set[int] = set()
    queue: list[BaseException] = [exc]
    while queue and len(seen) < _MAX_CHAIN:
        current = queue.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        if isinstance(current, BaseExceptionGroup):
            queue.extend(current.exceptions)
        for nxt in (current.__cause__, current.__context__):
            if nxt is not None:
                queue.append(nxt)


def _real_tls_error(chain: list[BaseException]) -> ssl.SSLError | None:
    """The first ``ssl.SSLError`` that is a failure (not a "want read/write" retry signal)."""
    return next(
        (
            e
            for e in chain
            if isinstance(e, ssl.SSLError)
            and not isinstance(e, ssl.SSLWantReadError | ssl.SSLWantWriteError)
        ),
        None,
    )


def _first[E: BaseException](chain: list[BaseException], kind: type[E]) -> E | None:
    return next((e for e in chain if isinstance(e, kind)), None)


def _describe(chain: list[BaseException]) -> str:
    """Technical details: ``Class: message`` per link, without anything that may hold secrets."""
    lines: list[str] = []
    for exc in chain:
        if isinstance(exc, BaseExceptionGroup):
            continue
        name = f"{type(exc).__module__.split('.')[0]}.{type(exc).__name__}"
        text = "" if _hides_message(exc) else " ".join(str(exc).split())[:_DETAIL_LIMIT]
        line = f"{name}: {text}" if text else name
        if line not in lines:
            lines.append(line)
    return "\n".join(lines)


def _is_h11(exc: BaseException, name: str) -> bool:
    """Whether ``exc`` is the h11 error ``name`` (h11 is only a transitive dependency)."""
    return any(c.__module__.startswith("h11") and c.__name__ == name for c in type(exc).__mro__)


def is_sensitive_chain(exc: BaseException) -> bool:
    """Whether any exception behind ``exc`` may quote headers, URLs or bodies in its message.

    Such chains must not be attached as ``__cause__`` of the error shown to the user:
    ``traceback`` and ``logger.exception`` would print the quoted values.
    """
    return any(_hides_message(e) or isinstance(e, httpx2.InvalidURL) for e in _chain(exc))


def is_user_error(exc: BaseException) -> bool:
    """Failures caused by the input (a bad URL), not by a bug: no warning is logged for them."""
    return isinstance(exc, httpx2.UnsupportedProtocol | httpx2.InvalidURL)


def _hides_message(exc: BaseException) -> bool:
    """Whether ``str(exc)`` may quote request data (h11 names the offending header)."""
    if type(exc).__module__.startswith("h11"):
        return True
    return isinstance(exc, httpx2.LocalProtocolError | httpcore2.LocalProtocolError)


def _verify_reason(exc: ssl.SSLError) -> str:
    raw = getattr(exc, "verify_message", None) or str(exc)
    text = raw.lower()
    if "self-signed" in text or "self signed" in text:
        return "the server uses a self-signed certificate"
    if "unable to get local issuer" in text or "unknown ca" in text or "unable to verify" in text:
        return "the certificate was issued by an unknown authority"
    if "expired" in text:
        return "the certificate has expired"
    if "not yet valid" in text:
        return "the certificate is not valid yet"
    if "hostname" in text or "doesn't match" in text or "does not match" in text:
        return "the certificate does not match the host name"
    if "revoked" in text:
        return "the certificate has been revoked"
    return " ".join(raw.split())[:160] or "the certificate is not trusted"


def map_exception(
    exc: BaseException, *, host: str | None = None, port: int | None = None
) -> TransportError:
    """Turn an exception raised while sending into a :class:`TransportError`.

    ``host``/``port`` only improve the wording of the message.
    """
    if isinstance(exc, TransportError):
        return exc
    chain = list(_chain(exc))
    details = _describe(chain)
    where = f"{host}:{port}" if host and port else (host or "the server")
    kind, text = _classify(exc, chain, host, where)
    return TransportError(kind, text, user_message=text, details=details)


def _classify(
    exc: BaseException, chain: list[BaseException], host: str | None, where: str
) -> tuple[TransportErrorKind, str]:
    kinds = TransportErrorKind
    if isinstance(exc, httpx2.ProxyError):
        return kinds.PROXY, "Could not connect through the proxy server."
    # Timeouts first: a stalled TLS handshake or read leaves ssl.SSLWantReadError in the chain.
    if isinstance(exc, httpx2.ConnectTimeout):
        return kinds.TIMEOUT, f"Connecting to {where} timed out."
    if isinstance(exc, httpx2.ReadTimeout):
        return kinds.TIMEOUT, f"{where} did not respond in time."
    if isinstance(exc, httpx2.WriteTimeout):
        return kinds.TIMEOUT, "Sending the request timed out."
    if isinstance(exc, httpx2.PoolTimeout):
        return kinds.TIMEOUT, "Timed out waiting for a free connection."
    if isinstance(exc, httpx2.TimeoutException | TimeoutError):
        return kinds.TIMEOUT, "The request timed out."
    if (cert := _first(chain, ssl.SSLCertVerificationError)) is not None:
        reason = _verify_reason(cert)
        return kinds.TLS, (
            f"SSL certificate verification failed: {reason}. "
            "Turn off SSL certificate verification in the request settings to send anyway."
        )
    if (tls := _real_tls_error(chain)) is not None:
        reason = " ".join(str(tls).split())
        return kinds.TLS, f"The TLS connection to {where} could not be established ({reason})."
    if _first(chain, socket.gaierror) is not None:
        return kinds.DNS, f"Could not resolve host {host!r}." if host else "Could not resolve host."
    if _first(chain, ConnectionRefusedError) is not None:
        return kinds.CONNECT, f"Could not connect to {where}: the connection was refused."
    if _first(chain, TimeoutError) is not None:
        return kinds.TIMEOUT, f"Connecting to {where} timed out."
    if isinstance(exc, httpx2.UnsupportedProtocol):
        return kinds.OTHER, (
            "Unsupported protocol: the URL must start with http:// or https:// and contain a host."
        )
    if isinstance(exc, httpx2.InvalidURL):
        return kinds.OTHER, "The URL is not valid."
    if isinstance(exc, httpx2.DecodingError):
        return kinds.PROTOCOL, "Could not decompress the response body."
    if isinstance(exc, httpx2.LocalProtocolError) or _is_h11(exc, "LocalProtocolError"):
        if "content-length" in str(exc).lower():
            return kinds.PROTOCOL, (
                "The Content-Length header does not match the size of the request body."
            )
        return kinds.PROTOCOL, "The request is not valid HTTP (check the headers and the URL)."
    if _is_h11(exc, "RemoteProtocolError"):
        return kinds.PROTOCOL, f"{where} sent an invalid HTTP response."
    if isinstance(exc, httpx2.ConnectError):
        reset = _first(chain, ConnectionResetError) or _first(chain, ConnectionAbortedError)
        if reset is not None:
            return kinds.PROTOCOL, f"The connection to {where} was closed unexpectedly."
        os_error = _first(chain, OSError)
        reason = f" ({os_error.strerror})" if os_error and os_error.strerror else ""
        return kinds.CONNECT, f"Could not connect to {where}{reason}."
    if isinstance(exc, httpx2.RemoteProtocolError):
        text = str(exc).lower()
        if "without sending a response" in text:
            return kinds.PROTOCOL, f"{where} closed the connection without sending a response."
        if "complete message body" in text:
            return (
                kinds.PROTOCOL,
                f"The connection to {where} was lost before the response was complete.",
            )
        return kinds.PROTOCOL, f"{where} sent an invalid HTTP response."
    if isinstance(exc, httpx2.NetworkError | httpx2.ProtocolError):
        return kinds.PROTOCOL, f"The connection to {where} was lost."
    return kinds.OTHER, "The request could not be sent."
