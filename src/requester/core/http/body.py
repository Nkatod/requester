"""Request bodies: turning a :class:`~requester.core.models.BodyPayload` into a byte stream.

The stream is asynchronous, reads files in a worker thread (the event loop is never blocked by
disk I/O), knows its size up front (so ``Content-Length`` can be set and no chunked encoding is
needed) and remembers the first :data:`PREVIEW_LIMIT` bytes that went out for ``SentRequest``.

The ``multipart/form-data`` layout is the one browsers and Postman use: every part starts with
``--boundary`` and ``Content-Disposition: form-data; name="..."[; filename="..."]`` (quotes,
CR and LF in names are percent-encoded), an optional ``Content-Type``, an empty line, the data
and CRLF; the body ends with ``--boundary--`` and CRLF. :func:`multipart_chunks` is public so that
``core.prepare`` can build golden bytes with the same code.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx2

from ..errors import TransportError, TransportErrorKind, ValidationError
from ..models import BodyPayload, MultipartPart

__all__ = [
    "PREVIEW_LIMIT",
    "PreparedBody",
    "multipart_boundary_line",
    "multipart_chunks",
    "multipart_part_head",
]

PREVIEW_LIMIT = 16 * 1024
_CHUNK = 256 * 1024
_CRLF = b"\r\n"


def _quote(value: str) -> str:
    return value.replace("\r", "%0D").replace("\n", "%0A").replace('"', "%22")


def multipart_boundary_line(boundary: str, *, last: bool = False) -> bytes:
    """``--boundary`` (or ``--boundary--`` for the last one) followed by CRLF."""
    return f"--{boundary}{'--' if last else ''}\r\n".encode()


def multipart_part_head(boundary: str, part: MultipartPart) -> bytes:
    """Boundary line, part headers and the empty line that precedes the data."""
    disposition = f'Content-Disposition: form-data; name="{_quote(part.name)}"'
    if part.filename is not None:
        disposition += f'; filename="{_quote(part.filename)}"'
    lines = [disposition]
    if part.content_type:
        lines.append(f"Content-Type: {part.content_type}")
    return multipart_boundary_line(boundary) + "\r\n".join(lines).encode() + _CRLF + _CRLF


def multipart_chunks(boundary: str, parts: list[MultipartPart]) -> Iterator[bytes]:
    """Yield the multipart body for in-memory parts (file parts are read in full)."""
    for part in parts:
        yield multipart_part_head(boundary, part)
        if part.file_path is not None:
            yield Path(part.file_path).read_bytes()
        else:
            yield part.data
        yield _CRLF
    yield multipart_boundary_line(boundary, last=True)


def _file_error(path: str, exc: OSError) -> TransportError:
    return TransportError(
        TransportErrorKind.OTHER,
        "cannot read body file",
        user_message=f"Could not read the file {Path(path).name!r} for the request body.",
        details=f"{type(exc).__name__}: {exc.strerror or ''}".rstrip(": ") + f"\npath: {path}",
    )


def _file_size(path: str) -> int:
    try:
        return Path(path).stat().st_size
    except OSError as exc:
        raise _file_error(path, exc) from exc


class _BodyStream(httpx2.AsyncByteStream):
    """Single-use stream over a prepared body that records a preview of what it yields."""

    def __init__(self, body: PreparedBody) -> None:
        self._body = body
        self.preview = bytearray()
        self.sent = 0

    def _record(self, chunk: bytes) -> None:
        self.sent += len(chunk)
        room = PREVIEW_LIMIT - len(self.preview)
        if room > 0:
            self.preview.extend(chunk[:room])

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._body._chunks():
            self._record(chunk)
            yield chunk

    async def aclose(self) -> None:
        """Nothing to release: files are closed as soon as their iteration ends."""


class PreparedBody:
    """A body ready to be sent: known ``size`` and :meth:`open` for (re)creating the stream."""

    def __init__(self, payload: BodyPayload) -> None:
        self.payload = payload
        self._heads: list[bytes] = []
        self._part_sizes: list[int] = []
        self._tail = b""
        match payload.kind:
            case "none":
                self.size = 0
            case "bytes":
                self.size = len(payload.data)
            case "file":
                if payload.file_path is None:
                    raise ValidationError("file body without file_path")
                self.size = _file_size(payload.file_path)
            case "multipart":
                if not payload.boundary:
                    raise ValidationError("multipart body without boundary")
                self.size = self._measure_multipart(payload.boundary, payload.parts)

    def _measure_multipart(self, boundary: str, parts: list[MultipartPart]) -> int:
        total = 0
        for part in parts:
            head = multipart_part_head(boundary, part)
            size = _file_size(part.file_path) if part.file_path is not None else len(part.data)
            self._heads.append(head)
            self._part_sizes.append(size)
            total += len(head) + size + len(_CRLF)
        self._tail = multipart_boundary_line(boundary, last=True)
        return total + len(self._tail)

    @property
    def is_empty(self) -> bool:
        """No body at all (``kind == "none"``)."""
        return self.payload.kind == "none"

    def open(self) -> _BodyStream | None:
        """A fresh stream, or ``None`` when there is no body."""
        return None if self.is_empty else _BodyStream(self)

    async def _chunks(self) -> AsyncIterator[bytes]:
        payload = self.payload
        match payload.kind:
            case "bytes":
                data = payload.data
                for i in range(0, len(data), _CHUNK):
                    yield data[i : i + _CHUNK]
            case "file":
                assert payload.file_path is not None
                async for chunk in _read_file(payload.file_path):
                    yield chunk
            case "multipart":
                for head, part in zip(self._heads, payload.parts, strict=True):
                    yield head
                    if part.file_path is not None:
                        async for chunk in _read_file(part.file_path):
                            yield chunk
                    elif part.data:
                        yield part.data
                    yield _CRLF
                yield self._tail
            case _:
                return


async def _read_file(path: str) -> AsyncIterator[bytes]:
    try:
        handle = await asyncio.to_thread(Path(path).open, "rb")
    except OSError as exc:
        raise _file_error(path, exc) from exc
    try:
        while chunk := await asyncio.to_thread(handle.read, _CHUNK):
            yield chunk
    except OSError as exc:
        raise _file_error(path, exc) from exc
    finally:
        await asyncio.shield(asyncio.to_thread(handle.close))
