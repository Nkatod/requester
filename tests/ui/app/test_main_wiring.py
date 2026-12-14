"""Command-line wiring of main.py: --portable, --workspace, --log-level, --reset-ui."""

import json
import logging
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from requester.main import build_parser, create_app_context


def test_portable_puts_everything_into_data_in_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    args = build_parser().parse_args(["--portable"])
    context = create_app_context(args)
    try:
        assert context.paths.portable is True
        logging.getLogger("requester.t").warning("portable log line")
    finally:
        context.close()
    data = tmp_path / "data"
    assert (data / "settings.json").is_file()
    assert "portable log line" in (data / "logs" / "requester.log").read_text(encoding="utf-8")
    assert context.workspace_dir == data / "workspaces" / "default"
    # nothing else was created next to ./data
    assert [p.name for p in tmp_path.iterdir()] == ["data"]


def test_portable_flag_file_is_honoured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "portable.flag").write_text("", encoding="utf-8")
    context = create_app_context(build_parser().parse_args([]))
    try:
        assert context.paths.config_dir == tmp_path / "data"
    finally:
        context.close()


def test_arguments_are_passed_to_the_context(tmp_path: Path) -> None:
    from requester.app.paths import AppPaths

    paths = AppPaths.under(tmp_path / "cfg")
    paths.ensure_dirs()
    paths.settings_file.write_text(
        json.dumps({"ui": {"sidebar_collapsed": True}}), encoding="utf-8"
    )
    args = build_parser().parse_args(
        ["--workspace", str(tmp_path / "ws"), "--log-level", "debug", "--reset-ui"]
    )
    context = create_app_context(args, paths)
    try:
        assert context.workspace_dir == (tmp_path / "ws").resolve()
        assert logging.getLogger("requester").level == logging.DEBUG
        assert context.settings.get().ui.sidebar_collapsed is False  # --reset-ui
    finally:
        context.close()


def test_gui_start_and_exit_in_a_subprocess(tmp_path: Path) -> None:
    """``main()`` builds the context, shows the window, runs the loop, saves and cleans up."""
    code = textwrap.dedent(
        """
        import sys
        from PySide6.QtWidgets import QApplication
        import logging

        def fake_exec() -> int:  # do not block in the event loop
            logging.getLogger("requester.probe").warning("Authorization: Bearer SUBPROC-LEAK-1")
            return 0

        QApplication.exec = staticmethod(fake_exec)
        from requester.main import main
        sys.exit(main(["--portable", "--workspace", "ws", "--log-level", "INFO"]))
        """
    )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "data" / "settings.json").is_file()
    log = (tmp_path / "data" / "logs" / "requester.log").read_text(encoding="utf-8")
    assert "starting" in log
    assert "shutting down" in log
    assert "SUBPROC-LEAK-1" not in log
    assert "Authorization: ***" in log
    # no unredacted console handler (a stray logging.basicConfig would leak the token)
    assert "SUBPROC-LEAK-1" not in result.stderr
