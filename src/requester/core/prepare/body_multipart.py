"""``multipart/form-data`` bodies (the ``formdata`` mode).

Layout and escaping follow browsers and Postman: every part is ``--boundary``, a
``Content-Disposition: form-data; name="..."[; filename="..."]`` header, an optional
``Content-Type`` and the data. Names and file names are written as UTF-8 text in quotes
(RFC 7578 section 4.2; no ``filename*``) and ``"``, CR and LF in them are percent-encoded by
``core.http.body.multipart_part_head``, so a name can never inject a header. The ``Content-Type``
of a part comes from the user's resolved value, which is checked for control characters here.

Files are not read: parts reference them by absolute ``file_path`` and the transport streams
them. The exact size is the sum of part heads, data (file sizes come from ``stat``), CRLFs and
the closing boundary.
"""

import re
import secrets
from collections.abc import Callable

from ..errors import ValidationError
from ..http.body import multipart_boundary_line, multipart_part_head
from ..models import Body, BodyPayload, FormField, MultipartPart
from .body_files import guess_content_type, locate_body_file
from .contracts import BodyBuildContext, BuiltBody

__all__ = ["BoundaryFactory", "build_multipart", "random_boundary"]

type BoundaryFactory = Callable[[], str]

_BOUNDARY_RE = re.compile(r"[0-9A-Za-z'()+_,\-./:=?]{1,70}")
_TOKEN_RE = re.compile(r"[0-9A-Za-z!#$%&'*+.^_`|~-]+")
_ATTEMPTS = 8


def random_boundary() -> str:
    """Boundary in the style of Postman: 26 dashes and 24 random digits."""
    return "-" * 26 + "".join(secrets.choice("0123456789") for _ in range(24))


def _content_type_header(boundary: str) -> str:
    value = boundary if _TOKEN_RE.fullmatch(boundary) else f'"{boundary}"'
    return f"multipart/form-data; boundary={value}"


def _part_content_type(field: FormField, ctx: BodyBuildContext) -> str | None:
    if field.content_type is None:
        return None
    text = ctx.resolve(field.content_type).strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValidationError(
            "control character in a form-data content type",
            user_message=(
                f"The Content-Type of form-data field '{field.key}' contains a line break "
                "or another control character."
            ),
        )
    return text or None


def _collect_parts(
    body: Body, ctx: BodyBuildContext
) -> tuple[list[MultipartPart], list[int], list[str]]:
    """Parts of the enabled fields, the size of every part's data and warnings."""
    parts: list[MultipartPart] = []
    sizes: list[int] = []
    warnings: list[str] = []
    for field in body.formdata:
        if not field.enabled:
            continue
        name = ctx.resolve(field.key)
        content_type = _part_content_type(field, ctx)
        if field.type == "text":
            value = ctx.resolve(field.value)
            if ctx.trim_keys_values:
                name, value = name.strip(), value.strip()
            if not name and not value:
                continue
            data = value.encode("utf-8", errors="replace")
            parts.append(MultipartPart(name=name, content_type=content_type, data=data))
            sizes.append(len(data))
            continue
        if ctx.trim_keys_values:
            name = name.strip()
        if not field.src:
            warnings.append(f"Form-data field '{field.key}' has no file selected and was skipped")
            continue
        for src in field.src:
            file = locate_body_file(src, ctx, where=f"form-data field '{field.key}'")
            parts.append(
                MultipartPart(
                    name=name,
                    filename=file.name,
                    content_type=content_type or guess_content_type(file.name),
                    file_path=file.path,
                )
            )
            sizes.append(file.size)
    return parts, sizes, warnings


def build_multipart(
    body: Body, ctx: BodyBuildContext, boundary_factory: BoundaryFactory = random_boundary
) -> BuiltBody:
    """Build the multipart payload, its ``Content-Type`` and its exact size.

    ``boundary_factory`` makes the boundary (random by default, fixed in golden tests); it is
    asked again when a generated boundary happens to occur in an inline part. A body without any
    part is "no body".
    """
    parts, data_sizes, warnings = _collect_parts(body, ctx)
    if not parts:
        return BuiltBody(BodyPayload(), warnings=tuple(warnings))
    boundary = ""
    for _ in range(_ATTEMPTS):
        boundary = boundary_factory()
        if not _BOUNDARY_RE.fullmatch(boundary) or boundary.endswith(" "):
            raise ValidationError(f"invalid multipart boundary: {boundary!r}")
        marker = boundary.encode()
        if not any(marker in part.data for part in parts):
            break
    else:
        raise ValidationError(
            "no usable multipart boundary",
            user_message="Could not choose a multipart boundary that is not used in the fields.",
        )
    size = len(multipart_boundary_line(boundary, last=True))
    for part, data_size in zip(parts, data_sizes, strict=True):
        size += len(multipart_part_head(boundary, part)) + data_size + 2
    return BuiltBody(
        BodyPayload(kind="multipart", boundary=boundary, parts=parts),
        content_type=_content_type_header(boundary),
        size=size,
        warnings=tuple(warnings),
    )
