"""Fixtures for tests that need the application layer (docs/TESTING.md section 4)."""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from requester.app.context import AppContext
from requester.app.logging_setup import get_redaction_filter
from requester.app.paths import AppPaths


@pytest.fixture(autouse=True)
def _isolate_global_logging() -> Iterator[None]:
    """AppContext reconfigures the root logger; restore it so tests do not affect each other."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    requester_level = logging.getLogger("requester").level
    yield
    get_redaction_filter().clear_secrets()
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)
    logging.getLogger("requester").setLevel(requester_level)


@pytest.fixture
def app_paths(tmp_path: Path) -> AppPaths:
    """Settings, data and logs inside ``tmp_path``: never the real user directories."""
    return AppPaths.under(tmp_path / "app")


@pytest.fixture
def app_context(app_paths: AppPaths) -> Iterator[AppContext]:
    """An ``AppContext`` with isolated settings and logs.

    The global exception hooks are not installed (``context.error_reporter.install()`` does
    that inside a test); the debounce of settings saves is the production default, so tests
    that need the file on disk call ``context.settings.flush()``.
    """
    context = AppContext(app_paths, log_level="DEBUG", install_hooks=False)
    yield context
    context.close()
