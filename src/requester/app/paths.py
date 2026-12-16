"""Where Requester keeps its files (docs/ARCHITECTURE.md section 11, ADR-010).

Normally the directories come from ``platformdirs`` (``%APPDATA%\\Requester`` etc. on
Windows). In portable mode (``--portable`` or a ``portable.flag`` file in the base directory)
everything lives in ``<base>/data``. The base directory is the folder of the executable in a
frozen build and the current working directory when running from source.
"""

import sys
from dataclasses import dataclass
from pathlib import Path

import platformdirs

from requester.core.settings import SETTINGS_FILE_NAME

__all__ = [
    "APP_DIR_NAME",
    "LOG_FILE_NAME",
    "PORTABLE_DIR_NAME",
    "PORTABLE_FLAG_NAME",
    "AppPaths",
    "default_base_dir",
    "resolve_paths",
]

APP_DIR_NAME = "Requester"
PORTABLE_FLAG_NAME = "portable.flag"
PORTABLE_DIR_NAME = "data"
LOG_FILE_NAME = "requester.log"
_DEFAULT_WORKSPACE_PARTS = ("workspaces", "default")


@dataclass(slots=True, frozen=True)
class AppPaths:
    """Directories of one application run."""

    config_dir: Path  # settings.json
    data_dir: Path  # workspaces
    log_dir: Path  # requester.log
    portable: bool = False

    @property
    def settings_file(self) -> Path:
        """``settings.json``."""
        return self.config_dir / SETTINGS_FILE_NAME

    @property
    def log_file(self) -> Path:
        """``requester.log`` (rotated files get ``.1``, ``.2`` ... suffixes)."""
        return self.log_dir / LOG_FILE_NAME

    @property
    def default_workspace(self) -> Path:
        """Workspace used when neither ``--workspace`` nor ``last_workspace`` is set."""
        return self.data_dir.joinpath(*_DEFAULT_WORKSPACE_PARTS)

    @classmethod
    def under(cls, root: Path, *, portable: bool = False) -> AppPaths:
        """All directories inside ``root``: ``root/settings.json``, ``root/logs`` ...

        This is the layout of portable mode and what tests use to stay out of the real
        user directories.
        """
        return cls(config_dir=root, data_dir=root, log_dir=root / "logs", portable=portable)

    def ensure_dirs(self) -> None:
        """Create the configuration, data and log directories (workspaces are not touched)."""
        for directory in (self.config_dir, self.data_dir, self.log_dir):
            directory.mkdir(parents=True, exist_ok=True)


def default_base_dir() -> Path:
    """Directory that holds ``portable.flag`` and ``data``: the executable's, or the CWD."""
    if getattr(sys, "frozen", False) or "__compiled__" in globals():
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def resolve_paths(*, portable: bool = False, base_dir: Path | None = None) -> AppPaths:
    """Work out the directories for this run (nothing is created, see ``ensure_dirs``).

    Args:
        portable: the ``--portable`` flag.
        base_dir: where ``portable.flag`` is looked for and ``data`` is created;
            defaults to :func:`default_base_dir`.
    """
    base = default_base_dir() if base_dir is None else base_dir
    if portable or (base / PORTABLE_FLAG_NAME).is_file():
        return AppPaths.under(base / PORTABLE_DIR_NAME, portable=True)
    return AppPaths(
        config_dir=Path(platformdirs.user_config_dir(APP_DIR_NAME, appauthor=False, roaming=True)),
        data_dir=Path(platformdirs.user_data_dir(APP_DIR_NAME, appauthor=False)),
        log_dir=Path(platformdirs.user_log_dir(APP_DIR_NAME, appauthor=False)),
    )
