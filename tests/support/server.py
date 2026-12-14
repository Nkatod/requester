"""Local HTTP test server for Requester tests (contract: docs/TESTING.md section 3).

The Starlette application is served by uvicorn (HTTP/1.1, optionally TLS or mTLS) or by
hypercorn (HTTP/2 over TLS) in a background thread, always on 127.0.0.1.

Manual run for UI checks::

    uv run python -m tests.support.server --port 8765 [--tls] [--mtls]

Notes on what the server reports in ``/echo``:

* ``headers`` keep the order and the letter case in which they arrived on HTTP/1.1
  (uvicorn lower-cases them, so a small protocol subclass records the raw names).
  HTTP/2 headers are lower-case by protocol definition.
* ``http_version`` is the ASGI value: ``"1.1"`` or ``"2"``.
"""

import argparse
import asyncio
import base64
import contextlib
import gzip
import hashlib
import hmac
import itertools
import json
import random
import re
import socket
import ssl
import tempfile
import threading
import time
import zlib
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import brotli
import h11
import uvicorn
from cryptography import x509
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import (
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import Route
from uvicorn.protocols.http.h11_impl import H11Protocol

from tests.support import oauth
from tests.support.oauth import ALL_METHODS
from tests.support.tls import TlsMaterial, build_tls_material

try:  # Python 3.14+
    from compression import zstd as _zstd
except ImportError:  # pragma: no cover
    _zstd = None  # type: ignore[assignment]

EXT_KEY = "requester.test"
SERVER_START_TIMEOUT = 15.0

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAH0lEQVQoFWO0"
    "qr7KQApgIkUxSO2oBmJCbDSUBkcoAQDnPQGqKYipDQAAAABJRU5ErkJggg=="
)
JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAYEBQYFBAYGBQYHBwYIChAKCgkJChQODwwQFxQYGBcUFhYaHSUfGhsj"
    "HBYWICwgIyYnKSopGR8tMC0oMCUoKSj/2wBDAQcHBwoIChMKChMoGhYaKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgo"
    "KCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCj/wAARCAAQABADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAA"
    "AAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS"
    "0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJ"
    "ipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6"
    "/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJB"
    "UQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm"
    "Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna"
    "4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDMooor9APkT//Z"
)
SVG_TEXT = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
    '<rect width="64" height="64" fill="#3a7bd5"/><circle cx="32" cy="32" r="16" fill="#fff"/>'
    "</svg>\n"
)
HTML_TEXT = (
    '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="utf-8"><title>Requester test page'
    '</title></head>\n<body>\n<h1>Requester test page</h1>\n<p class="lead">Hello, world!</p>\n'
    "<ul><li>one</li><li>two</li></ul>\n</body>\n</html>\n"
)
XML_TEXT = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<root>\n  <item id="1">first</item>\n'
    '  <item id="2">second</item>\n</root>\n'
)
JS_TEXT = (
    "function greet(name) {\n  return 'Hello, ' + name + '!';\n}\nconsole.log(greet('world'));\n"
)
PLAIN_TEXT = "Hello, plain text world!\nSecond line.\n"
PRECISION_JSON = (
    '{"big_int": 12345678901234567890, "precise": 0.1000000000000000055511151231257827, '
    '"dup": 1, "dup": 2, "nested": {"k": "a", "k": "b"}}'
)
ENCODING_SAMPLES = (  # the first one that the requested charset can encode wins
    "Привет, мир! Это проверка кодировки.",
    "Café déjà vu, naïve façade, ¡Hola! £5",
    "日本語のテキスト",
    "你好世界",
    "Plain ASCII text.",
)
HTTP_REDIRECT_STATUSES = (301, 302, 303, 307, 308)


# --------------------------------------------------------------------------- helpers


def _ext(request: Request) -> dict[str, Any]:
    ext: dict[str, Any] = request.scope.get("extensions", {}).get(EXT_KEY, {})
    return ext


def _raw_headers(request: Request) -> list[tuple[str, str]]:
    raw = _ext(request).get("raw_headers")
    if raw is None:
        raw = request.scope["headers"]
    return [(k.decode("latin-1"), v.decode("latin-1")) for k, v in raw]


def _abs_url(request: Request, path: str) -> str:
    return f"{request.url.scheme}://{request.headers.get('host', 'localhost')}{path}"


