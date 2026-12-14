"""Tiny reporting helpers shared by the spike scripts."""

import sys
import traceback
import warnings
from collections.abc import Callable
from typing import Any

warnings.simplefilter("ignore")
# Windows consoles are not UTF-8 by default.
sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]


def section(title: str) -> None:
    print(f"\n=== {title}")


def short(v: Any, n: int = 220) -> str:
    s = repr(v) if not isinstance(v, str) else v
    return s if len(s) <= n else s[:n] + "..."


def t(label: str, fn: Callable[[], Any], *, tb: bool = False) -> Any:
    """Run fn, print `label: result` or `label: !! ExcType: message`."""
    try:
        res = fn()
    except Exception as e:  # spike: report everything
        print(f"  {label}: !! {type(e).__name__}: {short(str(e))}")
        if tb:
            traceback.print_exc()
        return None
    print(f"  {label}: {short(res)}")
    return res
