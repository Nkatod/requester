"""The standard :class:`~requester.core.prepare.BodyBuilder` (T-014b).

Modes:

* ``raw`` - the resolved text in UTF-8; ``Content-Type`` by the language (``json`` ->
  ``application/json``, ``xml`` -> ``application/xml``, ``text`` -> ``text/plain``,
  ``html`` -> ``text/html``, ``javascript`` -> ``application/javascript``). An empty text is "no
  body" (no ``Content-Type``; ``Content-Length: 0`` still follows the method rules);
* ``urlencoded`` - enabled rows as ``key=value`` joined with ``&``; keys and values are
  percent-encoded as UTF-8 (everything except ``A-Za-z0-9-._~``, a space is ``%20``, a literal
  ``%`` is ``%25``) - what Postman sends. No enabled rows is "no body";
* ``formdata`` - multipart, see :mod:`.body_multipart`;
* ``binary`` - the file streamed from disk; ``Content-Type`` by the extension
  (``application/octet-stream`` when unknown); no file selected is "no body" with a warning.

Every string of the model goes through ``ctx.resolve``; disabled rows are skipped;
``trim_keys_values`` strips resolved keys and values of urlencoded rows and form-data fields.
"""

from collections.abc import Mapping
from urllib.parse import quote

from ..errors import ValidationError
from ..models import Body, BodyPayload, RawLanguage
from .body_files import guess_content_type, locate_body_file
from .body_multipart import BoundaryFactory, build_multipart, random_boundary
from .contracts import BodyBuildContext, BuiltBody

__all__ = ["RAW_CONTENT_TYPES", "StandardBodyBuilder", "urlencode_component"]

RAW_CONTENT_TYPES: Mapping[RawLanguage, str] = {
    "text": "text/plain",
    "json": "application/json",
    "xml": "application/xml",
    "html": "text/html",
    "javascript": "application/javascript",
}


def urlencode_component(text: str) -> str:
    """Percent-encode one key or value of an urlencoded body (UTF-8, ``%20`` for a space)."""
    return quote(text, safe="", errors="replace")


class StandardBodyBuilder:
    """Builds the body of every mode; ``boundary_factory`` fixes the multipart boundary."""

    def __init__(self, boundary_factory: BoundaryFactory = random_boundary) -> None:
        self._boundary_factory = boundary_factory

    def build(self, body: Body, ctx: BodyBuildContext) -> BuiltBody:
        """Build the payload for ``body`` (``none`` gives an empty payload)."""
        match body.mode:
            case "none":
                return BuiltBody(BodyPayload())
            case "raw":
                return self._raw(body, ctx)
            case "urlencoded":
                return self._urlencoded(body, ctx)
            case "formdata":
                return build_multipart(body, ctx, self._boundary_factory)
            case "binary":
                return self._binary(body, ctx)
            case _:
                raise ValidationError(f"unsupported body mode {body.mode!r}")

    @staticmethod
    def _raw(body: Body, ctx: BodyBuildContext) -> BuiltBody:
        text = ctx.resolve(body.raw)
        if not text:
            return BuiltBody(BodyPayload())
        data = text.encode("utf-8", errors="replace")
        return BuiltBody(
            BodyPayload(kind="bytes", data=data),
            content_type=RAW_CONTENT_TYPES[body.raw_language],
            size=len(data),
        )

    @staticmethod
    def _urlencoded(body: Body, ctx: BodyBuildContext) -> BuiltBody:
        pairs: list[str] = []
        for row in body.urlencoded:
            if not row.enabled:
                continue
            key, value = ctx.resolve(row.key), ctx.resolve(row.value)
            if ctx.trim_keys_values:
                key, value = key.strip(), value.strip()
            if not key and not value:
                continue
            pairs.append(f"{urlencode_component(key)}={urlencode_component(value)}")
        if not pairs:
            return BuiltBody(BodyPayload())
        data = "&".join(pairs).encode("ascii")
        return BuiltBody(
            BodyPayload(kind="bytes", data=data),
            content_type="application/x-www-form-urlencoded",
            size=len(data),
        )

    @staticmethod
    def _binary(body: Body, ctx: BodyBuildContext) -> BuiltBody:
        if not body.binary_src or not body.binary_src.strip():
            return BuiltBody(
                BodyPayload(), warnings=("The binary body has no file selected; nothing was sent",)
            )
        file = locate_body_file(body.binary_src, ctx, where="binary body")
        return BuiltBody(
            BodyPayload(kind="file", file_path=file.path),
            content_type=guess_content_type(file.name),
            size=file.size,
        )
