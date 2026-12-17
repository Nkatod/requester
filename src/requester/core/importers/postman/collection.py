"""Postman collections v2.0 / v2.1 -> ``Collection`` (docs/DATA_MODEL.md section 8).

The tree is walked iteratively (explicit stack), so very wide or deep collections never hit
the interpreter's recursion limit; folders nested deeper than ``MAX_FOLDER_DEPTH`` are
rejected with ``ImportError_`` (the recursive models serialize only down to about 45 levels).

What does not fit the models is kept in ``extras`` of the collection / folder / request at
the same key path as in the Postman file (see ``mapping.py``). Warnings and errors carry
item names and fixed texts only - never header values, bodies, tokens or variable values.
"""

import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Final

from pydantic import JsonValue
from pydantic import ValidationError as PydanticValidationError

from ...errors import ImportError_
from ...models import Auth, Collection, Folder, Item, Request, Script, new_id
from .._text import replace_surrogates
from ..registry import ImportResult
from ..report import ImportCode, ImportReport
from .mapping import (
    ImportContext,
    Obj,
    convert_auth,
    convert_events,
    convert_examples,
    convert_request_parts,
    convert_settings,
    rest,
)
from .variables import convert_variables, description_text

__all__ = ["COLLECTION_IMPORTER_ID", "MAX_FOLDER_DEPTH", "PostmanCollectionImporter"]

log = logging.getLogger(__name__)

COLLECTION_IMPORTER_ID: Final = "postman.collection"
MAX_FOLDER_DEPTH: Final = 32
"""Deepest folder nesting that is imported."""

_COLLECTION_SCHEMA_RE: Final = re.compile(r"getpostman\.com/json/collection/|/collection/v\d")
_VERSION_RE: Final = re.compile(r"/v(\d+)\.(\d+)")
_FILE_SUFFIXES: Final = (".json", ".postman_collection")

_COLLECTION_CONSUMED: Final = frozenset({"info", "item", "auth", "event", "variable"})
_INFO_CONSUMED: Final = frozenset({"_postman_id", "name", "description"})
_FOLDER_CONSUMED: Final = frozenset(
    {"name", "id", "description", "item", "auth", "event", "variable"}
)
_REQUEST_CONSUMED: Final = frozenset(
    {"name", "id", "description", "request", "response", "event", "protocolProfileBehavior"}
)