def _json(data: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status)


async def _echo_payload(request: Request) -> dict[str, Any]:
    body = await request.body()
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    form: list[list[str]] = []
    files: list[dict[str, Any]] = []
    if content_type in ("multipart/form-data", "application/x-www-form-urlencoded"):
        try:
            parsed = await request.form()
        except HTTPException, ValueError:
            parsed = None
        if parsed is not None:
            for key, value in parsed.multi_items():
                if isinstance(value, UploadFile):
                    data = await value.read()
                    files.append(
                        {
                            "field": key,
                            "filename": value.filename,
                            "content_type": value.content_type,
                            "size": len(data),
                            "sha256": hashlib.sha256(data).hexdigest(),
                        }
                    )
                else:
                    form.append([key, value])
    return {
        "method": request.method,
        "url": str(request.url),
        "path": request.url.path,
        "query": [[k, v] for k, v in parse_qsl(request.url.query, keep_blank_values=True)],
        "headers": [[k, v] for k, v in _raw_headers(request)],
        "body_text": body.decode("utf-8", errors="replace"),
        "body_b64": base64.b64encode(body).decode("ascii"),
        "form": form,
        "files": files,
        "cookies": dict(request.cookies),
        "http_version": request.scope.get("http_version", ""),
        "client_cert_subject": _ext(request).get("client_cert_subject"),
    }


# --------------------------------------------------------------------------- handlers


async def echo(request: Request) -> Response:
    """Return everything the server saw about the request."""
    return _json(await _echo_payload(request))


async def status(request: Request) -> Response:
    """Respond with the requested status code and an empty body."""
    code = int(request.path_params["code"])
    if not 200 <= code <= 599:
        return _json({"error": "status must be 200..599"}, 400)
    return Response(status_code=code)


async def delay(request: Request) -> Response:
    """Respond after ``ms`` milliseconds."""
    ms = int(request.path_params["ms"])
    await asyncio.sleep(ms / 1000)
    return _json({"delayed_ms": ms})


def _redirect_chain(request: Request, absolute: bool) -> Response:
    n = int(request.path_params["n"])
    prefix = "/absolute-redirect" if absolute else "/redirect"
    if n <= 0:
        return PlainTextResponse("redirect count must be >= 1", status_code=400)
    target = f"{prefix}/{n - 1}" if n > 1 else "/echo"
    if absolute:
        target = _abs_url(request, target)
    return RedirectResponse(target, status_code=302)


async def redirect(request: Request) -> Response:
    """Chain of ``n`` 302 redirects with relative URLs, ending at ``/echo``."""
    return _redirect_chain(request, absolute=False)


async def absolute_redirect(request: Request) -> Response:
    """Same as ``/redirect/{n}`` but with absolute URLs."""
    return _redirect_chain(request, absolute=True)


async def redirect_to(request: Request) -> Response:
    """Redirect to ``?url=`` with ``?status=`` (default 302)."""
    url = request.query_params.get("url")
    if not url:
        return _json({"error": "url is required"}, 400)
    try:
        code = int(request.query_params.get("status", "302"))
    except ValueError:
        code = 0
    if code not in HTTP_REDIRECT_STATUSES:
        return _json({"error": f"status must be one of {HTTP_REDIRECT_STATUSES}"}, 400)
    return Response(status_code=code, headers={"Location": url})


async def cookies_set(request: Request) -> Response:
    """Set one cookie per query parameter, then redirect to ``/cookies``."""
    response = RedirectResponse("/cookies", status_code=302)
    for key, value in request.query_params.multi_items():
        response.set_cookie(key, value, path="/", samesite=None)
    return response


async def cookies_list(request: Request) -> Response:
    """Return the cookies that arrived in the ``Cookie`` header."""
    return _json({"cookies": dict(request.cookies)})


async def cookies_delete(request: Request) -> Response:
    """Expire the cookies named by the query keys, then redirect to ``/cookies``."""
    response = RedirectResponse("/cookies", status_code=302)
    for key, _ in parse_qsl(request.url.query, keep_blank_values=True):
        response.delete_cookie(key, path="/", samesite=None)
    return response


