"""Fixtures of the history tests."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tests.support.fakes import FakeClock

from requester.core.history import HistoryEntry, HistoryStore
from requester.core.models import Header, HistorySettings, Request, Url, new_request

NOW = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)

type EntryFactory = Callable[..., HistoryEntry]
type StoreFactory = Callable[..., HistoryStore]


@pytest.fixture
def now() -> datetime:
    return NOW


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / ".local" / "history.sqlite"


@pytest.fixture
def store(db_path: Path, clock: FakeClock) -> Iterator[HistoryStore]:
    with HistoryStore(db_path, tz=UTC, clock=clock.now) as opened:
        yield opened


@pytest.fixture
def make_store(db_path: Path, clock: FakeClock) -> Iterator[StoreFactory]:
    """Open stores on ``db_path`` (UTC days, fake clock); they are closed at the end."""
    opened: list[HistoryStore] = []

    def factory(settings: HistorySettings | None = None, **kwargs: object) -> HistoryStore:
        kwargs.setdefault("tz", UTC)
        kwargs.setdefault("clock", clock.now)
        created = HistoryStore(db_path, settings, **kwargs)  # type: ignore[arg-type]
        opened.append(created)
        return created

    yield factory
    for item in opened:
        item.close()


@pytest.fixture
def make_request() -> Callable[..., Request]:
    def factory(url: str = "https://api.test/items", method: str = "GET") -> Request:
        request = new_request("Items")
        request.method = method
        request.url = Url(raw=url)
        return request

    return factory


@pytest.fixture
def make_entry(make_request: Callable[..., Request]) -> EntryFactory:
    def factory(
        *,
        url: str = "https://api.test/items",
        method: str = "GET",
        created_at: datetime = NOW,
        status: int | None = 200,
        **fields: object,
    ) -> HistoryEntry:
        request = make_request(url, method)
        request.headers.append(Header(key="Accept", value="application/json"))
        return HistoryEntry(
            method=method,
            url=url,
            url_template=url,
            created_at=created_at,
            status=status,
            request=request,
            **fields,  # type: ignore[arg-type]
        )

    return factory
