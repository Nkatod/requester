"""URL parsing, building, query/path-variable synchronisation and encoding (T-010).

All functions treat ``{{variables}}`` as opaque and never resolve them.
"""

from .encode import (
    EncodeMode,
    encode,
    encode_path_segment,
    encode_query_key,
    encode_query_value,
    encode_variants,
    ensure_scheme,
    to_ascii_host,
)
from .parts import QueryItem, UrlParts, build, build_query, parse, parse_query
from .sync import (
    apply_query_change,
    apply_raw_change,
    extract_path_variables,
    fill_path_variables,
    sync_query,
)

__all__ = [
    "EncodeMode",
    "QueryItem",
    "UrlParts",
    "apply_query_change",
    "apply_raw_change",
    "build",
    "build_query",
    "encode",
    "encode_path_segment",
    "encode_query_key",
    "encode_query_value",
    "encode_variants",
    "ensure_scheme",
    "extract_path_variables",
    "fill_path_variables",
    "parse",
    "parse_query",
    "sync_query",
    "to_ascii_host",
]