async def set_cookie_attrs(request: Request) -> Response:
    """Several ``Set-Cookie`` headers exercising every attribute."""
    host = request.url.hostname or "localhost"
    response = _json({"ok": True})
    for value in (
        f"sid=abc123; Domain={host}; Path=/; Expires=Wed, 21 Oct 2099 07:28:00 GMT; "
        "Secure; HttpOnly; SameSite=Strict",
        "pref=dark; Path=/cookies; Max-Age=3600; SameSite=Lax",
        "session_only=yes; Path=/",
        "cross=1; Path=/; Secure; SameSite=None",
        "gone=1; Path=/; Max-Age=0",
    ):
        response.headers.append("set-cookie", value)
    return response


def _unauthorized(scheme_header: str, message: str = "Unauthorized") -> Response:
    return JSONResponse(
        {"authenticated": False, "error": message},
        status_code=401,
        headers={"WWW-Authenticate": scheme_header},
    )


async def basic_auth(request: Request) -> Response:
    """200 for the right Basic credentials, otherwise 401 with a Basic challenge."""
    user, password = request.path_params["user"], request.path_params["password"]
    challenge = 'Basic realm="requester"'
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "basic":
        return _unauthorized(challenge)
    try:
        sent_user, _, sent_password = base64.b64decode(token.strip()).decode("utf-8").partition(":")
    except ValueError, UnicodeDecodeError:
        return _unauthorized(challenge)
    if not (hmac.compare_digest(sent_user, user) and hmac.compare_digest(sent_password, password)):
        return _unauthorized(challenge)
    return _json({"authenticated": True, "user": user})


