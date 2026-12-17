"""``requester run`` logs to the console through the redaction filter."""

import os
import subprocess
import sys
import textwrap


def test_cli_console_log_is_redacted() -> None:
    code = textwrap.dedent(
        """
        import logging
        from requester.main import main

        assert main(["run"]) != 0  # the stub; it configures logging first
        logging.getLogger("requester.cli").warning("shown: Authorization: Bearer LEAKCLI-123456")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ},
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "shown: Authorization: ***" in result.stderr
    assert "LEAKCLI" not in result.stderr
