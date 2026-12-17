"""Plain data of the key-value table: rows and column specs (no Qt)."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

type KvKind = Literal["text", "file"]


class KvField(StrEnum):
    """What a column shows. ``CHECK`` and ``ACTIONS`` are added by the table itself."""

    CHECK = "check"
    KEY = "key"
    VALUE = "value"
    DESCRIPTION = "description"
    CONTENT_TYPE = "content_type"
    CURRENT_VALUE = "current_value"
    ACTIONS = "actions"


# Fields that map to a text attribute of ``KvRow``.
TEXT_FIELDS: tuple[KvField, ...] = (
    KvField.KEY,
    KvField.VALUE,
    KvField.DESCRIPTION,
    KvField.CONTENT_TYPE,
    KvField.CURRENT_VALUE,
)


@dataclass(slots=True, frozen=True)
class KvRow:
    """One row of the table.

    ``value`` is the (initial) value; ``current_value`` is used by variable tables.
    ``kind == "file"`` (form-data) rows show ``files`` instead of ``value``.
    ``hint`` is a tooltip for the row (e.g. "This header was automatically added").
    """

    key: str = ""
    value: str = ""
    description: str = ""
    enabled: bool = True
    kind: KvKind = "text"
    files: tuple[str, ...] = ()
    content_type: str = ""
    current_value: str = ""
    hint: str = ""


@dataclass(slots=True, frozen=True)
class KvColumn:
    """Specification of a data column.

    ``editable`` - cells can be edited; ``hideable`` - can be hidden from the header menu;
    ``visible`` - initial visibility; ``typed`` (KEY only) - the cell has a Text/File selector.
    """

    field: KvField
    title: str
    placeholder: str = ""
    editable: bool = True
    hideable: bool = False
    visible: bool = True
    typed: bool = False


def default_columns() -> list[KvColumn]:
    """Key / Value / Description (params, headers, urlencoded)."""
    from PySide6.QtCore import QCoreApplication

    def tr(text: str) -> str:
        return QCoreApplication.translate("KeyValueTable", text)

    return [
        KvColumn(KvField.KEY, tr("Key"), tr("Key")),
        KvColumn(KvField.VALUE, tr("Value"), tr("Value")),
        KvColumn(KvField.DESCRIPTION, tr("Description"), tr("Description"), hideable=True),
    ]


def form_data_columns() -> list[KvColumn]:
    """Key (with Text/File selector) / Value / Content-Type (hidden) / Description."""
    from PySide6.QtCore import QCoreApplication

    def tr(text: str) -> str:
        return QCoreApplication.translate("KeyValueTable", text)

    return [
        KvColumn(KvField.KEY, tr("Key"), tr("Key"), typed=True),
        KvColumn(KvField.VALUE, tr("Value"), tr("Value")),
        KvColumn(
            KvField.CONTENT_TYPE,
            tr("Content-Type"),
            tr("Auto"),
            hideable=True,
            visible=False,
        ),
        KvColumn(KvField.DESCRIPTION, tr("Description"), tr("Description"), hideable=True),
    ]


def variable_columns() -> list[KvColumn]:
    """Variable / Initial value / Current value (environments, globals)."""
    from PySide6.QtCore import QCoreApplication

    def tr(text: str) -> str:
        return QCoreApplication.translate("KeyValueTable", text)

    return [
        KvColumn(KvField.KEY, tr("Variable"), tr("Variable")),
        KvColumn(KvField.VALUE, tr("Initial value"), tr("Initial value")),
        KvColumn(KvField.CURRENT_VALUE, tr("Current value"), tr("Current value")),
    ]
