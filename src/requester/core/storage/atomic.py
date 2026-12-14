"""Atomic file writes and change stamps (docs/ARCHITECTURE.md section 7).

A write goes ``<name>.<pid>.tmp`` -> ``fsync`` -> ``os.replace``, so a crash or an exception in
the middle never leaves a half-written target. The previous version of the target is kept as
``<name>.bak``.
"""

import contextlib
import logging
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from ..errors import StorageError

__all__ = [
    "FileStamp",
    "atomic_write_bytes",
    "backup_path",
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
    """Copy the current ``path`` to ``.bak`` (best effort: never blocks saving)."""
    if not path.exists():
        return
    bak = backup_path(path)
    bak_tmp = bak.with_name(f"{bak.name}.{os.getpid()}.tmp")
    try:
        shutil.copyfile(path, bak_tmp)
        replace_file(bak_tmp, bak)
    except OSError:
        _log.warning("Could not update the backup of %s", path.name)
        _discard(bak_tmp)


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
