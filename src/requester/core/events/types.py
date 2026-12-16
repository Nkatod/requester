"""Event types of the application event bus (docs/ARCHITECTURE.md section 3, UI_SPEC.md 7.3).

Events are frozen dataclasses: they travel between threads (the bus calls subscribers in the
publishing thread, the console service hands them to the UI thread), so the publisher must not
change them after ``publish``. Models inside events (``SentRequest``, ``Timings``...) are
deep copies made by the ``from_*`` factories.

Events hold the real data (headers, URLs), because the in-app console shows it. Their ``repr`` is
safe by design: every event lists the fields it prints in :meth:`Event._repr_fields`, and
secrets (``Authorization``/``Cookie`` values, sensitive query parameters, bodies, script
output) are never part of it. A new field stays out of the ``repr`` until it is added there.

The names ``ScriptLogEvent``, ``ScriptErrorEvent`` and ``WarningEvent`` carry the ``Event``
suffix to avoid clashes with ``models.ScriptLog``, ``errors.ScriptError`` and the builtin
``Warning``.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar, Literal

from ..errors import TransportError, TransportErrorKind
from ..models import (
    NetworkInfo,
    RedirectHop,
    ResponseData,
    ScriptErrorInfo,
    ScriptLog,
    SentRequest,
    Timings,
)
from .redaction import redact_headers, redact_url

__all__ = [
    "DEFAULT_BODY_PREVIEW_LIMIT",
    "Event",
    "EventLevel",
    "RequestCompleted",
    "RequestFailed",
    "RequestStarted",
    "RunnerProgress",
    "RunnerStage",
    "ScriptErrorEvent",
    "ScriptLogEvent",
    "WarningEvent",
]

DEFAULT_BODY_PREVIEW_LIMIT = 16 * 1024
"""Bytes of a response body kept in :class:`RequestCompleted` (the console shows a preview)."""

type RunnerStage = Literal[
    "started", "request_started", "request_finished", "iteration_finished", "finished", "error"
]


class EventLevel(StrEnum):
    """Severity of an event, as the console levels (``Log``, ``Info``, ``Warning``, ``Error``)."""

    LOG = "log"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


def _now() -> datetime:
    return datetime.now(UTC)


def _fmt_repr(name: str, fields: dict[str, object]) -> str:
    return f"{name}({', '.join(f'{key}={value!r}' for key, value in fields.items())})"


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class Event:
    """Base of all bus events: a UTC timestamp plus a console level and kind.

    ``request_id`` (in the events that have one) ties the events of one request execution
    together: ``RequestStarted`` -> script logs -> ``RequestCompleted`` / ``RequestFailed``.
    """

    shown_in_console: ClassVar[bool] = True
    """Whether :class:`~requester.core.events.console.ConsoleBuffer` keeps events of this type."""
    is_network: ClassVar[bool] = False
    """Network entries are the ones the console's ``Network`` filter and ``Hide network`` use."""

    timestamp: datetime = field(default_factory=_now)

    @property
    def level(self) -> EventLevel:
        """Severity used by the console level filter."""
        return EventLevel.INFO

    @property
    def search_text(self) -> str:
        """Text the console search looks into (never bodies of requests or responses)."""
        return ""

    def _repr_fields(self) -> dict[str, object]:
        """Fields shown by ``repr`` - safe by construction, see the module docstring."""
        return {"timestamp": self.timestamp.isoformat(timespec="milliseconds")}

    def __repr__(self) -> str:
        return _fmt_repr(type(self).__name__, self._repr_fields())