class PostmanCollectionImporter:
    """Importer of Postman collection exports (v2.0 and v2.1)."""

    id = COLLECTION_IMPORTER_ID
    label = "Postman collection"

    def __init__(self, id_factory: Callable[[], str] = new_id) -> None:
        """``id_factory`` makes the ids of items that have no usable id (tests inject a
        deterministic one)."""
        self._id_factory = id_factory

    def detect(self, data: JsonValue) -> float:
        """1.0 for a Postman collection ``info.schema``; lower for ``info`` + ``item`` without
        it; 0.3 for the old v1 layout (``import_`` then explains that it is not supported)."""
        if not isinstance(data, dict):
            return 0.0
        info = data.get("info")
        if isinstance(info, dict):
            schema = info.get("schema")
            if isinstance(schema, str) and _COLLECTION_SCHEMA_RE.search(schema):
                return 1.0
            if isinstance(data.get("item"), list):
                return 0.9 if isinstance(info.get("name"), str) else 0.7
            return 0.0
        if _is_v1(data):
            return 0.3
        return 0.0

    def import_(self, data: JsonValue, *, source_name: str = "") -> ImportResult:
        """Convert a collection export.

        Raises:
            ImportError_: not a collection, collection v1, ``item`` is not a list, or the
                folders are nested too deeply.
        """
        report = ImportReport(importer_id=self.id, source_name=source_name)
        document = replace_surrogates(data, report)
        if not isinstance(document, dict):
            raise ImportError_(
                "Postman collection: top level is not an object",
                user_message="The file is not a Postman collection export.",
            )
        if _is_v1(document):
            raise ImportError_(
                "Postman collection v1 is not supported",
                user_message=(
                    "This is a Postman Collection v1 file, which is not supported. "
                    "Export the collection again as Collection v2.1."
                ),
            )
        ctx = ImportContext(report=report, id_factory=self._id_factory)

        info = document.get("info")
        if not isinstance(info, dict):
            if info is not None:
                raise ImportError_(
                    "Postman collection: 'info' is not an object",
                    user_message="The file is not a valid Postman collection: 'info' is broken.",
                )
            report.warn(ImportCode.OTHER, "The collection has no 'info' section", "info")
            info = {}
        _check_schema(info, report)

        items_raw = document.get("item")
        if items_raw is None:
            report.warn(ImportCode.OTHER, "The collection has no 'item' list; it is empty", "item")
            items_raw = []
        elif not isinstance(items_raw, list):
            raise ImportError_(
                "Postman collection: 'item' is not a list",
                user_message="The file is not a valid Postman collection: 'item' must be a list.",
            )

        name = info.get("name")
        if not isinstance(name, str) or not name.strip():
            name = _name_from_source(source_name)
            report.warn(
                ImportCode.MISSING_NAME, "The collection has no name; a name was generated", "info"
            )
        collection_id, original_id = ctx.claim_id(info.get("_postman_id"), "collection")
        info_left = rest(info, _INFO_CONSUMED)
        if original_id is not None:
            info_left["_postman_id"] = original_id

        auth, auth_left = convert_auth(document.get("auth"), ctx, default="noauth")
        scripts, event_left = convert_events(document.get("event"), ctx)
        variables = convert_variables(
            document.get("variable"), report, list_name="variable", id_as_key=True
        )
        extras = rest(document, _COLLECTION_CONSUMED)
        _put(extras, "info", info_left)
        _put(extras, "auth", auth_left)
        _put(extras, "event", event_left)

        items = self._convert_tree(items_raw, ctx)
        collection = Collection(
            id=collection_id,
            name=name,
            description=description_text(info.get("description")),
            auth=auth,
            scripts=scripts,
            variables=variables,
            items=items,
            extras=extras,
        )

        counts = report.counts
        counts.collections = 1
        counts.variables += len(variables)
        counts.secret_variables += sum(1 for v in variables if v.type == "secret")
        log.info(
            "imported Postman collection: %d folders, %d requests, %d examples",
            counts.folders,
            counts.requests,
            counts.examples,
        )
        return ImportResult(collections=[collection], report=report)

    # ------------------------------------------------------------------- tree

    def _convert_tree(self, items_raw: list[JsonValue], ctx: ImportContext) -> list[Item]:
        root = _Frame(iter(enumerate(items_raw)))
        stack = [root]
        while stack:
            frame = stack[-1]
            entry = next(frame.entries, None)
            if entry is None:
                stack.pop()
                if frame.folder is not None:
                    ctx.names.pop()
                    frame.folder.items = frame.children
                    stack[-1].children.append(frame.folder.build())
                continue
            index, node = entry
            if not isinstance(node, dict):
                ctx.warn(
                    ImportCode.INVALID_ENTRY, "An item is not an object; skipped", f"item[{index}]"
                )
            elif "item" in node:
                if len(stack) > MAX_FOLDER_DEPTH:
                    raise ImportError_(
                        "folders nested too deeply",
                        user_message=(
                            f"The collection has folders nested deeper than {MAX_FOLDER_DEPTH} "
                            "levels and cannot be imported."
                        ),
                    )
                folder = self._open_folder(node, index, ctx)
                children = node["item"]
                if not isinstance(children, list):
                    ctx.warn(ImportCode.INVALID_ENTRY, "The folder 'item' is not a list; empty")
                    children = []
                stack.append(_Frame(iter(enumerate(children)), folder=folder))
            elif "request" in node:
                request = self._convert_request(node, index, ctx)
                if request is not None:
                    frame.children.append(request)
            else:
                ctx.warn(
                    ImportCode.INVALID_ENTRY,
                    "An item is neither a folder nor a request; skipped",
                    f"item[{index}]",
                )
        return root.children

    def _open_folder(self, node: Obj, index: int, ctx: ImportContext) -> _FolderData:
        name = _item_name(node.get("name"), "Untitled folder", index, ctx)
        ctx.names.append(name)
        folder_id, original_id = ctx.claim_id(node.get("id"), "folder")
        auth, auth_left = convert_auth(node.get("auth"), ctx, default="inherit")
        scripts, event_left = convert_events(node.get("event"), ctx)
        extras = rest(node, _FOLDER_CONSUMED)
        _put(extras, "id", original_id)
        _put(extras, "auth", auth_left)
        _put(extras, "event", event_left)
        if node.get("variable") is not None:
            ctx.warn(
                ImportCode.OTHER,
                "Folder variables are not supported; they were kept in extras only",
                "variable",
            )
            extras["variable"] = node["variable"]
        ctx.report.counts.folders += 1
        return _FolderData(
            id=folder_id,
            name=name,
            description=description_text(node.get("description")),
            auth=auth,
            scripts=scripts,
            extras=extras,
        )

    def _convert_request(self, node: Obj, index: int, ctx: ImportContext) -> Request | None:
        name = _item_name(node.get("name"), "Untitled request", index, ctx)
        ctx.names.append(name)
        try:
            request_id, original_id = ctx.claim_id(node.get("id"), "request")
            parts = convert_request_parts(node.get("request"), ctx)
            settings, settings_left = convert_settings(node.get("protocolProfileBehavior"), ctx)
            scripts, event_left = convert_events(node.get("event"), ctx)
            examples, response_left = convert_examples(node.get("response"), parts, ctx)
            extras = rest(node, _REQUEST_CONSUMED)
            _put(extras, "id", original_id)
            _put(extras, "request", parts.leftover)
            _put(extras, "protocolProfileBehavior", settings_left)
            _put(extras, "event", event_left)
            _put(extras, "response", response_left)
            request = Request(
                id=request_id,
                name=name,
                description=parts.description or description_text(node.get("description")),
                method=parts.method,
                url=parts.url,
                headers=parts.headers,
                body=parts.body,
                auth=parts.auth,
                scripts=scripts,
                settings=settings,
                examples=examples,
                extras=extras,
            )
        except PydanticValidationError, ValueError, TypeError:
            ctx.report.error(
                ImportCode.INVALID_ENTRY, "The request could not be imported", ctx.where()
            )
            return None
        finally:
            ctx.names.pop()
        ctx.report.counts.requests += 1
        ctx.report.counts.examples += len(examples)
        return request


