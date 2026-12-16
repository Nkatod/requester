"""SQLite-backed request history (docs/DATA_MODEL.md section 6).

Threading model: all methods are synchronous and blocking. The connection is opened with
``check_same_thread=False`` and every operation holds one lock, so a store may be used from any
thread (for example from different ``run_blocking`` workers), but calls are serialized and must
never be made from the UI thread. Do not share one database file between several processes'
stores for writing at the same time beyond what WAL allows.

Privacy: entries are masked (:class:`~requester.core.history.masking.Masker`) and their body is
truncated before they reach the database. Errors and logs never contain stored values.
"""

import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path
from typing import Any, Self

from pydantic import ValidationError as PydanticValidationError

from ..errors import MigrationError, StorageError
from ..models import HistorySettings, Request
from . import schema
from .entry import HistoryDayGroup, HistoryEntry, HistorySummary
from .masking import Masker

__all__ = ["RETENTION_INTERVAL", "HistoryStore"]

logger = logging.getLogger(__name__)

RETENTION_INTERVAL = 100  # run the retention policy every N inserts

_STORAGE_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"  # fixed width: string order equals time order
_SUMMARY_COLUMNS = (
    "id, created_at, method, url, status, error_kind, duration_ms, response_size, "
    "collection_id, request_id, environment_id, response_body IS NOT NULL"
)
_FULL_COLUMNS = (
    "id, created_at, method, url, url_template, status, error_kind, error_message, "
    "duration_ms, response_size, collection_id, request_id, environment_id, request_json, "
    "response_headers_json, response_body, response_body_truncated"
)