# ---------------------------------------------------------------------------- network events


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class RequestStarted(Event):
    """A request is about to be sent (after scripts and preparation)."""

    is_network: ClassVar[bool] = True

    request_id: str
    method: str
    url: str
    request_name: str = ""

    @property
    def search_text(self) -> str:
        return f"{self.method} {self.url} {self.request_name}"

    def _repr_fields(self) -> dict[str, object]:
        return super()._repr_fields() | {
            "request_id": self.request_id,
            "method": self.method,
            "url": redact_url(self.url),
        }


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class RequestCompleted(Event):
    """A response was received: what was sent, response metadata and a body preview.

    The full body is not kept (the console may hold thousands of entries): ``body_preview`` holds
    the first ``DEFAULT_BODY_PREVIEW_LIMIT`` bytes, ``body_truncated`` tells that more exists
    (``body_size`` is the full size after decompression; ``body_file`` is set for responses
    that were streamed to a file).
    """

    is_network: ClassVar[bool] = True

    request_id: str
    sent: SentRequest
    status: int
    reason: str = ""
    http_version: str = ""
    response_headers: tuple[tuple[str, str], ...] = ()
    content_type: str | None = None
    charset: str | None = None
    body_preview: bytes = b""
    body_size: int = 0
    body_truncated: bool = False
    body_file: str | None = None
    timings: Timings = field(default_factory=Timings)
    network: NetworkInfo = field(default_factory=NetworkInfo)
    redirects: tuple[RedirectHop, ...] = ()
    request_name: str = ""

    @classmethod
    def from_response(
        cls,
        request_id: str,
        response: ResponseData,
        *,
        request_name: str = "",
        preview_limit: int = DEFAULT_BODY_PREVIEW_LIMIT,
    ) -> RequestCompleted:
        """Build the event from a response, copying the data and cutting the body preview."""
        body = response.body
        preview = b"" if body is None else bytes(body[: max(preview_limit, 0)])
        truncated = response.body_size > len(preview) if body is None else len(body) > len(preview)
        return cls(
            request_id=request_id,
            request_name=request_name,
            sent=response.request_sent.model_copy(deep=True),
            status=response.status,
            reason=response.reason,
            http_version=response.http_version,
            response_headers=tuple(response.headers),
            content_type=response.content_type,
            charset=response.charset,
            body_preview=preview,
            body_size=response.body_size,
            body_truncated=truncated,
            body_file=response.body_file,
            timings=response.timings.model_copy(deep=True),
            network=response.network.model_copy(deep=True),
            redirects=tuple(hop.model_copy(deep=True) for hop in response.redirects),
        )

    @property
    def method(self) -> str:
        """Method of the sent request."""
        return self.sent.method

    @property
    def url(self) -> str:
        """URL of the sent request."""
        return self.sent.url

    @property
    def search_text(self) -> str:
        return f"{self.method} {self.url} {self.status} {self.reason} {self.request_name}"

    def _repr_fields(self) -> dict[str, object]:
        return super()._repr_fields() | {
            "request_id": self.request_id,
            "method": self.method,
            "url": redact_url(self.url),
            "status": self.status,
            "response_headers": redact_headers(self.response_headers),
            "body_size": self.body_size,
        }


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class RequestFailed(Event):
    """A request failed at the network level (no response)."""

    is_network: ClassVar[bool] = True

    request_id: str
    method: str
    url: str
    kind: TransportErrorKind = TransportErrorKind.OTHER
    user_message: str = ""
    details: str = ""
    request_name: str = ""

    @classmethod
    def from_error(
        cls,
        request_id: str,
        error: TransportError,
        *,
        method: str,
        url: str,
        request_name: str = "",
    ) -> RequestFailed:
        """Build the event from a transport error (``user_message`` and ``details`` are copied)."""
        return cls(
            request_id=request_id,
            method=method,
            url=url,
            kind=error.kind,
            user_message=error.user_message,
            details=error.details,
            request_name=request_name,
        )

    @property
    def level(self) -> EventLevel:
        return EventLevel.ERROR

    @property
    def search_text(self) -> str:
        return f"{self.method} {self.url} {self.kind.value} {self.user_message} {self.request_name}"

    def _repr_fields(self) -> dict[str, object]:
        return super()._repr_fields() | {
            "request_id": self.request_id,
            "method": self.method,
            "url": redact_url(self.url),
            "kind": self.kind.value,
            "user_message": self.user_message,
        }


