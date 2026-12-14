"""Reading and atomically writing ``.local/cookies.json`` (docs/DATA_MODEL.md section 5)."""

import json
import logging
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from pydantic import ValidationError as PydanticValidationError

from ..errors import MigrationError, StorageError
from ..models import CookieData

__all__ = ["COOKIES_SCHEMA", "load_cookies", "save_cookies"]

COOKIES_SCHEMA = "requester.cookies/1"
_SCHEMA_PREFIX = "requester.cookies/"

_log = logging.getLogger(__name__)


def load_cookies(path: Path) -> list[CookieData]:
    """Read the cookie file. A missing file is an empty jar.

    Entries that do not match the model are skipped (a warning with their count is logged).

    Raises:
        StorageError: the file cannot be read or is not a cookie file.
        MigrationError: the file has a newer schema version than this build understands.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise StorageError(
            "Cannot read the cookie file",
            path=path,
            user_message="Could not read the cookie file.",
            details=type(exc).__name__,
        ) from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise StorageError(
            "The cookie file is not valid JSON",
            path=path,
            user_message="The cookie file is damaged.",
        ) from None
    schema = data.get("schema") if isinstance(data, dict) else None
    entries = data.get("cookies") if isinstance(data, dict) else None
    if not isinstance(schema, str) or not schema.startswith(_SCHEMA_PREFIX):
        raise StorageError(
            "Not a cookie file", path=path, user_message="The cookie file has an unknown format."
        )
    if schema != COOKIES_SCHEMA:
        raise MigrationError(
            f"Unsupported cookie file schema {schema!r}",
            path=path,
            user_message="The cookie file was written by a newer version of Requester.",
        )
    if not isinstance(entries, list):
        raise StorageError(
            "The cookie list is missing",
            path=path,
            user_message="The cookie file is damaged.",
        )
    cookies: list[CookieData] = []
    skipped = 0
    for entry in entries:
        try:
            cookies.append(CookieData.model_validate(entry))
        except PydanticValidationError:
            skipped += 1
    if skipped:
        _log.warning("Skipped %d invalid entries of the cookie file %s", skipped, path.name)
    return cookies


def save_cookies(path: Path, cookies: Iterable[CookieData]) -> None:
    """Write ``cookies`` atomically (temporary file in the same folder, fsync, then replace).

    Raises:
        StorageError: the file cannot be written; the previous file stays intact.
    """
    payload = {
        "schema": COOKIES_SCHEMA,
        "cookies": [c.model_dump(mode="json", by_alias=True) for c in cookies],
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    tmp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=path.name + ".",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_name = tmp.name
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        Path(tmp_name).replace(path)
        tmp_name = None
    except OSError as exc:
        raise StorageError(
            "Cannot write the cookie file",
            path=path,
            user_message="Could not save the cookie file.",
            details=type(exc).__name__,
        ) from None
    finally:
        if tmp_name is not None:
            Path(tmp_name).unlink(missing_ok=True)
