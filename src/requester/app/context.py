"""``AppContext``: builds the application services in order and closes them at exit."""

import logging
from pathlib import Path

import requester
from requester.app.errors import ErrorReporter
from requester.app.logging_setup import LoggingHandle, setup_logging
from requester.app.paths import AppPaths
from requester.app.services.settings_service import SettingsService
from requester.core.errors import StorageError
from requester.core.settings import SettingsStore

__all__ = ["AppContext"]

_log = logging.getLogger(__name__)


class AppContext:
    """Everything the UI needs from the application layer, created once per run.

    Start-up order: directories, logging, error hooks, settings. ``close`` undoes it in the
    reverse order and may be called more than once. Later tasks add the executor, the
    workspace and the other services here (docs/ARCHITECTURE.md sections 3 and 5).

    Attributes:
        paths: directories of this run.
        workspace_dir: workspace to open: ``--workspace``, else ``last_workspace`` from the
            settings, else the default workspace. It is not created here.
        logging: the installed log handlers (and the redaction filter for secret values).
        error_reporter: unhandled-exception hooks; the UI subscribes to ``unhandled_error``.
        settings: the settings service.
    """

    def __init__(
        self,
        paths: AppPaths,
        *,
        workspace: Path | None = None,
        log_level: int | str = logging.INFO,
        console_log: bool = False,
        reset_ui: bool = False,
        install_hooks: bool = True,
    ) -> None:
        """Create the services.

        Args:
            paths: where settings, data and logs live (``resolve_paths`` or ``AppPaths.under``).
            workspace: the ``--workspace`` argument.
            log_level: level of the ``requester`` loggers.
            console_log: also log to stderr (development runs).
            reset_ui: forget the saved window geometry and layout (``--reset-ui``).
            install_hooks: hook ``sys.excepthook`` and ``threading.excepthook``.

        Raises:
            StorageError: the directories cannot be created.
        """
        self._closed = False
        self.paths = paths
        try:
            paths.ensure_dirs()
        except OSError as exc:
            raise StorageError(
                f"Cannot create application directories: {exc}",
                user_message="Could not create the application data folders.",
                details=str(exc),
            ) from exc
        self.logging: LoggingHandle = setup_logging(
            paths.log_file, level=log_level, console=console_log
        )
        self.error_reporter = ErrorReporter()
        if install_hooks:
            self.error_reporter.install()
        _log.info("Requester %s starting (portable=%s)", requester.__version__, paths.portable)
        self.settings = SettingsService(SettingsStore(paths.settings_file))
        if reset_ui:
            self.settings.reset_ui()
        last = self.settings.get().last_workspace
        chosen = workspace if workspace is not None else Path(last) if last else None
        self.workspace_dir: Path = (
            chosen.expanduser().resolve() if chosen is not None else paths.default_workspace
        )

    @property
    def closed(self) -> bool:
        """Whether :meth:`close` has run."""
        return self._closed

    def close(self) -> None:
        """Save the settings, remove the error hooks and close the log file (idempotent)."""
        if self._closed:
            return
        self._closed = True
        _log.info("Requester shutting down")
        self.settings.close()
        self.error_reporter.uninstall()
        self.logging.shutdown()
