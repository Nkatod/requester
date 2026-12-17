"""Shared helpers of the importer tests: fixture paths and golden-file comparison.

Golden files live in ``golden/``. Run with ``REQUESTER_UPDATE_GOLDEN=1`` to rewrite them
(review the diff afterwards).
"""

import json
import os
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from requester.core.importers import ImportReport

POSTMAN_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "postman"
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


@pytest.fixture
def postman_dir() -> Path:
    """Folder with the Postman fixtures (``tests/fixtures/postman``)."""
    return POSTMAN_FIXTURES


@pytest.fixture
def load_fixture() -> Callable[[str], Any]:
    """Parse a Postman fixture as JSON by file name."""

    def load(name: str) -> Any:
        return json.loads((POSTMAN_FIXTURES / name).read_text(encoding="utf-8"))

    return load


def report_to_dict(report: ImportReport) -> dict[str, Any]:
    """Plain-dict view of a report (for golden files)."""
    return {
        "importer_id": report.importer_id,
        "source_name": report.source_name,
        "counts": asdict(report.counts),
        "warnings": [asdict(i) for i in report.warnings],
        "errors": [asdict(i) for i in report.errors],
        "suppressed_warnings": report.suppressed_warnings,
        "suppressed_errors": report.suppressed_errors,
    }


@pytest.fixture
def golden() -> Callable[[str, str], None]:
    """``golden(name, actual_text)``: compare with ``golden/<name>`` (or rewrite it)."""

    def check(name: str, actual: str) -> None:
        path = GOLDEN_DIR / name
        if os.environ.get("REQUESTER_UPDATE_GOLDEN"):
            path.write_text(actual, encoding="utf-8", newline="\n")
        assert path.read_text(encoding="utf-8") == actual

    return check


@pytest.fixture
def report_json() -> Callable[[ImportReport], str]:
    """Report -> canonical JSON text."""

    def dump(report: ImportReport) -> str:
        return json.dumps(report_to_dict(report), indent=2, ensure_ascii=False) + "\n"

    return dump
