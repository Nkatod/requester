"""``SettingsService``: the single owner of the application settings at run time."""

import logging
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from requester.core.errors import RequesterError
from requester.core.models import AppSettings
from requester.core.settings import (
    LoadResult,
    SettingsStore,
    apply_patch,
    changed_sections,
    section_names,
)

__all__ = ["SettingsService"]

_log = logging.getLogger(__name__)
DEFAULT_SAVE_DELAY_MS = 300


class SettingsService(QObject):
    """Holds the current :class:`AppSettings`, saves changes and announces them.

    Use from the main thread only. ``update`` applies a nested patch, emits ``changed`` once
    per top-level section that really changed and schedules a debounced save; ``flush`` (called
    on exit) writes pending changes at once. Saving never raises: a failure is logged and
    reported through ``save_failed`` and the next change or ``flush`` retries.
    """

    changed = Signal(str)  # section name: "general", "editor", "appearance", "ui", ...
    save_failed = Signal(str)  # user-facing message

    def __init__(
        self,
        store: SettingsStore,
        *,
        save_delay_ms: int = DEFAULT_SAVE_DELAY_MS,
        parent: QObject | None = None,
    ) -> None:
        """Load the settings from ``store``.

        ``save_delay_ms`` is the debounce of the disk write; ``0`` saves synchronously.
        """
        super().__init__(parent)
        self._store = store
        self._save_delay_ms = save_delay_ms
        self._dirty = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(max(save_delay_ms, 0))
        self._timer.timeout.connect(self.flush)
        result: LoadResult = store.load()
        self._settings = result.settings
        self._load_warning = result.warning
        if result.warning:
            _log.warning("Settings: %s", result.warning)
        if result.created or result.warning:
            self._dirty = True
            if not self.flush():  # make settings.json exist; with defaults after a broken file
                # save_failed is emitted before anyone can subscribe: keep it readable here
                note = "The settings file could not be written; changes will not be saved."
                self._load_warning = f"{self._load_warning} {note}" if self._load_warning else note

    @property
    def load_warning(self) -> str | None:
        """User-facing start-up problem, else ``None``.

        An unusable settings file (moved to ``.bak``, defaults used) and/or a failed first write
        of ``settings.json``; ``save_failed`` is emitted before anyone can subscribe to it.
        """
        return self._load_warning

    @property
    def path(self) -> str:
        """Path of ``settings.json`` (for display)."""
        return str(self._store.path)

    def get(self) -> AppSettings:
        """A copy of the current settings; changing it does not change the service."""
        return self._settings.model_copy(deep=True)

    def update(self, patch: Mapping[str, Any]) -> None:
        """Merge ``patch`` (shaped like settings.json) into the settings.

        Raises:
            ValidationError: unknown keys or invalid values; nothing is changed then.
        """
        self._apply(apply_patch(self._settings, patch))

    def reset_section(self, section: str) -> None:
        """Restore one top-level section (``"ui"``, ``"proxy"`` ...) to its defaults."""
        if section not in section_names():
            raise KeyError(section)
        defaults = AppSettings()
        self._apply(self._settings.model_copy(update={section: getattr(defaults, section)}))

    def reset_ui(self) -> None:
        """Forget the saved window geometry and layout (``--reset-ui``)."""
        self.reset_section("ui")

    def flush(self) -> bool:
        """Write pending changes now. Returns ``False`` if the write failed."""
        self._timer.stop()
        if not self._dirty:
            return True
        try:
            self._store.save(self._settings)
        except RequesterError as exc:
            _log.error("Could not save settings: %s (%s)", exc.message, exc.details)
            self.save_failed.emit(exc.user_message)
            return False
        self._dirty = False
        return True

    def close(self) -> None:
        """Save pending changes; call before the application exits."""
        self.flush()

    def _apply(self, new: AppSettings) -> None:
        sections = changed_sections(self._settings, new)
        if not sections:
            return
        self._settings = new
        self._dirty = True
        if self._save_delay_ms <= 0:
            self.flush()
        else:
            self._timer.start()
        for section in sections:
            self.changed.emit(section)