def _to_storage(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(_STORAGE_FORMAT)


def _from_storage(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _escape_like(token: str) -> str:
    return token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class HistoryStore:
    """The request history in a SQLite file (WAL mode).

    ``settings`` supplies the retention policy and body limits (``enabled`` is the caller's
    business: the store records whatever it is asked to). ``0`` for ``max_entries`` and
    ``max_age_days`` means "no limit"; ``max_body_kb = 0`` stores no bodies. ``tz`` is the time
    zone that defines "a day" for grouping and :meth:`delete_day` (default: the system zone);
    ``clock`` returns the current aware time (tests).
    """

    def __init__(
        self,
        path: Path,
        settings: HistorySettings | None = None,
        *,
        tz: tzinfo | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._path = path
        self._settings = settings.model_copy() if settings is not None else HistorySettings()
        self._tz = tz
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._inserts = 0
        self._conn: sqlite3.Connection | None = None
        self._open()
        self.apply_retention()

    # ------------------------------------------------------------------ lifecycle

    @property
    def path(self) -> Path:
        """The database file."""
        return self._path

    @property
    def settings(self) -> HistorySettings:
        """A copy of the current settings."""
        with self._lock:
            return self._settings.model_copy()

    def update_settings(self, settings: HistorySettings) -> None:
        """Apply new settings and enforce the retention policy right away."""
        with self._lock:
            self._settings = settings.model_copy()
        self.apply_retention()

    def close(self) -> None:
        """Close the database; the store cannot be used afterwards. Safe to call twice."""
        with self._lock:
            conn, self._conn = self._conn, None
            if conn is None:
                return
            try:
                conn.close()
            except sqlite3.Error as exc:
                logger.warning("closing the history database failed: %s", type(exc).__name__)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _open(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self._path, isolation_level=None, check_same_thread=False)
        except (OSError, sqlite3.Error) as exc:
            raise self._error("Could not open the history database.", exc) from None
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            version = schema.read_version(conn)
            if version > schema.latest_version():
                raise MigrationError(
                    f"history database version {version} is newer than {schema.latest_version()}",
                    path=self._path,
                    user_message="The history was written by a newer version of Requester.",
                )
            schema.migrate(conn, version)
        except MigrationError:
            conn.close()
            raise
        except sqlite3.Error as exc:
            conn.close()
            raise self._error("Could not open the history database.", exc) from None
        self._conn = conn

    def _error(self, message: str, exc: BaseException) -> StorageError:
        # Only the exception type and sqlite's own message (never row values) are reported.
        return StorageError(
            message,
            path=self._path,
            user_message="The request history could not be read or written.",
            details=f"{type(exc).__name__}: {exc}",
        )

    @contextmanager
    def _connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        """Lock the store, yield the connection (in a transaction if ``write``)."""
        with self._lock:
            conn = self._conn
            if conn is None:
                raise StorageError("history store is closed", path=self._path)
            try:
                if write:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        yield conn
                    except BaseException:
                        with suppress(sqlite3.Error):  # sqlite may have rolled back already
                            conn.execute("ROLLBACK")
                        raise
                    conn.execute("COMMIT")
                else:
                    yield conn
            except sqlite3.Error as exc:
                raise self._error("History database error.", exc) from None

    # ------------------------------------------------------------------ writing

    def add(self, entry: HistoryEntry, secrets: Iterable[str] = ()) -> HistoryEntry:
        """Store ``entry`` and return the stored (masked and truncated) copy.

        ``secrets`` lists the secret values (resolved secret variables, tokens...) to mask in
        every text of the entry in addition to the sensitive headers and parameters. The passed
        entry is not modified. A repeated ``id`` raises :class:`StorageError`.
        """
        settings = self.settings
        masker = Masker(secrets)
        request_json = masker.request_json(entry.request)
        stored = self._sanitize(entry, masker, settings).model_copy(
            update={"request": Request.model_validate_json(request_json)}
        )
        row = (
            stored.id,
            _to_storage(stored.created_at),
            stored.method,
            stored.url,
            stored.url_template,
            stored.status,
            stored.error_kind,
            stored.error_message,
            stored.duration_ms,
            stored.response_size,
            stored.collection_id,
            stored.request_id,
            stored.environment_id,
            request_json,
            None
            if stored.response_headers is None
            else json.dumps(stored.response_headers, ensure_ascii=False, separators=(",", ":")),
            stored.response_body,
            int(stored.response_body_truncated),
        )
        with self._connection(write=True) as conn:
            conn.execute(
                f"INSERT INTO history ({_FULL_COLUMNS}) VALUES ({', '.join('?' * len(row))})",
                row,
            )
            self._inserts += 1
            due = self._inserts % RETENTION_INTERVAL == 0
        if due:
            self.apply_retention()
        return stored

    @staticmethod
    def _sanitize(entry: HistoryEntry, masker: Masker, settings: HistorySettings) -> HistoryEntry:
        """Return a copy of ``entry`` with masked texts and a limited body."""
        body = entry.response_body
        truncated = entry.response_body_truncated
        if body is not None:
            if not settings.save_response_body:
                body, truncated = None, False
            else:
                body = masker.data(body)
                limit = settings.max_body_kb * 1024
                if len(body) > limit:
                    body, truncated = body[:limit], True
        # ``request`` is masked separately (it is stored as a JSON snapshot).
        return entry.model_copy(
            update={
                "url": masker.url(entry.url),
                "url_template": masker.url(entry.url_template),
                "error_message": None
                if entry.error_message is None
                else masker.error_message(entry.error_message),
                "response_headers": None
                if entry.response_headers is None
                else masker.headers(entry.response_headers),
                "response_body": body,
                "response_body_truncated": truncated,
            }
        )

    def delete(self, entry_id: str) -> bool:
        """Delete one entry; return whether it existed."""
        with self._connection(write=True) as conn:
            cursor = conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))
            return cursor.rowcount > 0

    def delete_day(self, day: date) -> int:
        """Delete all entries of a calendar day (in the store's time zone); return how many."""
        start, end = self._day_bounds(day)
        with self._connection(write=True) as conn:
            cursor = conn.execute(
                "DELETE FROM history WHERE created_at >= ? AND created_at < ?",
                (_to_storage(start), _to_storage(end)),
            )
            return cursor.rowcount

    def clear(self) -> int:
        """Delete everything; return how many entries were removed."""
        with self._connection(write=True) as conn:
            cursor = conn.execute("DELETE FROM history")
            return cursor.rowcount

    def apply_retention(self) -> int:
        """Delete entries older than ``max_age_days`` and those beyond ``max_entries``.

        Runs when the store is opened, after settings change and every
        :data:`RETENTION_INTERVAL` inserts; may be called explicitly. Returns the number of
        deleted entries.
        """
        settings = self.settings
        deleted = 0
        with self._connection(write=True) as conn:
            if settings.max_age_days > 0:
                cutoff = self._clock() - timedelta(days=settings.max_age_days)
                deleted += conn.execute(
                    "DELETE FROM history WHERE created_at < ?", (_to_storage(cutoff),)
                ).rowcount
            if settings.max_entries > 0:
                deleted += conn.execute(
                    "DELETE FROM history WHERE rowid IN ("
                    "SELECT rowid FROM history ORDER BY created_at DESC, rowid DESC "
                    "LIMIT -1 OFFSET ?)",
                    (settings.max_entries,),
                ).rowcount
        if deleted:
            logger.info("history retention removed %d entries", deleted)
        return deleted

    # ------------------------------------------------------------------ reading

    def get(self, entry_id: str) -> HistoryEntry | None:
        """Return the full entry (request snapshot, response) or ``None`` if there is none."""
        with self._connection() as conn:
            row = conn.execute(
                f"SELECT {_FULL_COLUMNS} FROM history WHERE id = ?", (entry_id,)
            ).fetchone()
        if row is None:
            return None
        return self._entry_from_row(row)

    def count(self, search: str | None = None) -> int:
        """Return the number of entries matching ``search`` (all if empty)."""
        where, params = self._search_clause(search)
        with self._connection() as conn:
            return int(conn.execute(f"SELECT COUNT(*) FROM history{where}", params).fetchone()[0])

    def list_grouped_by_day(
        self, limit: int = 100, offset: int = 0, search: str | None = None
    ) -> list[HistoryDayGroup]:
        """Return a page of entries, newest first, grouped by calendar day.

        ``limit`` and ``offset`` count entries, not groups, so a day may continue on the next
        page. ``search`` is a case-insensitive (ASCII) substring match over the method, the
        resolved URL, the URL template and the status; several words must all match.
        """
        if limit < 0 or offset < 0:
            raise ValueError("limit and offset must not be negative")
        where, params = self._search_clause(search)
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM history{where} "
                "ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        groups: list[HistoryDayGroup] = []
        current: list[HistorySummary] = []
        current_day: date | None = None
        for row in rows:
            summary = self._summary_from_row(row)
            day = summary.created_at.astimezone(self._tz).date()
            if day != current_day:
                if current_day is not None:
                    groups.append(HistoryDayGroup(current_day, tuple(current)))
                current_day, current = day, []
            current.append(summary)
        if current_day is not None:
            groups.append(HistoryDayGroup(current_day, tuple(current)))
        return groups

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _search_clause(search: str | None) -> tuple[str, tuple[str, ...]]:
        tokens = search.split() if search else []
        if not tokens:
            return "", ()
        clauses: list[str] = []
        params: list[str] = []
        for token in tokens:
            pattern = f"%{_escape_like(token)}%"
            clauses.append(
                "(url LIKE ? ESCAPE '\\' OR url_template LIKE ? ESCAPE '\\' "
                "OR method LIKE ? ESCAPE '\\' OR CAST(status AS TEXT) LIKE ? ESCAPE '\\')"
            )
            params.extend([pattern] * 4)
        return " WHERE " + " AND ".join(clauses), tuple(params)

    def _day_bounds(self, day: date) -> tuple[datetime, datetime]:
        def midnight(value: date) -> datetime:
            naive = datetime.combine(value, time.min)
            return naive.astimezone() if self._tz is None else naive.replace(tzinfo=self._tz)

        return midnight(day), midnight(day + timedelta(days=1))

    @staticmethod
    def _summary_from_row(row: tuple[Any, ...]) -> HistorySummary:
        return HistorySummary(
            id=row[0],
            created_at=_from_storage(row[1]),
            method=row[2],
            url=row[3],
            status=row[4],
            error_kind=row[5],
            duration_ms=row[6],
            response_size=row[7],
            collection_id=row[8],
            request_id=row[9],
            environment_id=row[10],
            has_response_body=bool(row[11]),
        )

    def _entry_from_row(self, row: tuple[Any, ...]) -> HistoryEntry:
        try:
            return HistoryEntry(
                id=row[0],
                created_at=_from_storage(row[1]),
                method=row[2],
                url=row[3],
                url_template=row[4],
                status=row[5],
                error_kind=row[6],
                error_message=row[7],
                duration_ms=row[8],
                response_size=row[9],
                collection_id=row[10],
                request_id=row[11],
                environment_id=row[12],
                request=Request.model_validate_json(row[13]),
                response_headers=None
                if row[14] is None
                else [tuple(p) for p in json.loads(row[14])],
                response_body=row[15],
                response_body_truncated=bool(row[16]),
            )
        except (PydanticValidationError, ValueError, TypeError) as exc:
            # No ``from exc``: pydantic errors echo input values.
            raise StorageError(
                "history entry is damaged",
                path=self._path,
                user_message="This history entry could not be read.",
                details=type(exc).__name__,
            ) from None
