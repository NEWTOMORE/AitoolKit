"""Persistent SQLite audit trail for Windows computer operations."""

from __future__ import annotations

from datetime import datetime, timezone
import re
import uuid

from storage.storage_manager import ensure_storage_layout, open_db


def get_audit_db() -> str:
    paths = ensure_storage_layout()
    return paths["database"] + "\\audit.db"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _redact(text: str) -> str:
    t = text or ""
    t = re.sub(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*\S+", r"\1=***", t)
    return t[:1500]


def ensure_audit_schema(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            op_id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            conversation_id TEXT NOT NULL DEFAULT '',
            task TEXT NOT NULL,
            command TEXT NOT NULL,
            target TEXT NOT NULL DEFAULT '',
            risk TEXT NOT NULL,
            mode TEXT NOT NULL,
            scope TEXT NOT NULL,
            approval_status TEXT NOT NULL,
            execution_status TEXT NOT NULL,
            result_summary TEXT NOT NULL DEFAULT '',
            error_msg TEXT NOT NULL DEFAULT '',
            reversible INTEGER NOT NULL DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(timestamp DESC);
        """
    )
    conn.commit()


def new_op_id() -> str:
    return "op_" + uuid.uuid4().hex[:10]


def log_operation(
    *,
    op_id: str,
    task: str,
    command: str,
    target: str = "",
    risk: str,
    mode: str,
    scope: str,
    approval_status: str,
    execution_status: str,
    result_summary: str = "",
    error_msg: str = "",
    reversible: bool = True,
    conversation_id: str = "",
    db_path: str = "",
) -> None:
    db = db_path or get_audit_db()
    with open_db(db) as conn:
        ensure_audit_schema(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO audit_log (
                op_id, timestamp, conversation_id, task, command, target, risk,
                mode, scope, approval_status, execution_status, result_summary, error_msg, reversible
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                op_id,
                _now_iso(),
                conversation_id,
                _redact(task),
                _redact(command),
                target[:300],
                risk,
                mode,
                scope,
                approval_status,
                execution_status,
                _redact(result_summary),
                _redact(error_msg),
                1 if reversible else 0,
            ),
        )
        conn.commit()


def list_audit_logs(limit: int = 100, db_path: str = "") -> list[dict]:
    db = db_path or get_audit_db()
    with open_db(db) as conn:
        ensure_audit_schema(conn)
        rows = conn.execute("SELECT * FROM audit_log ORDER BY timestamp DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
