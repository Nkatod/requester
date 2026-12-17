"""Registry of importers (docs/ARCHITECTURE.md section 10).

An importer is any object with ``id``, ``label``, ``detect(data) -> confidence`` and
``import_(data, *, source_name) -> ImportResult``. Importers do not know about each other
and the registry does not know about concrete formats: a new format is added by
registering its importer (for Postman - in ``requester.core.importers.postman``).

Besides dispatching, this module turns raw bytes / files into JSON data safely
(UTF-8 with BOM, size limit, nesting limit) so that every failure surfaces as
``ImportError_`` with a text suitable for the user and never as a crash.
"""

import codecs
import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pydantic import JsonValue
from pydantic import ValidationError as PydanticValidationError

from ..errors import ImportError_, RequesterError
from ..models import Collection, Environment, Globals
from .report import ImportReport

__all__ = [
    "MAX_IMPORT_BYTES",
    "Detection",
    "ImportResult",
    "Importer",
    "ImporterRegistry",
    "parse_json_bytes",
    "read_import_file",
]

log = logging.getLogger(__name__)

MAX_IMPORT_BYTES = 64 * 1024 * 1024
"""Largest file / byte string accepted for import (64 MiB)."""

_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    # UTF-32 LE starts with the UTF-16 LE BOM, so it must be checked first.
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


@dataclass(slots=True)
class ImportResult:
    """What an import produced. Unused parts stay empty / ``None``."""

    collections: list[Collection] = field(default_factory=list)
    environments: list[Environment] = field(default_factory=list)
    globals: Globals | None = None
    report: ImportReport = field(default_factory=ImportReport)


@runtime_checkable
class Importer(Protocol):
    """A format importer."""

    @property
    def id(self) -> str:
        """Stable identifier, e.g. ``"postman.environment"``."""
        ...

    @property
    def label(self) -> str:
        """Human-readable name (English, shown in the UI)."""
        ...

    def detect(self, data: JsonValue) -> float:
        """Confidence in ``[0, 1]`` that ``data`` is in this format (0 - not mine).

        Must be cheap and must not raise on arbitrary data.
        """
        ...

    def import_(self, data: JsonValue, *, source_name: str = "") -> ImportResult:
        """Convert ``data``; raise ``ImportError_`` when it cannot be done at all."""
        ...


@dataclass(slots=True, frozen=True)
class Detection:
    """An importer that recognized the data, with its confidence."""

    importer: Importer
    confidence: float


class ImporterRegistry:
    """Ordered set of importers; on equal confidence the one registered first wins."""

    def __init__(self, importers: Iterable[Importer] = ()) -> None:
        self._importers: dict[str, Importer] = {}
        for importer in importers:
            self.register(importer)

    @property
    def importers(self) -> tuple[Importer, ...]:
        """Registered importers in registration order."""
        return tuple(self._importers.values())

    def register(self, importer: Importer) -> None:
        """Add an importer. Raises ``ValueError`` for a duplicate ``id`` (programming error)."""
        if importer.id in self._importers:
            raise ValueError(f"importer {importer.id!r} is already registered")
        self._importers[importer.id] = importer

    def get(self, importer_id: str) -> Importer | None:
        """Importer by id or ``None``."""
        return self._importers.get(importer_id)

    def detect(self, data: JsonValue) -> list[Detection]:
        """All importers with confidence > 0, best first (stable for equal values)."""
        found: list[Detection] = []
        for importer in self._importers.values():
            try:
                confidence = float(importer.detect(data))
            except Exception as exc:  # a broken detector must not break the others
                log.warning("importer %s: detect failed (%s)", importer.id, type(exc).__name__)
                continue
            if confidence > 0:
                found.append(Detection(importer, min(confidence, 1.0)))
        found.sort(key=lambda d: d.confidence, reverse=True)
        return found

    def import_data(
        self, data: JsonValue, *, source_name: str = "", importer_id: str | None = None
    ) -> ImportResult:
        """Import already parsed JSON data with the best matching (or the named) importer.

        Raises:
            ImportError_: format not recognized, unknown ``importer_id``, or the importer
                failed. The texts never contain values from ``data``.
        """
        if importer_id is not None:
            importer = self.get(importer_id)
            if importer is None:
                raise ImportError_(
                    f"unknown importer {importer_id!r}",
                    user_message="This import format is not supported.",
                )
        else:
            detected = self.detect(data)
            if not detected:
                raise ImportError_(
                    "no importer recognized the data",
                    user_message=(
                        "The file format is not recognized. "
                        "Expected a Postman collection, environment or globals export."
                    ),
                )
            importer = detected[0].importer
        result = self._run(importer, data, source_name)
        result.report.importer_id = result.report.importer_id or importer.id
        result.report.source_name = result.report.source_name or source_name
        return result

    def import_bytes(
        self, raw: bytes, *, source_name: str = "", importer_id: str | None = None
    ) -> ImportResult:
        """Parse ``raw`` as JSON (see :func:`parse_json_bytes`) and import it."""
        data = parse_json_bytes(raw, source_name=source_name)
        return self.import_data(data, source_name=source_name, importer_id=importer_id)

    def import_file(self, path: Path, *, importer_id: str | None = None) -> ImportResult:
        """Read ``path`` and import it. ``source_name`` is the file name."""
        raw = read_import_file(path)
        return self.import_bytes(raw, source_name=path.name, importer_id=importer_id)

    @staticmethod
    def _run(importer: Importer, data: JsonValue, source_name: str) -> ImportResult:
        try:
            return importer.import_(data, source_name=source_name)
        except RequesterError:
            raise
        except PydanticValidationError as exc:
            # Only locations and generic messages: ``input`` may be a secret value.
            lines = [
                f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['msg']}"
                for err in exc.errors(include_input=False, include_url=False)
            ]
            raise ImportError_(
                f"{importer.id}: data does not fit the model",
                user_message="The file contains data that cannot be imported.",
                details="\n".join(lines[:20]),
            ) from None
        except RecursionError:
            raise ImportError_(
                f"{importer.id}: data is nested too deeply",
                user_message="The file is nested too deeply to be imported.",
            ) from None
        except Exception as exc:  # importer bug on odd input: report, never crash the caller
            log.warning("importer %s crashed (%s)", importer.id, type(exc).__name__)
            raise ImportError_(
                f"{importer.id}: unexpected {type(exc).__name__}",
                user_message="The file could not be imported.",
                details=type(exc).__name__,
            ) from None


