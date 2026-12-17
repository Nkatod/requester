"""The "displayed" version of a prepared request: safe for the console and the history.

A :class:`PreparedRequest` carries real secrets (``Authorization``, cookies, tokens in the URL,
secret variables substituted into the body). :func:`build_display` produces a copy of it in
which they are masked, using the rules of :class:`~requester.core.history.Masker`:

* values of ``Authorization``, ``Proxy-Authorization``, ``Cookie`` and ``Set-Cookie`` headers,
  the user-info password of the URL and the query parameters ``token``, ``access_token``,
  ``client_secret``, ``password`` are replaced by ``***``;
* every occurrence of a known secret value (secret variables, secret fields of the auth config,
  tokens registered by the auth applier) is replaced, in the URL, headers and body.

The body is shown as a text preview (at most :data:`DISPLAY_BODY_LIMIT` characters); files are
shown by name, binary data by size.
"""

from dataclasses import dataclass
from pathlib import Path

from ..history.masking import Masker
from ..models import BodyPayload, MultipartPart, PreparedRequest

__all__ = ["DISPLAY_BODY_LIMIT", "DisplayRequest", "build_display"]

DISPLAY_BODY_LIMIT = 16 * 1024
"""Characters of the body kept in the displayed request (as for response previews)."""

_MARGIN = 64 * 1024  # look this far past the limit so that a secret at the cut is masked whole
_BINARY_PROBE = 8192


@dataclass(slots=True, frozen=True)
class DisplayRequest:
    """A request as it may be shown and stored: every secret masked.

    ``body`` is a text preview (``None`` without a body); ``body_size`` the full size in bytes
    when known; ``body_truncated`` tells whether the preview is cut.
    """

    method: str
    url: str
    headers: list[tuple[str, str]]
    body: str | None = None
    body_size: int | None = None
    body_truncated: bool = False
    auth_source: str | None = None


def _decode(data: bytes) -> str | None:
    """Text of ``data`` or ``None`` if it looks binary."""
    if b"\x00" in data[:_BINARY_PROBE]:
        return None
    return data.decode("utf-8", errors="replace")


def _part_text(part: MultipartPart, masker: Masker) -> str:
    disposition = f'Content-Disposition: form-data; name="{masker.text(part.name)}"'
    if part.filename is not None:
        disposition += f'; filename="{masker.text(part.filename)}"'
    lines = [disposition]
    if part.content_type:
        lines.append(f"Content-Type: {masker.text(part.content_type)}")
    if part.file_path is not None:
        content = f"<file: {Path(part.file_path).name}>"
    else:
        text = _decode(part.data[: DISPLAY_BODY_LIMIT + _MARGIN])
        content = f"<binary data, {len(part.data)} bytes>" if text is None else masker.text(text)
    return "\r\n".join(lines) + "\r\n\r\n" + content


def _multipart_text(payload: BodyPayload, masker: Masker) -> str:
    boundary = payload.boundary or ""
    chunks = [f"--{boundary}\r\n{_part_text(part, masker)}\r\n" for part in payload.parts]
    return "".join(chunks) + f"--{boundary}--\r\n"


def _body_preview(payload: BodyPayload, masker: Masker) -> tuple[str | None, bool]:
    match payload.kind:
        case "none":
            return None, False
        case "file":
            name = Path(payload.file_path).name if payload.file_path else ""
            return f"<file: {name}>", False
        case "bytes":
            data = payload.data
            text = _decode(data[: DISPLAY_BODY_LIMIT + _MARGIN])
            if text is None:
                return f"<binary data, {len(data)} bytes>", False
            masked = masker.text(text)
            cut = len(data) > DISPLAY_BODY_LIMIT + _MARGIN or len(masked) > DISPLAY_BODY_LIMIT
            return masked[:DISPLAY_BODY_LIMIT], cut
        case "multipart":
            masked = _multipart_text(payload, masker)
            return masked[:DISPLAY_BODY_LIMIT], len(masked) > DISPLAY_BODY_LIMIT


def build_display(
    prepared: PreparedRequest, secrets: list[str], *, body_size: int | None = None
) -> DisplayRequest:
    """Return the masked, displayable version of ``prepared``.

    ``secrets`` are the values to mask besides the sensitive headers and URL parameters.
    ``prepared`` is not modified.
    """
    masker = Masker(secrets)
    preview, truncated = _body_preview(prepared.body, masker)
    return DisplayRequest(
        method=prepared.method,
        url=masker.url(masker.text(prepared.url)),  # secrets first: redact_url cuts at '@'
        headers=masker.headers(prepared.headers),
        body=preview,
        body_size=body_size,
        body_truncated=truncated,
        auth_source=prepared.auth_source,
    )
