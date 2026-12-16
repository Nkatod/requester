"""Console model: a ring buffer of events with level/text filtering (docs/UI_SPEC.md 7.3).

:class:`ConsoleBuffer` is the data behind the console panel. It is thread-safe: it is fed from
whatever thread publishes on the bus and read by the thread of the console service.
"""

import threading
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum

from .bus import EventBus, Subscription
from .types import Event, EventLevel

__all__ = ["ConsoleBuffer", "ConsoleEntry", "ConsoleFilter", "ConsoleLevelFilter"]

DEFAULT_MAX_ENTRIES = 5000


class ConsoleLevelFilter(StrEnum):
    """The level selector of the console toolbar: All logs, Log, Info, Warning, Error, Network."""

    ALL = "all"
    LOG = "log"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    NETWORK = "network"


@dataclass(slots=True, frozen=True)
class ConsoleEntry:
    """An event in the buffer with its sequence number.

    ``seq`` grows by one per stored event and never repeats, also across ``clear()``, so a
    consumer can ask for "everything after seq N" (:meth:`ConsoleBuffer.entries_since`).
    """

    seq: int
    event: Event
    search_text: str = field(default="", repr=False, compare=False)


@dataclass(slots=True, frozen=True)
class ConsoleFilter:
    """What the console shows.

    * ``level``: ``ALL`` shows everything; ``NETWORK`` shows only request entries;
      ``LOG`` / ``INFO`` / ``WARNING`` show script and warning entries of that level (request
      entries are network entries and are not mixed into them); ``ERROR`` also shows failed
      requests;
    * ``text``: case-insensitive substring of the entry text (URL, method, status, message...);
    * ``hide_network``: drop request entries (the ``Hide network`` switch), failed ones included.
    """

    level: ConsoleLevelFilter = ConsoleLevelFilter.ALL
    text: str = ""
    hide_network: bool = False

    def matches(self, entry: ConsoleEntry) -> bool:
        """Return whether ``entry`` passes the filter."""
        event = entry.event
        if self.hide_network and event.is_network:
            return False
        match self.level:
            case ConsoleLevelFilter.ALL:
                pass
            case ConsoleLevelFilter.NETWORK:
                if not event.is_network:
                    return False
            case ConsoleLevelFilter.ERROR:
                if event.level is not EventLevel.ERROR:
                    return False
            case _:
                if event.is_network or event.level.value != self.level.value:
                    return False
        needle = self.text.strip().casefold()
        return not needle or needle in entry.search_text


class ConsoleBuffer:
    """Ring buffer of the last ``max_entries`` console events.

    When the buffer is full the oldest entry is dropped (:attr:`dropped` counts them).
    ``max_entries == 0`` stores nothing (``ConsoleSettings.max_entries`` allows 0). Events whose
    type is not meant for the console (``shown_in_console`` is ``False``) are ignored.
    """

    def __init__(self, max_entries: int = DEFAULT_MAX_ENTRIES) -> None:
        if max_entries < 0:
            raise ValueError("max_entries must be >= 0")
        self._lock = threading.Lock()
        self._entries: deque[ConsoleEntry] = deque(maxlen=max_entries)
        self._next_seq = 1
        self._dropped = 0

    # -- feeding

    def append(self, event: Event) -> ConsoleEntry | None:
        """Store ``event``; return its entry, or ``None`` if it was not stored."""
        if not event.shown_in_console:
            return None
        search_text = event.search_text.casefold()
        with self._lock:
            if self._entries.maxlen == 0:
                self._dropped += 1
                return None
            if len(self._entries) == self._entries.maxlen:
                self._dropped += 1
            entry = ConsoleEntry(self._next_seq, event, search_text)
            self._next_seq += 1
            self._entries.append(entry)
            return entry

    def attach(self, bus: EventBus) -> Subscription:
        """Subscribe the buffer to ``bus``; unsubscribe through the returned handle."""
        return bus.subscribe(self._on_event)

    def _on_event(self, event: Event) -> None:
        self.append(event)

    # -- reading

    def entries(self, flt: ConsoleFilter | None = None) -> list[ConsoleEntry]:
        """Return a snapshot of the stored entries, oldest first, optionally filtered."""
        with self._lock:
            snapshot = list(self._entries)
        return snapshot if flt is None else [e for e in snapshot if flt.matches(e)]

    def entries_since(self, seq: int, flt: ConsoleFilter | None = None) -> list[ConsoleEntry]:
        """Return the entries with ``entry.seq > seq`` (new ones since the last read)."""
        with self._lock:
            snapshot = [e for e in reversed(self._entries) if e.seq > seq]
        snapshot.reverse()
        return snapshot if flt is None else [e for e in snapshot if flt.matches(e)]

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    @property
    def last_seq(self) -> int:
        """Sequence number of the newest stored event so far (0 if none was stored)."""
        with self._lock:
            return self._next_seq - 1

    @property
    def dropped(self) -> int:
        """How many events were pushed out by overflow (or discarded when ``max_entries`` is 0)."""
        with self._lock:
            return self._dropped

    @property
    def max_entries(self) -> int:
        """Capacity of the buffer."""
        with self._lock:
            return self._entries.maxlen or 0

    # -- changing

    def clear(self) -> None:
        """Remove all entries (the sequence numbers continue)."""
        with self._lock:
            self._entries.clear()

    def resize(self, max_entries: int) -> None:
        """Change the capacity; if it shrinks, the oldest entries are dropped."""
        if max_entries < 0:
            raise ValueError("max_entries must be >= 0")
        with self._lock:
            overflow = max(len(self._entries) - max_entries, 0)
            self._dropped += overflow
            self._entries = deque(self._entries, maxlen=max_entries)
