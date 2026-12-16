"""Importers of foreign formats (docs/ARCHITECTURE.md section 10). Pure Python, no Qt.

Typical use::

    result = import_file(Path("dev.postman_environment.json"))
    result.environments, result.globals, result.collections, result.report

``default_registry()`` holds the built-in importers (``postman.IMPORTERS``); it is built
on first use so that importing this package stays cheap and free of import cycles.
"""

from functools import cache
from pathlib import Path

from pydantic import JsonValue

from .registry import (
    MAX_IMPORT_BYTES,
    Detection,
    Importer,
    ImporterRegistry,
    ImportResult,
    parse_json_bytes,
    read_import_file,
)
from .report import MAX_REPORT_ISSUES, ImportCode, ImportCounts, ImportIssue, ImportReport

__all__ = [
    "MAX_IMPORT_BYTES",
    "MAX_REPORT_ISSUES",
    "Detection",
    "ImportCode",
    "ImportCounts",
    "ImportIssue",
    "ImportReport",
    "ImportResult",
    "Importer",
    "ImporterRegistry",
    "default_registry",
    "import_bytes",
    "import_data",
    "import_file",
    "parse_json_bytes",
    "read_import_file",
]


@cache
def default_registry() -> ImporterRegistry:
    """Registry with all built-in importers (shared instance)."""
    from . import postman

    return ImporterRegistry(postman.IMPORTERS)


def import_data(data: JsonValue, *, source_name: str = "") -> ImportResult:
    """Import parsed JSON data with the best matching built-in importer."""
    return default_registry().import_data(data, source_name=source_name)


def import_bytes(raw: bytes, *, source_name: str = "") -> ImportResult:
    """Parse and import raw bytes (UTF-8, BOM allowed)."""
    return default_registry().import_bytes(raw, source_name=source_name)


def import_file(path: Path) -> ImportResult:
    """Read and import a file. Raises ``ImportError_`` for any problem with it."""
    return default_registry().import_file(path)
