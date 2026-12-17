"""Locating the files of a request body (form-data file fields, the binary body).

The builder only checks that a file can be used (exists, is a regular file, may be opened) and
learns its size; the transport streams the content later from the absolute path returned here.
Error texts name the path **as the user wrote it** (``{{dir}}/a.txt``), never the resolved
value of a variable.
"""

import mimetypes
from dataclasses import dataclass
from pathlib import Path

from ..errors import ValidationError
from .contracts import BodyBuildContext

__all__ = ["DEFAULT_FILE_CONTENT_TYPE", "BodyFile", "guess_content_type", "locate_body_file"]

DEFAULT_FILE_CONTENT_TYPE = "application/octet-stream"


@dataclass(slots=True, frozen=True)
class BodyFile:
    """A usable body file: absolute ``path``, the ``name`` the user sees and its ``size``."""

    path: str
    name: str
    size: int


def guess_content_type(filename: str) -> str:
    """Media type by the file extension (``application/octet-stream`` when unknown)."""
    guessed, _encoding = mimetypes.guess_type(filename, strict=False)
    return guessed or DEFAULT_FILE_CONTENT_TYPE


def _fail(reason: str, src: str, where: str, *, details: str = "") -> ValidationError:
    return ValidationError(
        f"body file {reason}",
        user_message=f"The file '{src}' ({where}) {reason}.",
        details=details,
    )


def locate_body_file(src: str, ctx: BodyBuildContext, *, where: str) -> BodyFile:
    """Resolve ``src`` against the working directory and check that the file can be sent.

    ``where`` describes the place in the request for messages (``form-data field 'avatar'``,
    ``binary body``). Raises :class:`~requester.core.errors.ValidationError` for an empty or
    malformed path, a path outside the working directory (when that is forbidden), a missing
    file, a folder, something that is not a regular file and a file that cannot be opened.
    """
    text = ctx.resolve(src)
    if not text.strip():
        raise _fail("has an empty path", src, where)
    if any(ord(ch) < 32 for ch in text):
        raise _fail("has a path with control characters", src, where)
    try:
        base = ctx.working_directory if ctx.working_directory is not None else Path.cwd()
        raw = Path(text)
        candidate = raw if raw.is_absolute() else base / raw
        path = candidate.resolve()
        if not ctx.allow_outside_working_dir and not path.is_relative_to(base.resolve()):
            raise _fail("is outside the working directory", src, where)
        if not path.exists():
            raise _fail("was not found", src, where)
        if path.is_dir():
            raise _fail("is a folder, not a file", src, where)
        if not path.is_file():
            raise _fail("is not a regular file", src, where)
        size = path.stat().st_size
        with path.open("rb"):
            pass
    except PermissionError as exc:
        raise _fail("cannot be read: permission denied", src, where) from exc
    except (OSError, ValueError, RuntimeError) as exc:
        raise _fail("cannot be read", src, where, details=type(exc).__name__) from exc
    return BodyFile(path=str(path), name=candidate.name, size=size)
