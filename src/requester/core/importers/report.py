"""Import report: what was imported and what could not be carried over losslessly.

The report is shown to the user after an import (T-044) and printed by the CLI. It never
contains variable values, header values, bodies or any other user data: only counts,
names of variables / items and fixed texts. Importers must keep it that way.
"""

from dataclasses import dataclass, field
from enum import StrEnum

__all__ = [
    "MAX_REPORT_ISSUES",
    "ImportCode",
    "ImportCounts",
    "ImportIssue",
    "ImportReport",
]

MAX_REPORT_ISSUES = 500
"""Per list (warnings / errors): further issues are only counted, not stored."""


class ImportCode(StrEnum):
    """Machine-readable kind of an import issue (stable; UI may map it to a hint)."""

    # --- common (environments, globals, collections)
    INVALID_ID = "invalid_id"
    MISSING_NAME = "missing_name"
    INVALID_ENTRY = "invalid_entry"
    SKIPPED_VARIABLE = "skipped_variable"
    DUPLICATE_VARIABLE = "duplicate_variable"
    VALUE_CONVERTED = "value_converted"
    UNKNOWN_VARIABLE_TYPE = "unknown_variable_type"
    # --- collections (T-021b)
    SCRIPT_DISABLED = "script_disabled"
    GRAPHQL_BODY = "graphql_body"
    UNSUPPORTED_AUTH = "unsupported_auth"
    MISSING_FILE = "missing_file"
    UNKNOWN_FIELD = "unknown_field"
    OTHER = "other"


@dataclass(slots=True, frozen=True)
class ImportIssue:
    """One warning or error: fixed ``message`` text plus where it happened.

    ``location`` names the place in the source (``values[3]``, a variable key, an item
    path); it must not contain values.
    """

    code: str
    message: str
    location: str = ""

    def __str__(self) -> str:
        return f"{self.message} ({self.location})" if self.location else self.message


@dataclass(slots=True)
class ImportCounts:
    """How much was imported. ``variables`` counts all scopes (secret ones included)."""

    collections: int = 0
    folders: int = 0
    requests: int = 0
    examples: int = 0
    environments: int = 0
    globals: int = 0
    variables: int = 0
    secret_variables: int = 0


@dataclass(slots=True)
class ImportReport:
    """Outcome of one import: counts, warnings and errors."""

    importer_id: str = ""
    source_name: str = ""
    counts: ImportCounts = field(default_factory=ImportCounts)
    warnings: list[ImportIssue] = field(default_factory=list)
    errors: list[ImportIssue] = field(default_factory=list)
    suppressed_warnings: int = 0
    suppressed_errors: int = 0

    def warn(self, code: str, message: str, location: str = "") -> None:
        """Add a warning (beyond ``MAX_REPORT_ISSUES`` it is only counted)."""
        if len(self.warnings) >= MAX_REPORT_ISSUES:
            self.suppressed_warnings += 1
            return
        self.warnings.append(ImportIssue(code, message, location))

    def error(self, code: str, message: str, location: str = "") -> None:
        """Add a non-fatal error: that part of the source was not imported."""
        if len(self.errors) >= MAX_REPORT_ISSUES:
            self.suppressed_errors += 1
            return
        self.errors.append(ImportIssue(code, message, location))

    @property
    def warning_count(self) -> int:
        """Total number of warnings, including the suppressed ones."""
        return len(self.warnings) + self.suppressed_warnings

    @property
    def error_count(self) -> int:
        """Total number of errors, including the suppressed ones."""
        return len(self.errors) + self.suppressed_errors

    @property
    def ok(self) -> bool:
        """True when nothing was lost with an error (warnings are allowed)."""
        return self.error_count == 0

    def codes(self) -> set[str]:
        """Codes of all stored warnings and errors."""
        return {i.code for i in self.warnings} | {i.code for i in self.errors}

    def summary(self) -> str:
        """Short human-readable summary (counts only, one line per non-zero counter)."""
        c = self.counts
        parts = [
            (c.collections, "collections"),
            (c.folders, "folders"),
            (c.requests, "requests"),
            (c.examples, "examples"),
            (c.environments, "environments"),
            (c.globals, "globals"),
            (c.variables, "variables"),
            (c.secret_variables, "secret variables"),
        ]
        lines = [f"Imported {n} {label}" for n, label in parts if n]
        if not lines:
            lines.append("Nothing was imported")
        lines.append(f"Warnings: {self.warning_count}, errors: {self.error_count}")
        return "\n".join(lines)