async def bearer(request: Request) -> Response:
    """200 for any ``Authorization: Bearer <token>``, otherwise 401."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return _unauthorized('Bearer realm="requester"')
    return _json({"authenticated": True, "token": token.strip()})


_DIGEST_HASHES: dict[str, tuple[str, bool]] = {
    "MD5": ("md5", False),
    "MD5-SESS": ("md5", True),
    "SHA-256": ("sha256", False),
    "SHA-256-SESS": ("sha256", True),
}
_DIGEST_CANONICAL = {
    "MD5": "MD5",
    "MD5-SESS": "MD5-sess",
    "SHA-256": "SHA-256",
    "SHA-256-SESS": "SHA-256-sess",
}
_DIGEST_SECRET = b"requester-test-digest-secret"
_DIGEST_OPAQUE = "5ccc069c403ebaf9f0171e9517f40e41"


def _make_nonce() -> str:
    stamp = f"{int(time.time()):x}"
    mac = hmac.new(_DIGEST_SECRET, stamp.encode(), hashlib.sha256).hexdigest()[:32]
    return stamp + mac


def _nonce_valid(nonce: str) -> bool:
    stamp, mac = nonce[:-32], nonce[-32:]
    expected = hmac.new(_DIGEST_SECRET, stamp.encode(), hashlib.sha256).hexdigest()[:32]
    return bool(stamp) and hmac.compare_digest(mac, expected)


def _parse_digest(header: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for match in re.finditer(r'(\w+)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s,]+))', header):
        out[match.group(1).lower()] = (
            match.group(2) if match.group(2) is not None else match.group(3)
        )
    return out


async def digest_auth(request: Request) -> Response:
    """RFC 7616 Digest auth: MD5/SHA-256, ``-sess``, qop auth/auth-int (``none``: no ``-sess``)."""
    qop = request.path_params["qop"].lower()
    user, password = request.path_params["user"], request.path_params["password"]
    algorithm = request.path_params["algorithm"].upper()
    if qop not in ("auth", "auth-int", "none") or algorithm not in _DIGEST_HASHES:
        return _json({"error": "unsupported qop or algorithm"}, 404)
    hash_name, session = _DIGEST_HASHES[algorithm]
    if session and qop == "none":
        return _json({"error": "-sess algorithms require qop"}, 404)

    def h(data: str | bytes) -> str:
        raw = data.encode() if isinstance(data, str) else data
        return hashlib.new(hash_name, raw).hexdigest()

    parts = [
        'realm="requester"',
        f'nonce="{_make_nonce()}"',
        f'opaque="{_DIGEST_OPAQUE}"',
        f"algorithm={_DIGEST_CANONICAL[algorithm]}",
    ]
    if qop != "none":
        parts.append(f'qop="{qop}"')
    challenge = "Digest " + ", ".join(parts)

    header = request.headers.get("authorization", "")
    if not header.lower().startswith("digest "):
        return _unauthorized(challenge)
    p = _parse_digest(header[7:])
    nonce = p.get("nonce", "")
    if p.get("username") != user or not _nonce_valid(nonce) or p.get("realm") != "requester":
        return _unauthorized(challenge)
    if "algorithm" in p and p["algorithm"].upper() != algorithm:
        return _unauthorized(challenge)
    cnonce, nc, uri = p.get("cnonce", ""), p.get("nc", ""), p.get("uri", "")
    ha1 = h(f"{user}:requester:{password}")
    if session:
        ha1 = h(f"{ha1}:{nonce}:{cnonce}")
    if qop == "auth-int":
        ha2 = h(f"{request.method}:{uri}:{h(await request.body())}")
    else:
        ha2 = h(f"{request.method}:{uri}")
    if qop == "none":
        expected = h(f"{ha1}:{nonce}:{ha2}")
    else:
        if p.get("qop", "").lower() != qop:
            return _unauthorized(challenge)
        expected = h(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
    if not hmac.compare_digest(p.get("response", ""), expected):
        return _unauthorized(challenge)
    return _json({"authenticated": True, "user": user})


def _compressed(encoding: str, compressor: Callable[[bytes], bytes]) -> Callable[..., Any]:
    async def handler(request: Request) -> Response:
        payload = json.dumps(
            {"encoding": encoding, "compressed": True, "method": request.method}
        ).encode()
        return Response(
            compressor(payload),
            media_type="application/json",
            headers={"Content-Encoding": encoding},
        )

    return handler


def _zstd_compress(data: bytes) -> bytes:
    if _zstd is None:  # pragma: no cover
        raise RuntimeError("zstd is not available")
    return _zstd.compress(data)


def _random_bytes(request: Request, n: int) -> bytes:
    seed = request.query_params.get("seed")
    rng = random.Random(int(seed)) if seed is not None else random.Random()
    return rng.randbytes(n)


async def bytes_(request: Request) -> Response:
    """``n`` random bytes (``?seed=`` makes them reproducible)."""
    n = int(request.path_params["n"])
    return Response(_random_bytes(request, n), media_type="application/octet-stream")


async def stream_bytes(request: Request) -> Response:
    """Same as ``/bytes/{n}`` but chunked (``?chunk_size=``, default 1024)."""
    n = int(request.path_params["n"])
    chunk = max(1, int(request.query_params.get("chunk_size", "1024")))
    data = _random_bytes(request, n)

    async def gen() -> AsyncIterator[bytes]:
        for i in range(0, len(data), chunk):
            yield data[i : i + chunk]

    return StreamingResponse(gen(), media_type="application/octet-stream")


async def drip(request: Request) -> Response:
    """Send ``numbytes`` bytes spread evenly over ``duration`` seconds."""
    duration = float(request.query_params.get("duration", "2"))
    numbytes = max(1, int(request.query_params.get("numbytes", "10")))
    pause = duration / numbytes

    async def gen() -> AsyncIterator[bytes]:
        for _ in range(numbytes):
            yield b"*"
            await asyncio.sleep(pause)

    return StreamingResponse(gen(), media_type="application/octet-stream")


async def json_large(request: Request) -> Response:
    """A JSON array of roughly ``mb`` mebibytes (never smaller)."""
    target = int(float(request.query_params.get("mb", "1")) * 1024 * 1024)
    chunks: list[str] = ["["]
    size = 1
    for i in itertools.count():
        item = json.dumps(
            {
                "id": i,
                "name": f"item-{i}",
                "tags": ["alpha", "beta", "gamma"],
                "payload": "x" * 64,
                "nested": {"a": i, "b": i * 2, "c": None, "d": True},
            }
        )
        sep = "," if i else ""
        chunks.append(sep + item)
        size += len(sep) + len(item)
        if size + 1 >= target:
            break
    chunks.append("]")
    return Response("".join(chunks), media_type="application/json")


async def json_precision(request: Request) -> Response:
    """Raw JSON text with huge/precise numbers and duplicate keys."""
    return Response(PRECISION_JSON, media_type="application/json")


def _document(text: str, media_type: str) -> Callable[..., Any]:
    async def handler(request: Request) -> Response:
        return Response(text, media_type=media_type)

    return handler


def _image(data: bytes, media_type: str) -> Callable[..., Any]:
    async def handler(request: Request) -> Response:
        return Response(data, media_type=media_type)

    return handler


async def encoding(request: Request) -> Response:
    """Text encoded in ``{charset}`` with a matching ``charset`` parameter."""
    charset = request.path_params["charset"]
    for sample in ENCODING_SAMPLES:
        try:
            body = sample.encode(charset)
        except LookupError:
            return _json({"error": f"unknown charset {charset!r}"}, 404)
        except UnicodeEncodeError:
            continue
        return Response(body, headers={"Content-Type": f"text/plain; charset={charset}"})
    return _json({"error": f"cannot encode sample text as {charset!r}"}, 404)


async def headers_multi(request: Request) -> Response:
    """Repeated headers: ``Set-Cookie`` x3, ``Link`` x2, ``X-Dup`` x2."""
    response = _json({"ok": True})
    for name, value in (
        ("set-cookie", "a=1; Path=/"),
        ("set-cookie", "b=2; Path=/"),
        ("set-cookie", "c=3; Path=/"),
        ("link", '</next>; rel="next"'),
        ("link", '</last>; rel="last"'),
        ("x-dup", "first"),
        ("x-dup", "second"),
    ):
        response.headers.append(name, value)
    return response


async def headers_case(request: Request) -> Response:
    """Response headers written in mixed case (kept as-is on HTTP/1.1)."""
    response = _json({"ok": True})
    response.raw_headers.extend(
        [
            (b"X-Mixed-Case", b"Value-1"),
            (b"x-LOWER-and-UPPER", b"Value-2"),
            (b"ETag", b'"abc"'),
        ]
    )
    return response


async def no_content_type(request: Request) -> Response:
    """A JSON-looking body without a ``Content-Type`` header."""
    return Response(b'{"no": "content-type", "items": [1, 2, 3]}', media_type=None)


async def close(request: Request) -> Response:
    """Close the connection without sending any response (HTTP/1.1 only)."""
    transport = _ext(request).get("transport")
    if transport is None:
        return _json({"error": "/close is supported on the HTTP/1.1 server only"}, 501)
    transport.close()
    await asyncio.sleep(0)
    return Response(status_code=500)


def build_app() -> Starlette:
    """Create the Starlette test application."""
    any_method = ALL_METHODS
    routes = [
        Route("/echo", echo, methods=any_method),
        Route("/echo/{rest:path}", echo, methods=any_method),
        Route("/status/{code:int}", status, methods=any_method),
        Route("/delay/{ms:int}", delay, methods=any_method),
        Route("/redirect/{n:int}", redirect, methods=any_method),
        Route("/redirect-to", redirect_to, methods=any_method),
        Route("/absolute-redirect/{n:int}", absolute_redirect, methods=any_method),
        Route("/cookies/set", cookies_set, methods=any_method),
        Route("/cookies/delete", cookies_delete, methods=any_method),
        Route("/cookies", cookies_list, methods=any_method),
        Route("/set-cookie-attrs", set_cookie_attrs, methods=any_method),
        Route("/basic-auth/{user}/{password}", basic_auth, methods=any_method),
        Route("/digest-auth/{qop}/{user}/{password}/{algorithm}", digest_auth, methods=any_method),
        Route("/bearer", bearer, methods=any_method),
        Route("/gzip", _compressed("gzip", gzip.compress), methods=any_method),
        Route("/deflate", _compressed("deflate", zlib.compress), methods=any_method),
        Route("/brotli", _compressed("br", brotli.compress), methods=any_method),
        Route("/zstd", _compressed("zstd", _zstd_compress), methods=any_method),
        Route("/bytes/{n:int}", bytes_, methods=any_method),
        Route("/stream-bytes/{n:int}", stream_bytes, methods=any_method),
        Route("/drip", drip, methods=any_method),
        Route("/json/large", json_large, methods=any_method),
        Route("/json/precision", json_precision, methods=any_method),
        Route("/html", _document(HTML_TEXT, "text/html; charset=utf-8"), methods=any_method),
        Route("/xml", _document(XML_TEXT, "application/xml"), methods=any_method),
        Route("/text", _document(PLAIN_TEXT, "text/plain; charset=utf-8"), methods=any_method),
        Route(
            "/javascript",
            _document(JS_TEXT, "application/javascript"),
            methods=any_method,
        ),
        Route("/image/png", _image(base64.b64decode(PNG_B64), "image/png"), methods=any_method),
        Route("/image/jpeg", _image(base64.b64decode(JPEG_B64), "image/jpeg"), methods=any_method),
        Route("/image/svg", _image(SVG_TEXT.encode(), "image/svg+xml"), methods=any_method),
        Route("/encoding/{charset}", encoding, methods=any_method),
        Route("/headers-multi", headers_multi, methods=any_method),
        Route("/headers-case", headers_case, methods=any_method),
        Route("/no-content-type", no_content_type, methods=any_method),
        Route("/close", close, methods=any_method),
        *oauth.routes(),
    ]
    return Starlette(routes=routes)


# --------------------------------------------------------------------------- uvicorn glue


class _RecordingConnection(h11.Connection):
    """h11 connection that remembers the raw (original-case) headers of the last request."""

    last_raw_headers: list[tuple[bytes, bytes]]

    def next_event(self) -> Any:
        event = super().next_event()
        if isinstance(event, h11.Request):
            self.last_raw_headers = list(event.headers.raw_items())
        return event


class RecordingH11Protocol(H11Protocol):
    """uvicorn's h11 protocol that also exposes raw headers, transport and client cert."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.conn = _RecordingConnection(h11.SERVER, self.conn._max_incomplete_event_size)
        self.app = self._wrap(self.app)

    def _wrap(self, app: Any) -> Any:
        async def wrapped(scope: dict[str, Any], receive: Any, send: Any) -> None:
            if scope["type"] == "http":
                ext = scope.setdefault("extensions", {}).setdefault(EXT_KEY, {})
                ext["raw_headers"] = list(getattr(self.conn, "last_raw_headers", scope["headers"]))
                ext["transport"] = self.transport
                ext["client_cert_subject"] = self._client_cert_subject()
            await app(scope, receive, send)

        return wrapped

    def _client_cert_subject(self) -> str | None:
        ssl_object = self.transport.get_extra_info("ssl_object")
        if ssl_object is None:
            return None
        der = ssl_object.getpeercert(binary_form=True)
        if not der:
            return None
        return x509.load_der_x509_certificate(der).subject.rfc4514_string()


