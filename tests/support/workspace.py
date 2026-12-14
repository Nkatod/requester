"""Helpers that create workspace folders on disk (layout: docs/DATA_MODEL.md section 3)."""

import json
from pathlib import Path

WORKSPACE_FILE = "requester.workspace.json"
WORKSPACE_ID = "00000000-0000-4000-8000-0000000000aa"


def make_workspace(root: Path, name: str = "Test Workspace") -> Path:
    """Create a minimal empty workspace in ``root`` and return ``root``."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "collections").mkdir(exist_ok=True)
    (root / "environments").mkdir(exist_ok=True)
    (root / ".local").mkdir(exist_ok=True)
    (root / ".local" / ".gitignore").write_text("*\n", encoding="utf-8")
    _write_json(
        root / WORKSPACE_FILE,
        {
            "schema": "requester.workspace/1",
            "id": WORKSPACE_ID,
            "name": name,
            "created_at": "2026-01-01T00:00:00Z",
            "collections_order": [],
            "environments_order": [],
        },
    )
    _write_json(root / "globals.json", {"schema": "requester.globals/1", "variables": []})
    return root


def _write_json(path: Path, data: dict[str, object]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
