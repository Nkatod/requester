"""Colours live only in ``ui/theme`` (UI_SPEC 2, ADR-009): no hex literals elsewhere in ``ui/``."""

import re
from pathlib import Path

UI = Path(__file__).resolve().parents[2] / "src" / "requester" / "ui"
HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def test_ui_has_no_hex_colors_outside_theme():
    offenders = [
        f"{path.relative_to(UI)}:{n}"
        for path in UI.rglob("*.py")
        if "theme" not in path.relative_to(UI).parts[:1]
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if HEX.search(line)
    ]
    assert not offenders, offenders


def test_only_tokens_py_defines_hex_in_theme():
    theme = UI / "theme"
    for path in theme.glob("*.py"):
        if path.name == "tokens.py":
            continue
        assert not HEX.search(path.read_text(encoding="utf-8")), path.name