# --------------------------------------------------------------------------- running servers


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_port(port: int, timeout: float = SERVER_START_TIMEOUT) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 0.5):
            return
        time.sleep(0.05)
    raise TimeoutError(f"test server did not start on port {port}")


@dataclass(slots=True)
class RunningServer:
    """Handle of a running test server (all servers listen on 127.0.0.1 only)."""

    scheme: str
    host: str
    port: int
    http_version: str
    tls: TlsMaterial | None
    _stop: Callable[[], None]
    _thread: threading.Thread

    @property
    def base_url(self) -> str:
        """``scheme://host:port`` without a trailing slash."""
        return f"{self.scheme}://{self.host}:{self.port}"

    def url(self, path: str = "/") -> str:
        """Absolute URL for ``path`` (must start with ``/``; query string allowed)."""
        return self.base_url + path

    def _material(self) -> TlsMaterial:
        if self.tls is None:
            raise AttributeError("this server does not use TLS")
        return self.tls

    @property
    def ca_path(self) -> Path:
        """PEM file of the CA that signed the server certificate."""
        return self._material().ca_path

    @property
    def client_cert_path(self) -> Path:
        """Client certificate (PEM)."""
        return self._material().client_cert_path

    @property
    def client_key_path(self) -> Path:
        """Client private key (PEM, unencrypted)."""
        return self._material().client_key_path

    @property
    def client_pfx_path(self) -> Path:
        """Client certificate and key as PKCS#12."""
        return self._material().client_pfx_path

    @property
    def client_pfx_password(self) -> str:
        """Password of the PKCS#12 file."""
        return self._material().client_pfx_password

    def stop(self) -> None:
        """Shut the server down and join its thread."""
        self._stop()
        self._thread.join(timeout=10)


