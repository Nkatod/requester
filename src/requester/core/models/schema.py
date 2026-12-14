"""Export the JSON Schema of the models (reference only, not used at runtime).

Run ``uv run python -m requester.core.models.schema [OUT_DIR]``: writes one
``<name>.json`` per top-level model into ``docs/schema`` (or ``OUT_DIR``).
"""

import json
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import TypeAdapter

from .app_settings import AppSettings
from .base import RequesterModel
from .collection import Collection, Folder, Request
from .example import Example
from .execution import ExecutionResult, PreparedRequest, ResponseData
from .variables import Environment, Globals

__all__ = ["SCHEMA_MODELS", "default_output_dir", "export_schemas", "main", "model_schema"]

# File name (without extension) -> model. Folder/Request are the members of Collection.items.
SCHEMA_MODELS: dict[str, type[RequesterModel]] = {
    "collection": Collection,
    "folder": Folder,
    "request": Request,
    "example": Example,
    "environment": Environment,
    "globals": Globals,
    "settings": AppSettings,
    "prepared_request": PreparedRequest,
    "response": ResponseData,
    "execution_result": ExecutionResult,
}


def default_output_dir() -> Path:
    """``docs/schema`` of the repository (this file lives in ``src/requester/core/models``)."""
    return Path(__file__).resolve().parents[4] / "docs" / "schema"


def model_schema(model: type[RequesterModel]) -> dict[str, object]:
    """JSON Schema of ``model`` in validation mode (what files may contain), keyed by alias."""
    return TypeAdapter(model).json_schema(by_alias=True, mode="validation")


def export_schemas(out_dir: Path) -> list[Path]:
    """Write ``<name>.json`` for every model of :data:`SCHEMA_MODELS`; return the paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, model in SCHEMA_MODELS.items():
        path = out_dir / f"{name}.json"
        text = json.dumps(model_schema(model), indent=2, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
    return written


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of ``python -m requester.core.models.schema``."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1:
        print("usage: python -m requester.core.models.schema [OUT_DIR]", file=sys.stderr)
        return 2
    out_dir = Path(args[0]) if args else default_output_dir()
    for path in export_schemas(out_dir):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
