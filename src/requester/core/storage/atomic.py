"""Atomic file writes and change stamps (docs/ARCHITECTURE.md section 7).

A write goes ``<name>.<pid>.tmp`` -> ``fsync`` -> ``os.replace``, so a crash or an exception in
the middle never leaves a half-written target. The previous version of the target is kept as
``<name>.bak``.
"""

import contextlib
import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from ..errors import StorageError

__all__ = [
    "FileStamp",
    "atomic_write_bytes",
    "backup_path",
    "copy_durable",
    "is_json",
    "read_bytes",
    "replace_file",
    "stat_stamp",
]

_log = logging.getLogger(__name__)

_BOM = b"\xef\xbb\xbf"
_REPLACE_ATTEMPTS = 5


@dataclass(slots=True, frozen=True)
class FileStamp:
    """What identifies a version of a file on disk: modification time (ns) and size."""

    mtime_ns: int
    size: int


def stat_stamp(path: Path) -> FileStamp | None:
    """Return the current stamp of ``path`` or ``None`` when it does not exist."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StorageError(
            f"Cannot stat {path.name}", path=path, user_message="Cannot access the file."
        ) from exc
    return FileStamp(st.st_mtime_ns, st.st_size)


def backup_path(path: Path) -> Path:
    """Path of the ``.bak`` file that holds the previous version of ``path``."""
    return path.with_name(path.name + ".bak")


def read_bytes(path: Path) -> bytes:
    """Read a whole file (a UTF-8 BOM added by editors is stripped)."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise StorageError(
            f"Cannot read {path.name}", path=path, user_message="Cannot read the file."
        ) from exc
    return data.removeprefix(_BOM)


def atomic_write_bytes(path: Path, data: bytes, *, backup: bool = True) -> None:
    """Write ``data`` to ``path`` atomically; keep the previous version in ``<path>.bak``.

    For ``.json`` targets the previous version only becomes the ``.bak`` if it parses;
    otherwise it is saved as ``<path>.corrupt`` and the old ``.bak`` stays.

    Raises:
        StorageError: the file system refused the operation. The target is untouched then.
            Other exceptions raised mid-write propagate unchanged, also with the target intact.
    """
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if backup:
            _make_backup(path)
        replace_file(tmp, path)
        _fsync_dir(path.parent)
    except OSError as exc:
        _discard(tmp)
        raise StorageError(
            f"Cannot write {path.name}", path=path, user_message="Cannot save the file."
        ) from exc
    except BaseException:
        _discard(tmp)
        raise


def replace_file(src: Path, dst: Path) -> None:
    """``os.replace`` with a short retry on Windows (antivirus/indexers briefly lock files)."""
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            src.replace(dst)
        except PermissionError:
            if sys.platform != "win32" or attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(0.02 * (attempt + 1))
        else:
            return


def _make_backup(path: Path) -> None:
    """Keep the current ``path`` as ``.bak`` (best effort: never blocks saving).

    A ``.json`` file that does not parse (hand-edited, truncated) must not replace the last
    good ``.bak``; it is kept as ``<name>.corrupt`` instead. So a save never destroys the last
    good backup, with or without ``overwrite``.
    """
    try:
        current = path.read_bytes()
    except FileNotFoundError:
        return
    except OSError:
        _log.warning("Could not read %s to back it up", path.name)
        return
    if path.suffix == ".json" and not is_json(current):
        _log.warning(
            "%s is not valid JSON: the previous .bak is kept, a .corrupt copy is made", path.name
        )
        target = path.with_name(path.name + ".corrupt")
    else:
        target = backup_path(path)
    _copy_bytes(target, current)


def copy_durable(src: Path, dst: Path) -> None:
    """Best-effort durable copy of ``src`` to ``dst`` (tmp -> fsync -> replace); logs failures."""
    try:
        data = src.read_bytes()
    except OSError:
        _log.warning("Could not read %s to copy it", src.name)
        return
    _copy_bytes(dst, data)


def _copy_bytes(dst: Path, data: bytes) -> None:
    tmp = dst.with_name(f"{dst.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file(tmp, dst)
    except OSError:
        _log.warning("Could not write the copy %s", dst.name)
        _discard(tmp)


def is_json(data: bytes) -> bool:
    """Does ``data`` parse as JSON (a UTF-8 BOM is ignored)?"""
    try:
        json.loads(data.removeprefix(_BOM))
    except ValueError, RecursionError:
        return False
    return True


def _discard(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _log.warning("Could not remove the temporary file %s", path.name)


def _fsync_dir(directory: Path) -> None:
    """Persist the rename itself (POSIX only; Windows cannot open directories)."""
    if sys.platform == "win32":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        with contextlib.suppress(OSError):
            os.fsync(fd)
    finally:
        os.close(fd)