def start_http_server(
    tls: TlsMaterial | None = None, *, require_client_cert: bool = False, port: int = 0
) -> RunningServer:
    """Start the HTTP/1.1 server (uvicorn) in a background thread."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", port))
    sock.listen(128)
    actual_port = int(sock.getsockname()[1])
    config_kwargs: dict[str, Any] = {}
    if tls is not None:
        config_kwargs.update(
            ssl_certfile=str(tls.server_cert_path), ssl_keyfile=str(tls.server_key_path)
        )
        if require_client_cert:
            config_kwargs.update(ssl_ca_certs=str(tls.ca_path), ssl_cert_reqs=ssl.CERT_REQUIRED)
    config = uvicorn.Config(
        build_app(),
        http=RecordingH11Protocol,
        lifespan="off",
        log_level="warning",
        access_log=False,
        timeout_graceful_shutdown=1,
        **config_kwargs,
    )
    server = uvicorn.Server(config)

    def run() -> None:
        asyncio.run(server.serve(sockets=[sock]))

    thread = threading.Thread(target=run, name=f"test-server-{actual_port}", daemon=True)
    thread.start()
    deadline = time.monotonic() + SERVER_START_TIMEOUT
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("uvicorn test server failed to start")
        time.sleep(0.02)

    def stop() -> None:
        server.should_exit = True

    return RunningServer(
        scheme="https" if tls else "http",
        host="127.0.0.1",
        port=actual_port,
        http_version="1.1",
        tls=tls,
        _stop=stop,
        _thread=thread,
    )


def start_http2_server(tls: TlsMaterial, *, port: int = 0) -> RunningServer:
    """Start the HTTP/2-over-TLS server (hypercorn, ALPN ``h2``) in a background thread."""
    from hypercorn.asyncio import serve
    from hypercorn.config import Config

    port = port or _free_port()
    config = Config()
    config.bind = [f"127.0.0.1:{port}"]
    config.certfile = str(tls.server_cert_path)
    config.keyfile = str(tls.server_key_path)
    config.alpn_protocols = ["h2", "http/1.1"]
    config.loglevel = "WARNING"
    config.graceful_timeout = 1
    state: dict[str, Any] = {}
    ready = threading.Event()

    def run() -> None:
        async def main() -> None:
            state["loop"] = asyncio.get_running_loop()
            state["stop"] = asyncio.Event()
            ready.set()
            await serve(build_app(), config, shutdown_trigger=state["stop"].wait)  # type: ignore[arg-type]

        asyncio.run(main())

    thread = threading.Thread(target=run, name=f"test-http2-{port}", daemon=True)
    thread.start()
    if not ready.wait(SERVER_START_TIMEOUT):
        raise RuntimeError("hypercorn test server failed to start")
    _wait_for_port(port)

    def stop() -> None:
        state["loop"].call_soon_threadsafe(state["stop"].set)

    return RunningServer(
        scheme="https",
        host="127.0.0.1",
        port=port,
        http_version="2",
        tls=tls,
        _stop=stop,
        _thread=thread,
    )


# --------------------------------------------------------------------------- CLI


def main(argv: Sequence[str] | None = None) -> int:
    """Run the test server in the foreground (for manual UI checks)."""
    parser = argparse.ArgumentParser(prog="python -m tests.support.server", description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--tls", action="store_true", help="serve HTTPS with a throw-away CA")
    parser.add_argument("--mtls", action="store_true", help="HTTPS and require a client cert")
    parser.add_argument("--http2", action="store_true", help="HTTP/2 over TLS (hypercorn)")
    args = parser.parse_args(argv)

    tls: TlsMaterial | None = None
    with tempfile.TemporaryDirectory(prefix="requester-test-tls-") as tmp:
        if args.tls or args.mtls or args.http2:
            tls = build_tls_material(Path(tmp))
        if args.http2:
            assert tls is not None
            server = start_http2_server(tls, port=args.port)
        else:
            server = start_http_server(tls, require_client_cert=args.mtls, port=args.port)
        print(f"Serving {server.base_url} (HTTP/{server.http_version})", flush=True)
        if tls is not None:
            print(f"CA certificate:     {tls.ca_path}")
            if args.mtls:
                print(f"Client certificate: {tls.client_cert_path}")
                print(f"Client key:         {tls.client_key_path}")
                pfx_note = f"(password: {tls.client_pfx_password})"
                print(f"Client PFX:         {tls.client_pfx_path} {pfx_note}")
            print(flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
        finally:
            server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
