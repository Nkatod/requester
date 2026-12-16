"""KeyValueTable widget (UI_SPEC 9.1): params, headers, urlencoded, form-data, variables."""

from requester.ui.widgets.kv_table.bulk import format_rows, merge_rows, parse_lines
from requester.ui.widgets.kv_table.data import (
    KvColumn,
    KvField,
    KvKind,
    KvRow,
    default_columns,
    form_data_columns,
    variable_columns,
)
from requester.ui.widgets.kv_table.widget import KeyValueTable

__all__ = [
    "KeyValueTable",
    "KvColumn",
    "KvField",
    "KvKind",
    "KvRow",
    "default_columns",
    "form_data_columns",
    "format_rows",
    "merge_rows",
    "parse_lines",
    "variable_columns",
]
