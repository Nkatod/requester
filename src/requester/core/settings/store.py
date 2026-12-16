"""Loading and saving ``settings.json`` (docs/DATA_MODEL.md section 2.10.2).

Loading never fails: a missing file gives the defaults, a broken one is moved to
``settings.json.bak`` and replaced by the defaults together with a warning. Saving is atomic
(temporary file, ``fsync``, ``os.replace``), so a crash leaves either the old or the new file.
"""

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from ..errors import RequesterError, StorageError, ValidationError
from ..models import AppSettings, from_json, to_json
from .migrations import migrate_settings

__all__ = ["SETTINGS_FILE_NAME", "LoadResult", "SettingsStore"]

SETTINGS_FILE_NAME = "settings.json"

_log = logging.getLogger(__name__)


@dataclass(slots=True, frozen=True)
class LoadResult:
    """Outcome of :meth:`SettingsStore.load`."""

    settings: AppSettings
    created: bool = False  # the file did not exist, defaults are used
    warning: str | None = None  # user-facing text when the file was unusable
    backup_path: Path | None = None  # where the broken file was moved to, if it was


class SettingsStore:
    """Reads and writes one ``settings.json``."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        """Location of the settings file."""
        return self._path

    @property
    def backup_path(self) -> Path:
        """Where a broken settings file is moved to (``settings.json.bak``)."""
        return self._path.with_name(self._path.name + ".bak")

    def load(self) -> LoadResult:
        """Read the settings; fall back to the defaults when the file is missing or broken."""
        try:
            raw = self._path.read_bytes()
        except FileNotFoundError:
            return LoadResult(AppSettings(), created=True)
        except OSError as exc:
            _log.warning("Cannot read %s: %s", self._path, exc)
            return LoadResult(
                AppSettings(),
                warning=f"Could not read the settings file ({self._path.name}); "
                "default settings are used.",
            )
        try:
            return LoadResult(self._parse(raw))
        except RequesterError as exc:
            reason = exc.user_message
            _log.warning("Unusable settings file %s: %s", self._path, exc.message or reason)
        backup = self._move_to_backup()
        saved = f" A copy was kept as {backup.name}." if backup else ""
        return LoadResult(
            AppSettings(),
            warning=f"The settings file was unusable ({reason}); defaults are used.{saved}",
            backup_path=backup,
        )

    def save(self, settings: AppSettings) -> None:
        """Write ``settings`` atomically.

        Raises:
            StorageError: the file could not be written (the old file stays intact).
        """
        text = to_json(settings)
        tmp = self._path.with_name(self._path.name + ".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with tmp.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            tmp.replace(self._path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise StorageError(
                f"Cannot write {self._path}",
                path=self._path,
                user_message="Could not save the settings.",
                details=str(exc),
            ) from exc

    @staticmethod
    def _parse(raw: bytes) -> AppSettings:
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except ValueError as exc:  # includes UnicodeDecodeError and JSONDecodeError
            raise ValidationError(
                "Invalid JSON",
                user_message="the file is not valid JSON",
                details=str(exc),
            ) from None
        if not isinstance(data, dict):
            raise ValidationError(
                "Settings root is not an object", user_message="the file is not a JSON object"
            )
        data = migrate_settings(data)
        return from_json(json.dumps(data), AppSettings)

    def _move_to_backup(self) -> Path | None:
        backup = self.backup_path
        try:
            self._path.replace(backup)
        except OSError as exc:
            _log.warning("Cannot back up %s: %s", self._path, exc)
            return None
        return backup