def read_import_file(path: Path) -> bytes:
    """Read an import file, enforcing ``MAX_IMPORT_BYTES``.

    Raises:
        ImportError_: the file is missing, unreadable or too large.
    """
    try:
        size = path.stat().st_size
        if size > MAX_IMPORT_BYTES:
            raise _too_large(path.name)
        raw = path.read_bytes()
    except RequesterError:
        raise
    except OSError as exc:
        raise ImportError_(
            f"cannot read {path.name}",
            user_message=f"Could not read the file {path.name}.",
            details=exc.strerror or type(exc).__name__,
        ) from None
    if len(raw) > MAX_IMPORT_BYTES:  # grew while reading
        raise _too_large(path.name)
    return raw


def parse_json_bytes(raw: bytes, *, source_name: str = "") -> JsonValue:
    """Decode (UTF-8 with or without BOM; UTF-16/32 with BOM) and parse JSON.

    Raises:
        ImportError_: empty, too large, not decodable, not valid JSON, contains
            ``NaN``/``Infinity`` or is nested too deeply. The message names the position
            of a syntax error but never quotes the content.
    """
    what = source_name or "The file"
    if len(raw) > MAX_IMPORT_BYTES:
        raise _too_large(source_name)
    encoding = next((enc for bom, enc in _BOMS if raw.startswith(bom)), "utf-8")
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        raise ImportError_(
            "file is not valid UTF-8",
            user_message=f"{what} is not a valid UTF-8 text file.",
        ) from None
    if not text.strip():
        raise ImportError_("file is empty", user_message=f"{what} is empty.")
    try:
        data: JsonValue = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise ImportError_(
            f"invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})",
            user_message=(
                f"{what} is not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg})."
            ),
        ) from None
    except RecursionError:
        raise ImportError_(
            "JSON is nested too deeply",
            user_message=f"{what} is nested too deeply to be imported.",
        ) from None
    except ValueError as exc:  # NaN / Infinity, absurdly long integers
        raise ImportError_(
            "unsupported JSON value",
            user_message=f"{what} contains a value that is not allowed in JSON.",
            details=type(exc).__name__,
        ) from None
    return data


def _reject_constant(name: str) -> Any:
    raise ValueError(f"unsupported constant {name}")


def _too_large(name: str) -> ImportError_:
    limit = MAX_IMPORT_BYTES // (1024 * 1024)
    return ImportError_(
        "file is too large",
        user_message=f"{name or 'The file'} is larger than {limit} MB and cannot be imported.",
    )
