"""Loader of the word lists in ``requester/resources/dynamic`` (docs/DATA_MODEL.md section 4.3)."""

import json
from functools import cache
from importlib import resources
from typing import Any

__all__ = ["pairs", "strings"]

_PACKAGE = "requester"
_DIRECTORY = ("resources", "dynamic")


@cache
def _load(file: str) -> dict[str, Any]:
    """Read and parse one dictionary file (cached for the life of the process)."""
    path = resources.files(_PACKAGE).joinpath(*_DIRECTORY, file)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"dictionary file {file} must contain a JSON object")
    return data


@cache
def strings(file: str, key: str) -> tuple[str, ...]:
    """Return the list of strings stored under ``key`` in ``resources/dynamic/<file>``."""
    values = _load(file)[key]
    if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
        raise ValueError(f"{file}:{key} must be a non-empty list of strings")
    return tuple(values)


@cache
def pairs(file: str, key: str) -> tuple[tuple[str, str], ...]:
    """Return the list of ``[a, b]`` string pairs stored under ``key``."""
    values = _load(file)[key]
    result: list[tuple[str, str]] = []
    if not isinstance(values, list) or not values:
        raise ValueError(f"{file}:{key} must be a non-empty list of pairs")
    for item in values:
        if not (
            isinstance(item, list) and len(item) == 2 and all(isinstance(s, str) for s in item)
        ):
            raise ValueError(f"{file}:{key} must contain only [string, string] pairs")
        result.append((item[0], item[1]))
    return tuple(result)
