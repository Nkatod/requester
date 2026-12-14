"""Keeping ``Url.raw``, ``Url.query`` and ``Url.path_variables`` consistent (DATA_MODEL.md 2.2).

Invariants: ``raw`` = base + ``?`` + the enabled ``query`` items in order (+ ``#fragment``);
disabled items live only in ``query``; ``path_variables`` = the unique ``:name`` path segments of
``raw`` in order of appearance, keeping values and descriptions of variables that already existed.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from difflib import SequenceMatcher

from requester.core.models import PathVariable, QueryParam, Url

from .parts import QueryItem, build, parse

__all__ = [
    "apply_query_change",
    "apply_raw_change",
    "extract_path_variables",
    "fill_path_variables",
    "sync_query",
]


def _variable_name(segment: str) -> str | None:
    """Name of a ``:name`` segment, or ``None`` (``:`` alone and ``:{{var}}`` are not variables)."""
    if len(segment) > 1 and segment.startswith(":") and "{{" not in segment:
        return segment[1:]
    return None


def extract_path_variables(raw: str) -> list[str]:
    """Names of ``:name`` path variables of ``raw`` (unique, in order; port and query excluded)."""
    names: list[str] = []
    for segment in parse(raw).path_segments:
        name = _variable_name(segment)
        if name is not None and name not in names:
            names.append(name)
    return names


def fill_path_variables(raw: str, values: Mapping[str, str]) -> str:
    """Substitute ``:name`` segments with ``values[name]``.

    Variables that have no value or an empty one stay as ``:name`` (as in Postman). Values are
    inserted as they are (not encoded; see ``encode``).
    """
    parts = parse(raw)
    segments = []
    for segment in parts.path_segments:
        name = _variable_name(segment)
        segments.append(values[name] if name is not None and values.get(name) else segment)
    return build(replace(parts, path_segments=segments))


def _sync_path_variables(raw: str, old: Sequence[PathVariable]) -> list[PathVariable]:
    existing = {v.key: v for v in old}
    return [existing.get(name) or PathVariable(key=name) for name in extract_path_variables(raw)]


def _align(old_keys: list[str], new_keys: list[str]) -> dict[int, int]:
    """Map indexes of old enabled items to indexes of new ones (same key, or replaced in place)."""
    mapping: dict[int, int] = {}
    matcher = SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            mapping.update(zip(range(i1, i2), range(j1, j2), strict=True))
    return mapping


def _merge_query(old: Sequence[QueryParam], new_enabled: Sequence[QueryItem]) -> list[QueryParam]:
    """Rebuild ``query`` after a raw edit.

    Enabled items come from ``new_enabled`` (descriptions carried over from the matching old
    item); disabled items keep their order and stay right after the enabled item they followed.
    """
    old_enabled = [p for p in old if p.enabled]
    mapping = _align([p.key for p in old_enabled], [k for k, _ in new_enabled])
    new_to_old = {j: i for i, j in mapping.items()}

    fresh = [
        QueryParam(
            key=key,
            value=value,
            description=old_enabled[new_to_old[j]].description if j in new_to_old else "",
        )
        for j, (key, value) in enumerate(new_enabled)
    ]

    slots: dict[int, list[QueryParam]] = defaultdict(list)  # slot s = before fresh[s]
    seen_enabled = 0
    for param in old:
        if param.enabled:
            seen_enabled += 1
            continue
        anchor = next((i for i in range(seen_enabled - 1, -1, -1) if i in mapping), None)
        slots[0 if anchor is None else mapping[anchor] + 1].append(param)

    merged: list[QueryParam] = []
    for slot in range(len(fresh) + 1):
        merged.extend(slots[slot])
        if slot < len(fresh):
            merged.append(fresh[slot])
    return merged


def apply_raw_change(url: Url, new_raw: str) -> Url:
    """Return ``url`` after the user edited the raw string.

    ``query`` is rebuilt (enabled items from ``new_raw``, disabled ones kept in place) and
    ``path_variables`` re-extracted. ``new_raw`` is stored exactly as typed.
    """
    parts = parse(new_raw)
    return Url(
        raw=new_raw,
        query=_merge_query(url.query, parts.query or []),
        path_variables=_sync_path_variables(new_raw, url.path_variables),
    )


def apply_query_change(url: Url, query: Sequence[QueryParam]) -> Url:
    """Return ``url`` after the Params table changed.

    ``raw`` is rebuilt from the enabled items of ``query``; the base and the fragment of the
    old ``raw`` are kept. An empty enabled set removes the ``?``.
    """
    parts = parse(url.raw)
    enabled = [QueryItem(p.key, p.value) for p in query if p.enabled]
    new_raw = build(replace(parts, query=enabled or None))
    return Url(
        raw=new_raw,
        query=[p.model_copy() for p in query],
        path_variables=_sync_path_variables(new_raw, url.path_variables),
    )


def sync_query(url: Url) -> Url:
    """Re-establish the invariant ``raw`` <- ``query`` (``query`` is the source of truth)."""
    return apply_query_change(url, url.query)
