"""Thread-safe publish/subscribe bus (docs/ARCHITECTURE.md section 3).

Guarantees:

* ``publish`` may be called from any thread;
* subscribers are called synchronously **in the publishing thread**, in subscription order;
  a consumer that lives in another thread (the UI) must hand the event over itself
  (``ConsoleService`` does it with Qt signals);
* the events of one thread reach every subscriber in the order they were published; between
  threads the order is the order of arrival at the subscriber;
* no lock is held while a subscriber runs, so a subscriber may publish, subscribe or
  unsubscribe;
* an exception in a subscriber is logged and swallowed: it never reaches the publisher and never
  stops the other subscribers.
"""

import logging
import threading
from collections.abc import Callable
from typing import cast

from .types import Event

__all__ = ["EventBus", "Subscription"]

logger = logging.getLogger(__name__)

type _AnyCallback = Callable[[Event], None]


class Subscription:
    """A handle returned by :meth:`EventBus.subscribe`; call :meth:`unsubscribe` to detach."""

    __slots__ = ("_bus", "callback", "event_types")

    def __init__(
        self, bus: EventBus, callback: _AnyCallback, event_types: tuple[type[Event], ...]
    ) -> None:
        self._bus: EventBus | None = bus
        self.callback = callback
        self.event_types = event_types

    @property
    def active(self) -> bool:
        """Whether the subscription still receives events."""
        return self._bus is not None

    def unsubscribe(self) -> None:
        """Stop receiving events (idempotent).

        A ``publish`` that is already running in another thread may still deliver one more
        event to the callback.
        """
        bus, self._bus = self._bus, None
        if bus is not None:
            bus._remove(self)

    def matches(self, event: Event) -> bool:
        """Return whether ``event`` passes the type filter of this subscription."""
        return not self.event_types or isinstance(event, self.event_types)


class EventBus:
    """In-process event bus. See the module docstring for the delivery guarantees."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Copy-on-write: publish() reads the tuple without the lock.
        self._subscriptions: tuple[Subscription, ...] = ()

    def subscribe[E: Event](
        self, callback: Callable[[E], None], *event_types: type[E]
    ) -> Subscription:
        """Register ``callback`` for events of ``event_types`` (all events if none are given).

        The same callback may be registered several times; each registration is independent.
        """
        subscription = Subscription(self, cast(_AnyCallback, callback), event_types)
        with self._lock:
            self._subscriptions = (*self._subscriptions, subscription)
        return subscription

    def publish(self, event: Event) -> None:
        """Deliver ``event`` to all matching subscribers, in the calling thread."""
        if not isinstance(event, Event):
            raise TypeError(f"publish() expects an Event, got {type(event).__name__}")
        for subscription in self._subscriptions:
            if not subscription.active or not subscription.matches(event):
                continue
            try:
                subscription.callback(event)
            except Exception:
                # Only the event type is logged: events carry URLs, headers and bodies.
                logger.exception(
                    "Event subscriber %r failed on %s",
                    getattr(subscription.callback, "__qualname__", type(subscription.callback)),
                    type(event).__name__,
                )

    @property
    def subscriber_count(self) -> int:
        """Number of active subscriptions."""
        return len(self._subscriptions)

    def _remove(self, subscription: Subscription) -> None:
        with self._lock:
            self._subscriptions = tuple(s for s in self._subscriptions if s is not subscription)
