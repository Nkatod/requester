"""The transport interface other layers depend on (``tests/support/fakes.py`` implements it)."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ..models import PreparedRequest, ResponseData
from .options import TransportOptions

__all__ = ["HttpTransport", "ProgressCallback", "TransferProgress"]


@dataclass(slots=True, frozen=True)
class TransferProgress:
    """Download progress: bytes received so far (on the wire) and the expected total, if known."""

    received: int
    total: int | None = None


type ProgressCallback = Callable[[TransferProgress], None]


@runtime_checkable
class HttpTransport(Protocol):
    """Sends a prepared request and returns the complete response.

    ``send`` raises :class:`~requester.core.errors.TransportError` for every network-level
    failure (``kind`` says which). Cancelling the awaiting task closes the connection and ends
    with :class:`~requester.core.http.errors.RequestCancelled`, which is both a
    ``TransportError(kind=CANCELLED)`` and an ``asyncio.CancelledError``.
    ``on_progress`` is called from the event loop thread, at most every ~50 ms.
    """

    async def send(
        self,
        prepared: PreparedRequest,
        options: TransportOptions | None = None,
        *,
        on_progress: ProgressCallback | None = None,
    ) -> ResponseData:
        """Send ``prepared`` and return the response (3xx responses are returned as they are)."""
        ...

    async def close(self) -> None:
        """Close every connection; the transport must not be used afterwards."""
        ...
