"""Event bus and console model (docs/ARCHITECTURE.md section 3). Pure Python, no Qt."""

from .bus import EventBus, Subscription
from .console import ConsoleBuffer, ConsoleEntry, ConsoleFilter, ConsoleLevelFilter
from .redaction import MASK, is_sensitive_header, redact_headers, redact_url
from .types import (
    DEFAULT_BODY_PREVIEW_LIMIT,
    Event,
    EventLevel,
    RequestCompleted,
    RequestFailed,
    RequestStarted,
    RunnerProgress,
    RunnerStage,
    ScriptErrorEvent,
    ScriptLogEvent,
    WarningEvent,
)

__all__ = [
    "DEFAULT_BODY_PREVIEW_LIMIT",
    "MASK",
    "ConsoleBuffer",
    "ConsoleEntry",
    "ConsoleFilter",
    "ConsoleLevelFilter",
    "Event",
    "EventBus",
    "EventLevel",
    "RequestCompleted",
    "RequestFailed",
    "RequestStarted",
    "RunnerProgress",
    "RunnerStage",
    "ScriptErrorEvent",
    "ScriptLogEvent",
    "Subscription",
    "WarningEvent",
    "is_sensitive_header",
    "redact_headers",
    "redact_url",
]
