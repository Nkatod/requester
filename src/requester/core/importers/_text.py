"""Text hygiene of imported JSON.

``json.loads`` accepts lone surrogates (``"\\ud800"``). Such a string cannot be encoded as
UTF-8, so the model would load but ``to_json`` / saving would fail with a serialization
error. ``replace_surrogates`` removes them once, up front, for the whole document: every
lone surrogate in a string or in an object key becomes U+FFFD and the report gets a
``VALUE_CONVERTED`` warning that names the place (never the value).
"""

import re
from typing import Final

from pydantic import JsonValue

from .report import ImportCode, ImportReport

__all__ = ["REPLACEMENT_CHAR", "replace_surrogates"]

REPLACEMENT_CHAR: Final = "�"

_SURROGATE_RE: Final = re.compile("[\ud800-\udfff]")
_MESSAGE: Final = "The text contained invalid characters (lone surrogates); they were replaced"


def replace_surrogates(data: JsonValue, report: ImportReport) -> JsonValue:
    """Return ``data`` with lone surrogates replaced by U+FFFD.

    ``data`` itself is never modified: when there is nothing to replace it is returned as
    is (no copy), otherwise a sanitized copy is built. The walk is iterative, so any
    nesting depth is fine. Each affected string gets one warning with its JSON path.
    """
    if not _has_surrogates(data):
        return data
    return _clean_copy(data, report)


def _has_surrogates(data: JsonValue) -> bool:
    search = _SURROGATE_RE.search
    stack: list[JsonValue] = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            if search(node):
                return True
        elif isinstance(node, dict):
            for key, value in node.items():
                if search(key):
                    return True
                if isinstance(value, str | dict | list):
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(v for v in node if isinstance(v, str | dict | list))
    return False


def _fix(text: str, location: str, report: ImportReport) -> str:
    if _SURROGATE_RE.search(text) is None:
        return text
    report.warn(ImportCode.VALUE_CONVERTED, _MESSAGE, location or "<root>")
    return _SURROGATE_RE.sub(REPLACEMENT_CHAR, text)


def _clean_copy(data: JsonValue, report: ImportReport) -> JsonValue:
    if isinstance(data, str):
        return _fix(data, "", report)
    if not isinstance(data, dict | list):
        return data
    root: JsonValue = {} if isinstance(data, dict) else []
    stack: list[tuple[JsonValue, JsonValue, str]] = [(data, root, "")]
    while stack:
        source, target, path = stack.pop()
        if isinstance(source, dict) and isinstance(target, dict):
            for key, value in source.items():
                new_key = _fix(key, path, report)
                child_path = f"{path}.{new_key}" if path else new_key
                target[new_key] = _clean_child(value, child_path, report, stack)
        elif isinstance(source, list) and isinstance(target, list):
            for index, value in enumerate(source):
                target.append(_clean_child(value, f"{path}[{index}]", report, stack))
    return root


def _clean_child(
    value: JsonValue,
    path: str,
    report: ImportReport,
    stack: list[tuple[JsonValue, JsonValue, str]],
) -> JsonValue:
    if isinstance(value, str):
        return _fix(value, path, report)
    if isinstance(value, dict):
        child: JsonValue = {}
    elif isinstance(value, list):
        child = []
    else:
        return value
    stack.append((value, child, path))
    return child