# ---------------------------------------------------------------------------- script events


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class ScriptLogEvent(Event):
    """A console line written by a script (``print``, ``console.*``)."""

    text: str
    script_level: Literal["log", "info", "warn", "error"] = "log"
    source: str = ""
    line: int | None = None
    request_id: str | None = None

    @classmethod
    def from_log(cls, log: ScriptLog, *, request_id: str | None = None) -> ScriptLogEvent:
        """Build the event from a :class:`~requester.core.models.ScriptLog`."""
        return cls(
            text=log.text,
            script_level=log.level,
            source=log.source,
            line=log.line,
            request_id=request_id,
        )

    @property
    def level(self) -> EventLevel:
        match self.script_level:
            case "warn":
                return EventLevel.WARNING
            case "error":
                return EventLevel.ERROR
            case "info":
                return EventLevel.INFO
            case _:
                return EventLevel.LOG

    @property
    def search_text(self) -> str:
        return f"{self.text} {self.source}"

    def _repr_fields(self) -> dict[str, object]:
        # The text is user output and may contain anything, including secrets: only its size.
        return super()._repr_fields() | {
            "script_level": self.script_level,
            "source": self.source,
            "text_length": len(self.text),
        }


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class ScriptErrorEvent(Event):
    """A user script raised an error (or timed out)."""

    source: str = ""
    error_type: str = ""
    message: str = ""
    line: int | None = None
    traceback: str = ""
    request_id: str | None = None

    @classmethod
    def from_info(cls, info: ScriptErrorInfo, *, request_id: str | None = None) -> ScriptErrorEvent:
        """Build the event from a :class:`~requester.core.models.ScriptErrorInfo`."""
        return cls(
            source=info.source,
            error_type=info.type,
            message=info.message,
            line=info.line,
            traceback=info.traceback,
            request_id=request_id,
        )

    @property
    def level(self) -> EventLevel:
        return EventLevel.ERROR

    @property
    def search_text(self) -> str:
        return f"{self.error_type} {self.message} {self.source}"

    def _repr_fields(self) -> dict[str, object]:
        # The message may quote user data; the type, the source and the line are enough.
        return super()._repr_fields() | {
            "source": self.source,
            "error_type": self.error_type,
            "line": self.line,
        }


# ------------------------------------------------------------------------ warnings, runner


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class WarningEvent(Event):
    """A non-fatal problem, e.g. unresolved variables in a request."""

    message: str
    source: str = ""
    variables: tuple[str, ...] = ()
    request_id: str | None = None

    @classmethod
    def unresolved_variables(
        cls, names: list[str] | tuple[str, ...], *, source: str = "", request_id: str | None = None
    ) -> WarningEvent:
        """Warn about ``{{variables}}`` without a value (``names`` only, never values)."""
        listed = ", ".join(names)
        return cls(
            message=f"Unresolved variables: {listed}",
            source=source,
            variables=tuple(names),
            request_id=request_id,
        )

    @property
    def level(self) -> EventLevel:
        return EventLevel.WARNING

    @property
    def search_text(self) -> str:
        return f"{self.message} {self.source}"

    def _repr_fields(self) -> dict[str, object]:
        return super()._repr_fields() | {"message": self.message, "source": self.source}


@dataclass(slots=True, frozen=True, kw_only=True, repr=False)
class RunnerProgress(Event):
    """Progress of a collection run (stages mirror the runner events of docs/BACKLOG.md T-070).

    For the Runner UI, not for the console: :attr:`shown_in_console` is ``False``.
    """

    shown_in_console: ClassVar[bool] = False

    run_id: str
    stage: RunnerStage
    iteration: int = 0
    iteration_count: int = 1
    request_index: int = 0
    request_count: int = 0
    request_name: str = ""
    message: str = ""

    @property
    def level(self) -> EventLevel:
        return EventLevel.ERROR if self.stage == "error" else EventLevel.INFO

    @property
    def search_text(self) -> str:
        return f"{self.stage} {self.request_name} {self.message}"

    def _repr_fields(self) -> dict[str, object]:
        return super()._repr_fields() | {
            "run_id": self.run_id,
            "stage": self.stage,
            "iteration": self.iteration,
            "request_index": self.request_index,
        }
