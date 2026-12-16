"""Partial updates of :class:`~requester.core.models.AppSettings`."""

import json
from collections.abc import Mapping
from typing import Any

from ..models import AppSettings, from_json

__all__ = ["apply_patch", "changed_sections", "section_names"]


def section_names() -> tuple[str, ...]:
    """Top-level settings keys (``general``, ``editor`` ... ``last_workspace``), no ``schema``."""
    return tuple(name for name in AppSettings.model_fields if name != "schema_")


def _merge(base: dict[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in patch.items():
        current = merged.get(key)
        if isinstance(value, Mapping) and isinstance(current, dict):
            merged[key] = _merge(current, value)
        else:
            merged[key] = value
    return merged


def apply_patch(settings: AppSettings, patch: Mapping[str, Any]) -> AppSettings:
    """Return a new ``AppSettings`` with ``patch`` merged in; ``settings`` is not modified.

    ``patch`` is a nested mapping shaped like the settings JSON, for example
    ``{"appearance": {"theme": "light"}}``. Mappings are merged key by key (so
    ``{"ui": {"splitters": {"main": [1, 2]}}}`` keeps the other splitters), every other value
    (lists, scalars, ``None``) replaces the old one.

    Raises:
        ValidationError: the patch contains unknown keys or invalid values.
    """
    merged = _merge(settings.model_dump(mode="json"), patch)
    return from_json(json.dumps(merged), AppSettings)


def changed_sections(old: AppSettings, new: AppSettings) -> list[str]:
    """Names of the top-level sections whose value differs between ``old`` and ``new``."""
    return [name for name in section_names() if getattr(old, name) != getattr(new, name)]
