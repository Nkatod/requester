"""Exception hierarchy of Requester (see docs/ARCHITECTURE.md section 8).

Every error that can reach the user carries a short human-readable ``user_message``
and optional technical ``details`` (for the console / the "Details" button).
Never put secrets, tokens, ``Authorization``/``Cookie`` values or request/response
bodies into either of them.
"""

from enum import StrEnum
from pathlib import Path

__all__ = [
    "AuthError",
    "ConflictError",
    "ImportError_",
    "MigrationError",
    "RequesterError",
    "RunnerError",
    "ScriptError",
    "StorageError",
    "TransportError",
    "TransportErrorKind",
    "ValidationError",
]


class RequesterError(Exception):
    """Base class of all Requester errors.

    ``message`` is the technical message (``str(error)``). ``user_message`` is shown to
    the user and defaults to the class-level ``default_user_message`` or, failing that,
    to ``message``. ``details`` holds extra technical information.
    """

    default_user_message: str = "Something went wrong."

    def __init__(
        self,
        message: str = "",
        *,
        user_message: str | None = None,
        details: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.user_message: str = user_message or message or self.default_user_message
        self.details = details

    def __str__(self) -> str:
        return self.message or self.user_message


class ValidationError(RequesterError):
    """Invalid model data or user input."""

    default_user_message = "The data is not valid."


class StorageError(RequesterError):
    """Reading or writing the workspace failed."""

    default_user_message = "Could not read or write the workspace."

    def __init__(
        self,
        message: str = "",
        *,
        path: Path | None = None,
        user_message: str | None = None,
        details: str = "",
    ) -> None:
        super().__init__(message, user_message=user_message, details=details)
        self.path = path


class ConflictError(StorageError):
    """A file was changed outside of the application."""

    default_user_message = "The file was changed outside of Requester."


class MigrationError(StorageError):
    """Migrating a file to the current schema version failed."""

    default_user_message = "Could not upgrade the file to the current format."


class ImportError_(RequesterError):  # noqa: N818 - name from ARCHITECTURE.md, avoids the builtin
    """Import failed: unknown format or broken file."""

    default_user_message = "Could not import the file."


class TransportErrorKind(StrEnum):
    """Classification of a transport (network level) failure."""

    DNS = "dns"
    CONNECT = "connect"
    TIMEOUT = "timeout"
    TLS = "tls"
    PROXY = "proxy"
    PROTOCOL = "protocol"
    CANCELLED = "cancelled"
    TOO_LARGE = "too_large"
    OTHER = "other"


class TransportError(RequesterError):
    """A request could not be completed at the network level."""

    default_user_message = "The request failed."

    def __init__(
        self,
        kind: TransportErrorKind,
        message: str = "",
        *,
        user_message: str | None = None,
        details: str = "",
    ) -> None:
        super().__init__(message, user_message=user_message, details=details)
        self.kind = kind


class AuthError(RequesterError):
    """Authorization could not be applied, or an OAuth flow failed."""

    default_user_message = "Authorization failed."


class ScriptError(RequesterError):
    """A script failed or timed out."""

    default_user_message = "The script failed."

    def __init__(
        self,
        message: str = "",
        *,
        line: int | None = None,
        traceback: str = "",
        user_message: str | None = None,
        details: str = "",
    ) -> None:
        super().__init__(message, user_message=user_message, details=details or traceback)
        self.line = line
        self.traceback = traceback


class RunnerError(RequesterError):
    """The collection runner failed."""

    default_user_message = "The collection run failed."