# ----------------------------------------------------------------------------- helpers


@dataclass(slots=True)
class _FolderData:
    """A folder whose children are still being converted."""

    id: str
    name: str
    description: str
    auth: Auth
    scripts: list[Script]
    extras: Obj
    items: list[Item] = field(default_factory=list)

    def build(self) -> Folder:
        return Folder(
            id=self.id,
            name=self.name,
            description=self.description,
            auth=self.auth,
            scripts=self.scripts,
            items=self.items,
            extras=self.extras,
        )


@dataclass(slots=True)
class _Frame:
    """One level of the explicit stack: the entries still to convert and the results so far."""

    entries: Iterator[tuple[int, JsonValue]]
    children: list[Item] = field(default_factory=list)
    folder: _FolderData | None = None


def _put(extras: Obj, key: str, value: JsonValue) -> None:
    """Store a leftover only when there is something to keep."""
    if value not in (None, {}, []):
        extras[key] = value


def _is_v1(data: Obj) -> bool:
    return (
        "info" not in data
        and isinstance(data.get("requests"), list)
        and ("order" in data or "folders" in data)
    )


def _check_schema(info: Obj, report: ImportReport) -> None:
    schema = info.get("schema")
    if not isinstance(schema, str):
        report.warn(
            ImportCode.OTHER,
            "The collection has no schema version; imported as v2.1",
            "info.schema",
        )
        return
    match = _VERSION_RE.search(schema)
    version = (int(match.group(1)), int(match.group(2))) if match else None
    if version is not None and version[0] == 1:
        raise ImportError_(
            "Postman collection v1 is not supported",
            user_message=(
                "This is a Postman Collection v1 file, which is not supported. "
                "Export the collection again as Collection v2.1."
            ),
        )
    if version not in ((2, 0), (2, 1)):
        report.warn(
            ImportCode.OTHER,
            "The collection schema version is not recognized; imported as v2.1",
            "info.schema",
        )


def _item_name(raw: JsonValue, fallback: str, index: int, ctx: ImportContext) -> str:
    if isinstance(raw, str) and raw.strip():
        return raw
    ctx.warn(
        ImportCode.MISSING_NAME,
        f"An item has no name; '{fallback}' is used",
        f"item[{index}]",
    )
    return fallback


def _name_from_source(source_name: str) -> str:
    name = source_name.strip()
    changed = True
    while changed:
        changed = False
        for suffix in _FILE_SUFFIXES:
            if name.lower().endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                changed = True
    return name or "Imported collection"
