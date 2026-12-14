"""In-memory fakes for core collaborators.

The real protocols (``HttpTransport`` - T-013, ``SecretStore`` - T-058) do not exist yet, so these
fakes only follow the signatures planned in docs/BACKLOG.md and are duck-typed. Adapt them (and
add type annotations against the real protocols) when those tasks land.
"""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any


@dataclass(slots=True)
class FakeTransport:
    """``HttpTransport`` stand-in: returns queued responses and records every call.

    Queue plain response objects (or exceptions, which are raised) with :meth:`queue`; when the
    queue is empty ``default`` is returned (or ``LookupError`` is raised if there is none).
    """

    default: Any = None
    calls: list[tuple[Any, Any]] = field(default_factory=list)
    closed: bool = False
    _queue: deque[Any] = field(default_factory=deque)

    def queue(self, *responses: Any) -> None:
        """Append canned responses (or exceptions to raise) in order."""
        self._queue.extend(responses)

    async def send(
        self, prepared: Any, options: Any = None, *, on_progress: Callable[..., Any] | None = None
    ) -> Any:
        """Record the call and return the next canned response."""
        self.calls.append((prepared, options))
        if self._queue:
            item = self._queue.popleft()
        elif self.default is not None:
            item = self.default
        else:
            raise LookupError("FakeTransport has no queued response")
        if isinstance(item, BaseException):
            raise item
        return item

    async def close(self) -> None:
        """Mark the transport as closed."""
        self.closed = True


class FakeSecretStore:
    """In-memory secret store keyed by ``(service, name)``."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], str] = {}

    def get(self, service: str, name: str) -> str | None:
        """Return the stored secret or ``None``."""
        return self._data.get((service, name))

    def set(self, service: str, name: str, value: str) -> None:
        """Store a secret."""
        self._data[(service, name)] = value

    def delete(self, service: str, name: str) -> None:
        """Remove a secret (no error if missing)."""
        self._data.pop((service, name), None)

    def items(self) -> dict[tuple[str, str], str]:
        """Snapshot of everything stored (handy for "no secret on disk" assertions)."""
        return dict(self._data)


class FakeClock:
    """Controllable clock: ``now()`` (aware UTC), ``monotonic()``, ``advance()``."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 1, 1, tzinfo=UTC)
        self._monotonic = 0.0

    def now(self) -> datetime:
        """Current fake wall-clock time."""
        return self._now

    def monotonic(self) -> float:
        """Current fake monotonic time in seconds."""
        return self._monotonic

    def advance(self, seconds: float) -> None:
        """Move both clocks forward."""
        self._now += timedelta(seconds=seconds)
        self._monotonic += seconds
