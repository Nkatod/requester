"""SQLite schema and migrations of the history database (docs/DATA_MODEL.md section 6).

``meta.schema_version`` holds the version of the schema. ``_MIGRATIONS[n - 1]`` upgrades a database
from version ``n - 1`` to ``n`` (version 0 is an empty file), so the latest version is
``len(_MIGRATIONS)``. A migration must not commit: the caller runs each in its own transaction and
bumps the version together with it.
"""

import sqlite3
from collections.abc import Callable, Sequence

__all__ = ["SCHEMA_VERSION_KEY", "latest_version", "migrate", "read_version"]

SCHEMA_VERSION_KEY = "schema_version"

type Migration = Callable[[sqlite3.Connection], None]


def _v1(conn: sqlite3.Connection) -> None:
    """Initial schema."""
    conn.execute(
        """
        CREATE TABLE history (
          id                      TEXT PRIMARY KEY,
          created_at              TEXT NOT NULL,
          method                  TEXT NOT NULL,
          url                     TEXT NOT NULL,
          url_template            TEXT NOT NULL,
          status                  INTEGER,
          error_kind              TEXT,
          error_message           TEXT,
          duration_ms             REAL,
          response_size           INTEGER,
          collection_id           TEXT,
          request_id              TEXT,
          environment_id          TEXT,
          request_json            TEXT NOT NULL,
          response_headers_json   TEXT,
          response_body           BLOB,
          response_body_truncated INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute("CREATE INDEX ix_history_created ON history(created_at DESC)")
    conn.execute("CREATE INDEX ix_history_url ON history(url)")


_MIGRATIONS: Sequence[Migration] = (_v1,)


def latest_version() -> int:
    """Return the schema version this code creates and understands."""
    return len(_MIGRATIONS)


def read_version(conn: sqlite3.Connection) -> int:
    """Return the schema version of the database (0 for a new, empty file)."""
    has_meta = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
    ).fetchone()
    if has_meta is None:
        return 0
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (SCHEMA_VERSION_KEY,)).fetchone()
    return int(row[0]) if row is not None else 0


def migrate(conn: sqlite3.Connection, current: int) -> None:
    """Upgrade the database from ``current`` to the latest version, one transaction per step.

    The connection must be in autocommit mode (``isolation_level=None``).
    """
    for target in range(current + 1, latest_version() + 1):
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            _MIGRATIONS[target - 1](conn)
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (SCHEMA_VERSION_KEY, str(target)),
            )
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
