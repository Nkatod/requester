"""Behaviour of the shared ``conftest.py``: option ``--run-network``, auto-markers, platform."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

SAMPLE_TESTS = """
import os
import sys
import pytest

@pytest.mark.network
def test_needs_internet():
    pass

@pytest.mark.windows_only
def test_windows_only():
    assert sys.platform == "win32"

def test_offscreen_platform():
    assert os.environ["QT_QPA_PLATFORM"] == "offscreen"

def test_uses_http2(http2_server):
    pass
"""


def _run_sample(tmp_path: Path, *args: str, marker: str = "unit and not http2") -> str:
    tests_dir = tmp_path / "suite"
    (tests_dir / "unit").mkdir(parents=True, exist_ok=True)
    (tests_dir / "conftest.py").write_text(
        (REPO_ROOT / "tests" / "conftest.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tests_dir / "unit" / "test_sample.py").write_text(SAMPLE_TESTS, encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(tests_dir),
            "-v",
            "-rs",
            "-p",
            "no:cacheprovider",
            "-m",
            marker,
            "--import-mode=importlib",
            *args,
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT), "QT_QPA_PLATFORM": "xcb"},
        timeout=120,
    )
    return result.stdout + result.stderr


def test_network_tests_are_skipped_by_default(tmp_path: Path) -> None:
    output = _run_sample(tmp_path)
    assert "needs --run-network" in output
    assert "test_offscreen_platform PASSED" in output  # also proves QT_QPA_PLATFORM is forced


def test_run_network_flag_enables_network_tests(tmp_path: Path) -> None:
    output = _run_sample(tmp_path, "--run-network")
    assert "needs --run-network" not in output
    assert "test_needs_internet PASSED" in output


def test_directory_marker_and_http2_marker_are_applied(tmp_path: Path) -> None:
    default = _run_sample(tmp_path)
    assert "1 deselected" in default  # test_uses_http2 is auto-marked ``http2``
    http2 = _run_sample(tmp_path, marker="http2")
    assert "test_uses_http2 PASSED" in http2
    assert "3 deselected" in http2  # the other three are only ``unit``


@pytest.mark.skipif(sys.platform == "win32", reason="checks the non-Windows skip")
def test_windows_only_is_skipped_elsewhere(tmp_path: Path) -> None:
    assert "Windows only" in _run_sample(tmp_path)
