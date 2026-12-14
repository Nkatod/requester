"""Layer boundaries of ``src/requester`` (docs/ARCHITECTURE.md section 1, AGENTS.md section 6.1).

The check is a static AST walk over every ``*.py`` file, so it needs neither Qt nor importable
packages: layers that do not exist yet (``core``, ``app``, ``ui``, ``cli``) are simply skipped.
Set ``REQUESTER_ARCH_SRC`` to point the check at another source tree (used by the self-test that
proves the check fails on a violation).
"""

import ast
import os
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = Path(os.environ.get("REQUESTER_ARCH_SRC", REPO_ROOT / "src"))
PACKAGE = "requester"

QT_ROOTS = ("PySide6", "shiboken6")
UI_FORBIDDEN_CORE = ("requester.core.storage", "requester.core.http", "requester.core.history")
LAZY_QT_FILES = ("main.py", "__main__.py", "__init__.py")


@dataclass(slots=True, frozen=True)
class Violation:
    """One forbidden import."""

    file: str
    line: int
    module: str
    reason: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.reason}: import of {self.module}"


@dataclass(slots=True, frozen=True)
class ImportRef:
    line: int
    name: str
    lazy: bool  # inside a function body or under ``if TYPE_CHECKING``


def _matches(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def _is_type_checking(test: ast.expr) -> bool:
    match test:
        case ast.Name(id="TYPE_CHECKING") | ast.Attribute(attr="TYPE_CHECKING"):
            return True
    return False


def iter_imports(tree: ast.Module, package: tuple[str, ...]) -> Iterator[ImportRef]:
    """Yield every absolute module name imported in ``tree``.

    ``package`` is the dotted package of the file (``("requester", "core")`` for
    ``core/x.py``); it resolves relative imports. ``from a import b`` yields both ``a`` and
    ``a.b`` because ``b`` may itself be a submodule.
    """

    def walk(node: ast.AST, lazy: bool) -> Iterator[ImportRef]:
        for child in ast.iter_child_nodes(node):
            child_lazy = lazy
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                child_lazy = True
            if isinstance(child, ast.If) and _is_type_checking(child.test):
                yield from walk_body(child.body, True)
                yield from walk_body(child.orelse, lazy)
                continue
            if isinstance(child, ast.Import):
                for alias in child.names:
                    yield ImportRef(child.lineno, alias.name, lazy)
            elif isinstance(child, ast.ImportFrom):
                if child.level:
                    base = package[: len(package) - (child.level - 1)]
                    module = ".".join((*base, *([child.module] if child.module else [])))
                else:
                    module = child.module or ""
                yield ImportRef(child.lineno, module, lazy)
                for alias in child.names:
                    if alias.name != "*":
                        yield ImportRef(child.lineno, f"{module}.{alias.name}", lazy)
            else:
                yield from walk(child, child_lazy)

    def walk_body(body: list[ast.stmt], lazy: bool) -> Iterator[ImportRef]:
        for stmt in body:
            holder = ast.Module(body=[stmt], type_ignores=[])
            yield from walk(holder, lazy)

    yield from walk(tree, False)


def _layer_reason(layer: str, ref: ImportRef) -> str | None:
    """Why ``ref`` is forbidden in ``layer`` (``None`` if allowed)."""
    name = ref.name
    match layer:
        case "core":
            if _matches(name, QT_ROOTS):
                return "core must not use Qt"
            if _matches(name, ("requester.app", "requester.ui", "requester.cli")):
                return "core must not depend on app/ui/cli"
        case "cli":
            if _matches(name, QT_ROOTS):
                return "cli must not use Qt"
            if _matches(name, ("requester.app", "requester.ui")):
                return "cli must not depend on app/ui"
        case "app":
            if _matches(name, ("requester.ui",)):
                return "app must not depend on ui"
            if name.startswith("PySide6.") and not _matches(name, ("PySide6.QtCore",)):
                return "app may use only PySide6.QtCore"
        case "ui":
            if _matches(name, UI_FORBIDDEN_CORE):
                return "ui must reach storage/http/history only through app services"
        case "root":
            if not ref.lazy and (
                _matches(name, QT_ROOTS) or _matches(name, ("requester.app", "requester.ui"))
            ):
                return "Qt, app and ui must be imported lazily here"
    return None


def collect_violations(src_root: Path) -> list[Violation]:
    """Scan ``src_root/requester`` and return all layer violations (sorted)."""
    package_dir = src_root / PACKAGE
    found: set[Violation] = set()
    for path in sorted(package_dir.rglob("*.py")):
        rel = path.relative_to(package_dir)
        parts = rel.parts
        if len(parts) > 1 and parts[0] in ("core", "cli", "app", "ui"):
            layer = parts[0]
        elif len(parts) == 1 and rel.name in LAZY_QT_FILES:
            layer = "root"
        else:
            continue
        package = (PACKAGE, *parts[:-1])
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for ref in iter_imports(tree, package):
            reason = _layer_reason(layer, ref)
            if reason is not None:
                found.add(
                    Violation(rel.as_posix(), ref.line, ref.name, reason),
                )
    # ``from a import b`` yields ``a`` and ``a.b``: report each line/reason only once.
    unique: dict[tuple[str, int, str], Violation] = {}
    for violation in sorted(found, key=lambda v: (v.file, v.line, len(v.module))):
        unique.setdefault((violation.file, violation.line, violation.reason), violation)
    return list(unique.values())


# --------------------------------------------------------------------------- the real check


def test_layers_are_respected() -> None:
    assert (SRC_ROOT / PACKAGE).is_dir(), f"source tree not found: {SRC_ROOT / PACKAGE}"
    violations = collect_violations(SRC_ROOT)
    assert not violations, "layer violations:\n" + "\n".join(str(v) for v in violations)


def test_scan_actually_sees_sources() -> None:
    if "REQUESTER_ARCH_SRC" in os.environ:
        pytest.skip("custom source tree")
    files = list((SRC_ROOT / PACKAGE).rglob("*.py"))
    assert any(f.name == "main.py" for f in files)


def _import_all_in_subprocess(package: str, forbidden: tuple[str, ...]) -> None:
    pkg_dir = SRC_ROOT / PACKAGE / package
    if not (pkg_dir / "__init__.py").is_file():
        pytest.skip(f"requester.{package} does not exist yet")
    code = textwrap.dedent(
        f"""
        import importlib, pkgutil, sys
        import requester.{package} as pkg
        for info in pkgutil.walk_packages(pkg.__path__, "requester.{package}."):
            importlib.import_module(info.name)
        loaded = sorted(m for m in sys.modules if m in {forbidden!r} or
                        any(m.startswith(f + ".") for f in {forbidden!r}))
        assert not loaded, "forbidden modules were imported: " + ", ".join(loaded)
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(SRC_ROOT)},
        timeout=120,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.parametrize("package", ["core", "cli"])
def test_core_and_cli_import_without_qt(package: str) -> None:
    """Runtime counterpart of the static check: catches Qt pulled in by third-party code."""
    _import_all_in_subprocess(package, ("PySide6", "shiboken6"))


def test_app_imports_without_widgets_or_gui() -> None:
    _import_all_in_subprocess("app", ("PySide6.QtWidgets", "PySide6.QtGui", "requester.ui"))


# --------------------------------------------------------------------------- self-tests


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, source in files.items():
        path = tmp_path / PACKAGE / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source), encoding="utf-8")
    return tmp_path


VIOLATIONS = [
    ("core/a.py", "import PySide6", "core must not use Qt"),
    ("core/a.py", "from PySide6.QtCore import QObject", "core must not use Qt"),
    ("core/a.py", "import shiboken6", "core must not use Qt"),
    ("core/a.py", "def f():\n    from PySide6 import QtCore\n", "core must not use Qt"),
    ("core/a.py", "import requester.app.context", "core must not depend"),
    ("core/a.py", "from requester import ui", "core must not depend"),
    ("core/a.py", "from requester.cli import runner", "core must not depend"),
    ("core/sub/b.py", "from ...ui import widgets", "core must not depend"),
    ("core/sub/b.py", "from ... import app", "core must not depend"),
    ("cli/a.py", "import PySide6.QtCore", "cli must not use Qt"),
    ("cli/a.py", "from requester.app import services", "cli must not depend"),
    ("app/a.py", "from PySide6.QtWidgets import QWidget", "app may use only PySide6.QtCore"),
    ("app/a.py", "from PySide6.QtGui import QColor", "app may use only PySide6.QtCore"),
    ("app/a.py", "from PySide6 import QtWidgets", "app may use only PySide6.QtCore"),
    ("app/a.py", "import PySide6.QtGui", "app may use only PySide6.QtCore"),
    ("app/a.py", "from requester.ui.main import MainWindow", "app must not depend on ui"),
    ("ui/a.py", "from requester.core.storage import Repo", "ui must reach"),
    ("ui/a.py", "from requester.core import http", "ui must reach"),
    ("ui/a.py", "import requester.core.history.db", "ui must reach"),
    ("ui/a.py", "from ..core.storage import repo", "ui must reach"),
    ("main.py", "from PySide6.QtWidgets import QApplication", "must be imported lazily"),
    ("main.py", "import requester.ui", "must be imported lazily"),
    ("__main__.py", "from requester.app import AppContext", "must be imported lazily"),
]

CLEAN = [
    ("core/a.py", "import json\nfrom requester.core.models import Request\nfrom . import b"),
    ("core/a.py", "from requester.core import storage, http"),
    ("cli/a.py", "from requester.core.runner import run"),
    ("app/a.py", "from PySide6.QtCore import QObject, Signal\nfrom PySide6 import QtCore"),
    ("app/a.py", "from requester.core.http import HttpTransport"),
    ("ui/a.py", "from PySide6.QtWidgets import QWidget\nfrom requester.app.services import S"),
    ("ui/a.py", "from requester.core.models import Request"),
    (
        "main.py",
        """
        from typing import TYPE_CHECKING
        if TYPE_CHECKING:
            from PySide6.QtWidgets import QMainWindow
        def run():
            from PySide6.QtWidgets import QApplication
            from requester.ui.main import MainWindow
        """,
    ),
    ("other.py", "import PySide6.QtWidgets"),  # modules outside the layers are not checked
]


@pytest.mark.parametrize(("rel", "source", "reason"), VIOLATIONS)
def test_checker_detects_violation(tmp_path: Path, rel: str, source: str, reason: str) -> None:
    src = _tree(tmp_path, {rel: source})
    violations = collect_violations(src)
    assert violations, f"{source!r} in {rel} was not flagged"
    assert reason in violations[0].reason
    assert violations[0].file == rel


@pytest.mark.parametrize(("rel", "source"), CLEAN)
def test_checker_accepts_allowed_imports(tmp_path: Path, rel: str, source: str) -> None:
    assert collect_violations(_tree(tmp_path, {rel: source})) == []


def test_checker_reports_each_line_once(tmp_path: Path) -> None:
    src = _tree(tmp_path, {"core/a.py": "from PySide6 import QtCore, QtGui\n"})
    assert len(collect_violations(src)) == 1


def test_missing_layers_do_not_fail(tmp_path: Path) -> None:
    assert collect_violations(_tree(tmp_path, {"__init__.py": '__version__ = "0"\n'})) == []


def test_architecture_test_fails_on_a_real_violation(tmp_path: Path) -> None:
    """End to end: run the actual test against a tree with a violation and expect a failure."""
    src = _tree(tmp_path, {"core/bad.py": "from PySide6.QtWidgets import QWidget\n"})
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{__file__}::test_layers_are_respected",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env={**os.environ, "REQUESTER_ARCH_SRC": str(src)},
        timeout=120,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "core/bad.py:1" in result.stdout
