"""SQLite-backed persistence for Ask API request records.

Stores minimal state: request_id, status, stage, trace reference JSON,
answer JSON (RuntimeResult), error JSON, and ISO 8601 timestamps.
Does NOT store Phoenix trace/span content — only the trace reference JSON.

Uses a single persistent connection so that ``:memory:`` databases survive
across method calls.  In production a file-based path should be used.
"""

from __future__ import annotations

import datetime
import sqlite3

from knowflow.ask.models import AskRequestRecord

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS ask_requests (
    request_id TEXT PRIMARY KEY,
    request_status TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'runtime_rag',
    stage TEXT,
    trace_ref_json TEXT,
    answer_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class AskRepository:
    """Persist ``AskRequestRecord`` rows in a SQLite database.

    Holds a single connection so that ``:memory:`` databases work correctly.
    The connection uses ``check_same_thread=False`` to allow access from
    async background tasks.
    """

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        self._conn: sqlite3.Connection | None = None
        self._open()

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def _open(self) -> None:
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_TABLE_SQL)
        self._conn.commit()

    def close(self) -> None:
        """Close the underlying connection (idempotent)."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def create(self, request_id: str, mode: str = "runtime_rag") -> AskRequestRecord:
        """Insert a new request record with status="running", stage="queued"."""
        now = _now_iso()
        self._conn.execute(  # type: ignore[union-attr]
            "INSERT INTO ask_requests (request_id, request_status, mode, stage, "
            "trace_ref_json, answer_json, error_json, created_at, updated_at) "
            "VALUES (?, 'running', ?, 'queued', NULL, NULL, NULL, ?, ?)",
            (request_id, mode, now, now),
        )
        self._conn.commit()  # type: ignore[union-attr]
        return self.get(request_id)  # type: ignore[return-value]

    def update_status(self, request_id: str, status: str) -> None:
        """Update only the ``request_status`` column (and ``updated_at``)."""
        now = _now_iso()
        self._conn.execute(  # type: ignore[union-attr]
            "UPDATE ask_requests SET request_status = ?, updated_at = ? "
            "WHERE request_id = ?",
            (status, now, request_id),
        )
        self._conn.commit()  # type: ignore[union-attr]

    def update_stage(self, request_id: str, stage: str) -> None:
        """Update only the ``stage`` column (and ``updated_at``)."""
        now = _now_iso()
        self._conn.execute(  # type: ignore[union-attr]
            "UPDATE ask_requests SET stage = ?, updated_at = ? "
            "WHERE request_id = ?",
            (stage, now, request_id),
        )
        self._conn.commit()  # type: ignore[union-attr]

    def complete(self, request_id: str, answer_json: str) -> None:
        """Mark the request as completed and persist the RuntimeResult JSON."""
        now = _now_iso()
        self._conn.execute(  # type: ignore[union-attr]
            "UPDATE ask_requests SET request_status = 'completed', "
            "stage = NULL, answer_json = ?, updated_at = ? "
            "WHERE request_id = ?",
            (answer_json, now, request_id),
        )
        self._conn.commit()  # type: ignore[union-attr]

    def fail(self, request_id: str, error_json: str) -> None:
        """Mark the request as failed and persist the error JSON."""
        now = _now_iso()
        self._conn.execute(  # type: ignore[union-attr]
            "UPDATE ask_requests SET request_status = 'failed', "
            "stage = NULL, error_json = ?, updated_at = ? "
            "WHERE request_id = ?",
            (error_json, now, request_id),
        )
        self._conn.commit()  # type: ignore[union-attr]

    def set_trace_ref(self, request_id: str, trace_ref_json: str) -> None:
        """Store the Phoenix trace reference JSON on the request record."""
        now = _now_iso()
        self._conn.execute(  # type: ignore[union-attr]
            "UPDATE ask_requests SET trace_ref_json = ?, updated_at = ? "
            "WHERE request_id = ?",
            (trace_ref_json, now, request_id),
        )
        self._conn.commit()  # type: ignore[union-attr]

    def get(self, request_id: str) -> AskRequestRecord | None:
        """Retrieve a single request record by ID, or None if not found."""
        row = self._conn.execute(  # type: ignore[union-attr]
            "SELECT * FROM ask_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            return None
        return AskRequestRecord(**dict(row))


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
