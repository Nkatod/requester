"""Fixtures for the storage tests: everything lives in ``tmp_path``."""

import json
import os
from pathlib import Path

import pytest

from requester.core.models import Collection, Environment, new_collection, new_environment
from requester.core.models.factories import new_request
from requester.core.models.variables import Variable
from requester.core.storage import Workspace


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    """Freshly created empty workspace."""
    return Workspace.create(tmp_path / "ws", "Test")


def make_collection(name: str = "Petstore API", requests: int = 1) -> Collection:
    """Collection with ``requests`` simple requests."""
    collection = new_collection(name)
    for index in range(requests):
        request = new_request(f"Request {index}")
        request.url.raw = f"https://example.com/{index}"
        collection.items.append(request)
    return collection


def make_environment(name: str = "dev") -> Environment:
    """Environment with one variable."""
    environment = new_environment(name)
    environment.variables.append(Variable(key="baseUrl", value="http://localhost"))
    return environment


def touch_externally(path: Path, text: str | None = None) -> None:
    """Change a file like another program would: new content (or same) and a later mtime."""
    content = path.read_text(encoding="utf-8") if text is None else text
    stat = path.stat()
    path.write_text(content, encoding="utf-8")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))


def read_json(path: Path) -> dict[str, object]:
    """Parse a JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data
