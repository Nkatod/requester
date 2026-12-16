"""Bulk Edit text format: ``Key: Value`` per line, ``//`` prefix marks a disabled row.

Pure functions (no Qt). Descriptions, content types, file rows and other attributes that the
text cannot carry are kept by :func:`merge_rows`, which matches parsed lines with the previous
rows, so a round trip table -> text -> table loses nothing.
"""

from dataclasses import replace

from requester.ui.widgets.kv_table.data import KvRow

DISABLED_PREFIX = "//"
FILE_SEPARATOR = "; "


def _value_text(row: KvRow) -> str:
    return FILE_SEPARATOR.join(row.files) if row.kind == "file" else row.value


def format_rows(rows: list[KvRow]) -> str:
    """Render rows as bulk text."""
    lines = []
    for row in rows:
        line = f"{row.key}: {_value_text(row)}"
        lines.append(line if row.enabled else f"{DISABLED_PREFIX} {line}")
    return "\n".join(lines)


def _split(line: str, *, first_of_both: bool) -> tuple[str, str]:
    colon = line.find(":")
    equals = line.find("=")
    if first_of_both:
        candidates = [i for i in (colon, equals) if i >= 0]
        index = min(candidates) if candidates else -1
    else:  # bulk text: ':' wins, '=' only when there is no colon at all
        index = colon if colon >= 0 else equals
    if index < 0:
        return line.strip(), ""
    value = line[index + 1 :]
    if value.startswith(" "):
        value = value[1:]
    return line[:index].strip(), value.rstrip("\r")


def parse_lines(text: str, *, first_of_both: bool = False) -> list[KvRow]:
    """Parse ``Key: Value`` / ``key=value`` lines into rows (blank lines are skipped).

    ``first_of_both`` splits at whichever of ``:`` and ``=`` comes first (pasting);
    otherwise a colon wins (Bulk Edit).
    """
    rows: list[KvRow] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        enabled = True
        if line.startswith(DISABLED_PREFIX):
            enabled = False
            line = line[len(DISABLED_PREFIX) :].lstrip()
            if not line:
                continue
        key, value = _split(line, first_of_both=first_of_both)
        rows.append(KvRow(key=key, value=value, enabled=enabled))
    return rows


def merge_rows(parsed: list[KvRow], previous: list[KvRow]) -> list[KvRow]:
    """Carry attributes absent from the text over from ``previous`` rows with the same key.

    Each previous row is used at most once; a row at the same position wins over a later one.
    File rows keep their kind: the text after the colon is their file list.
    """
    used: set[int] = set()
    result: list[KvRow] = []
    for position, row in enumerate(parsed):
        match = None
        if position < len(previous) and position not in used and previous[position].key == row.key:
            match = position
        else:
            for i, old in enumerate(previous):
                if i not in used and old.key == row.key:
                    match = i
                    break
        if match is None:
            result.append(row)
            continue
        used.add(match)
        old = previous[match]
        if old.kind == "file":
            files = tuple(p.strip() for p in row.value.split(";") if p.strip())
            result.append(replace(old, enabled=row.enabled, files=files))
        else:
            result.append(replace(old, value=row.value, enabled=row.enabled))
    return result
