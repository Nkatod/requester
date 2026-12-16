"""Building entries from execution results (T-018)."""

from datetime import UTC, datetime

from tests.unit.history.conftest import EntryFactory

from requester.core.errors import TransportError, TransportErrorKind
from requester.core.history import HistoryStore, entry_from_result
from requester.core.models import ExecutionResult, ResponseData, SentRequest, Timings


def _response(**fields: object) -> ResponseData:
    return ResponseData(
        status=200,
        headers=[("Content-Type", "text/plain")],
        body=b"hello",
        body_size=5,
        timings=Timings(total=42.0),
        request_sent=SentRequest(method="GET", url="https://api.test/resolved?x=1"),
        **fields,  # type: ignore[arg-type]
    )


def test_entry_from_a_response(make_request) -> None:
    request = make_request("{{base}}/items")
    when = datetime(2026, 1, 2, tzinfo=UTC)
    entry = entry_from_result(
        request=request,
        result=ExecutionResult(response=_response()),
        collection_id="c",
        request_id="r",
        environment_id="e",
        created_at=when,
    )
    assert entry.url == "https://api.test/resolved?x=1"
    assert entry.url_template == "{{base}}/items"
    assert (entry.status, entry.duration_ms, entry.response_size) == (200, 42.0, 5)
    assert entry.response_headers == [("Content-Type", "text/plain")]
    assert entry.response_body == b"hello"
    assert (entry.collection_id, entry.request_id, entry.environment_id) == ("c", "r", "e")
    assert entry.created_at == when
    assert entry.error_kind is None


def test_entry_from_a_transport_error(make_request) -> None:
    request = make_request("https://api.test/x")
    error = TransportError(TransportErrorKind.TIMEOUT, "timed out after 5 s")
    entry = entry_from_result(request=request, result=ExecutionResult(error=error))
    assert entry.url == "https://api.test/x"
    assert entry.status is None
    assert (entry.error_kind, entry.error_message) == ("timeout", "timed out after 5 s")
    assert entry.response_headers is None
    assert entry.response_body is None


def test_explicit_resolved_url_wins(make_request) -> None:
    entry = entry_from_result(
        request=make_request("{{u}}"),
        result=ExecutionResult(response=_response()),
        url="https://prepared.test/",
    )
    assert entry.url == "https://prepared.test/"


def test_response_in_a_file_is_stored_without_body(make_request, store: HistoryStore) -> None:
    response = _response()
    response.body = None
    response.body_file = "C:/tmp/big.bin"
    response.body_size = 10_000_000
    entry = entry_from_result(request=make_request(), result=ExecutionResult(response=response))
    store.add(entry)
    loaded = store.get(entry.id)
    assert loaded is not None
    assert loaded.response_body is None
    assert loaded.response_size == 10_000_000


def test_entry_defaults(make_entry: EntryFactory) -> None:
    first, second = make_entry(), make_entry()
    assert first.id != second.id
    assert first.created_at.tzinfo is not None
