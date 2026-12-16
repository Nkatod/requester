"""Scanning helpers that treat ``{{variable}}`` references as opaque atoms.

A variable reference is ``{{`` + anything except braces + ``}}``. Delimiters (``/ ? # & = : @``)
inside a reference never split anything, so ``{{a?b&c}}`` is one atom wherever it appears.
"""

import re
from collections.abc import Iterator

VAR_RE = re.compile(r"\{\{[^{}]*\}\}")


def var_spans(text: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` of every ``{{...}}`` reference in ``text``."""
    return [m.span() for m in VAR_RE.finditer(text)]


def outside_indexes(text: str) -> Iterator[int]:
    """Yield indexes of characters of ``text`` that are not inside a ``{{...}}`` reference."""
    spans = var_spans(text)
    pos = 0
    for start, end in spans:
        yield from range(pos, start)
        pos = end
    yield from range(pos, len(text))


def find_outside(text: str, chars: str, start: int = 0) -> int:
    """Index of the first char of ``chars`` at or after ``start`` outside variables, or -1."""
    for i in outside_indexes(text):
        if i >= start and text[i] in chars:
            return i
    return -1


def rfind_outside(text: str, chars: str) -> int:
    """Index of the last char of ``chars`` outside variables, or -1."""
    last = -1
    for i in outside_indexes(text):
        if text[i] in chars:
            last = i
    return last


def count_outside(text: str, chars: str) -> int:
    """Number of chars from ``chars`` outside variables."""
    return sum(1 for i in outside_indexes(text) if text[i] in chars)


def split_outside(text: str, sep: str) -> list[str]:
    """Split ``text`` at every single-char ``sep`` outside variables (like ``str.split``)."""
    out: list[str] = []
    prev = 0
    for i in outside_indexes(text):
        if text[i] == sep:
            out.append(text[prev:i])
            prev = i + 1
    out.append(text[prev:])
    return out


def find_str_outside(text: str, needle: str) -> int:
    """Index of the first occurrence of ``needle`` that starts outside variables, or -1."""
    outside = set(outside_indexes(text))
    idx = text.find(needle)
    while idx != -1:
        if all(j in outside for j in range(idx, idx + len(needle))):
            return idx
        idx = text.find(needle, idx + 1)
    return -1
