"""Factories for new entities with fresh UUIDs."""

from .base import new_id
from .collection import Collection, Folder, Request
from .url import Url
from .variables import Environment

__all__ = ["new_collection", "new_environment", "new_folder", "new_request"]


def new_request(name: str = "Untitled Request") -> Request:
    """Create an empty ``GET`` request with an empty URL."""
    return Request(id=new_id(), name=name, url=Url(raw=""))


def new_folder(name: str) -> Folder:
    """Create an empty folder."""
    return Folder(id=new_id(), name=name)


def new_collection(name: str) -> Collection:
    """Create an empty collection."""
    return Collection(id=new_id(), name=name)


def new_environment(name: str) -> Environment:
    """Create an empty environment."""
    return Environment(id=new_id(), name=name)
