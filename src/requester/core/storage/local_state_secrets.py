"""Hook for storing secret current values outside the workspace (T-058 provides the keyring)."""

from typing import Protocol

__all__ = ["SecretStore"]


class SecretStore(Protocol):
    """Key-value store for secrets (an OS keyring in the application).

    Keys are opaque strings made by :class:`~requester.core.storage.LocalStateRepo`; they never
    contain a secret value. Implementations may raise any exception on failure: the repository
    treats a failing store as unavailable for that call and keeps the value in memory only.
    """

    def get(self, key: str) -> str | None:
        """Return the stored value or ``None`` when there is none."""
        ...

    def set(self, key: str, value: str) -> None:
        """Store ``value`` under ``key`` (replacing the previous one)."""
        ...

    def delete(self, key: str) -> None:
        """Remove ``key``; a missing key is not an error."""
        ...
