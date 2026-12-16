"""History records (docs/DATA_MODEL.md section 6)."""

from dataclasses import dataclass
from datetime import UTC, date, datetime

from pydantic import AwareDatetime, Field

from ..models import ExecutionResult, Request
from ..models.base import RequesterModel, new_id

__all__ = ["HistoryDayGroup", "HistoryEntry", "HistorySummary", "entry_from_result"]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class HistoryEntry(RequesterModel):
    """One executed request with a trimmed response.

    What the caller passes to :meth:`HistoryStore.add` may hold secrets and a full body; what
    :meth:`HistoryStore.get` returns is already masked and truncated.

    * ``url`` is the resolved URL, ``url_template`` the one with ``{{vars}}``;
    * ``request`` is a snapshot of the request as the user built it (templates, not resolved);
    * ``status`` is ``None`` when the request failed at the network level (``error_kind`` and
      ``error_message`` are set then);
    * ``response_size`` is the size of the whole response body, ``response_body`` the stored part
      (``response_body_truncated`` tells whether it is cut).
    """

    id: str = Field(default_factory=new_id)
    created_at: AwareDatetime = Field(default_factory=_utc_now)
    method: str
    url: str
    url_template: str
    status: int | None = None
    error_kind: str | None = None
    error_message: str | None = None
    duration_ms: float | None = None
    response_size: int | None = None
    collection_id: str | None = None
    request_id: str | None = None
    environment_id: str | None = None
    request: Request
    response_headers: list[tuple[str, str]] | None = None
    response_body: bytes | None = None
    response_body_truncated: bool = False


@dataclass(slots=True, frozen=True)
class HistorySummary:
    """A row of the history list: everything except the request snapshot and the response."""

    id: str
    created_at: datetime
    method: str
    url: str
    status: int | None
    error_kind: str | None
    duration_ms: float | None
    response_size: int | None
    collection_id: str | None
    request_id: str | None
    environment_id: str | None
    has_response_body: bool


@dataclass(slots=True, frozen=True)
class HistoryDayGroup:
    """Entries of one calendar day (in the store's time zone), newest first."""

    day: date
    entries: tuple[HistorySummary, ...]


def entry_from_result(
    *,
    request: Request,
    result: ExecutionResult,
    url: str | None = None,
    collection_id: str | None = None,
    request_id: str | None = None,
    environment_id: str | None = None,
    created_at: datetime | None = None,
) -> HistoryEntry:
    """Build a history entry from a request snapshot and the result of its execution.

    ``url`` is the resolved URL; by default the URL that went over the wire (if there was a
    response) or the template. A response whose body lives in a file (``body_file``) is stored
    without a body.
    """
    response = result.response
    error = result.error
    template = request.url.raw
    if url is None:
        url = response.request_sent.url if response is not None else template
    entry = HistoryEntry(
        method=request.method,
        url=url,
        url_template=template,
        request=request,
        collection_id=collection_id,
        request_id=request_id,
        environment_id=environment_id,
    )
    if created_at is not None:
        entry.created_at = created_at
    if response is not None:
        entry.status = response.status
        entry.duration_ms = response.timings.total
        entry.response_size = response.body_size
        entry.response_headers = list(response.headers)
        entry.response_body = response.body
    if error is not None:
        entry.error_kind = error.kind.value
        entry.error_message = error.message or error.user_message
    return entry
