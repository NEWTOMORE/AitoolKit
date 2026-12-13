"""Write-efficient SQLite conversation store with FTS5 search, edit/regenerate, export, projects & retention."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
import uuid

from storage.storage_manager import ensure_storage_layout, load_settings, open_db

VALID_ROLES = ("system", "user", "assistant", "tool", "tool_result")


def get_default_conv_db() -> str:
    return ensure_storage_layout()["conversations_db"]


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _now_dt()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def _sha1(text: str) -> str:
    return hashlib.sha1((text or "").encode("utf-8", errors="replace")).hexdigest()


def ensure_conv_schema(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            workspace_dir TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            icon TEXT NOT NULL DEFAULT '📁',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
            model_name TEXT NOT NULL DEFAULT '',
            pinned INTEGER NOT NULL DEFAULT 0,
            archived INTEGER NOT NULL DEFAULT 0,
            is_permanent INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active',
            trashed_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            last_activity_at TEXT NOT NULL,
            active_state_json TEXT NOT NULL DEFAULT '{}',
            rolling_summary TEXT NOT NULL DEFAULT '',
            summary_msg_count INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            seq INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS attachments_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            message_id INTEGER,
            file_path TEXT NOT NULL,
            file_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL DEFAULT 0,
            sha256 TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
            conversation_id UNINDEXED,
            message_id UNINDEXED,
            title,
            content,
            tokenize='unicode61'
        );

        CREATE INDEX IF NOT EXISTS idx_conv_list ON conversations(status, archived, pinned, last_activity_at DESC);
        CREATE INDEX IF NOT EXISTS idx_conv_proj ON conversations(project_id, status);
        CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, seq);
        """
    )
    conn.commit()


# --- Projects ---

def upsert_project(
    name: str,
    workspace_dir: str = "",
    description: str = "",
    icon: str = "📁",
    project_id: str = "",
    db_path: str = "",
) -> dict:
    db = db_path or get_default_conv_db()
    now = _iso()
    pid = project_id or hashlib.sha1((workspace_dir or name).lower().encode("utf-8")).hexdigest()[:12]
    clean_name = (name or os.path.basename(workspace_dir) or "Project").strip()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        if row:
            conn.execute(
                "UPDATE projects SET name=?, workspace_dir=?, description=?, icon=?, updated_at=? WHERE id=?",
                (clean_name, workspace_dir, description or row["description"], icon or row["icon"], now, pid),
            )
        else:
            conn.execute(
                "INSERT INTO projects (id, name, workspace_dir, description, icon, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pid, clean_name, workspace_dir, description, icon, now, now),
            )
        conn.commit()
        return dict(conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())


def list_projects(db_path: str = "") -> list[dict]:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()]


def rename_project(project_id: str, new_name: str, db_path: str = "") -> bool:
    db = db_path or get_default_conv_db()
    clean = (new_name or "").strip()
    if not clean:
        return False
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        cur = conn.execute("UPDATE projects SET name=?, updated_at=? WHERE id=?", (clean, _iso(), project_id))
        conn.commit()
        return cur.rowcount > 0


def delete_project(project_id: str, db_path: str = "") -> bool:
    """Delete project metadata cleanly; linked conversations remain intact with project_id=NULL."""
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute("UPDATE conversations SET project_id=NULL WHERE project_id=?", (project_id,))
        cur = conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
        conn.commit()
        return cur.rowcount > 0


# --- Conversations & Messages ---

def generate_auto_title(text: str) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    clean = re.sub(r"^\[[^\]]+\]\s*", "", clean)
    if not clean:
        return "New Chat"
    words = clean.split()
    title = " ".join(words[:7])
    if len(title) > 46:
        title = title[:43].rstrip() + "..."
    elif len(words) > 7:
        title += "..."
    return title


def create_conversation(
    title: str = "New Chat",
    project_id: str | None = None,
    model_name: str = "",
    conv_id: str = "",
    db_path: str = "",
) -> dict:
    db = db_path or get_default_conv_db()
    cid = conv_id or uuid.uuid4().hex[:16]
    now = _iso()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        existing = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        if existing:
            return dict(existing)
        conn.execute(
            """
            INSERT INTO conversations (
                id, title, project_id, model_name, pinned, archived, is_permanent,
                status, trashed_at, created_at, last_activity_at, active_state_json
            ) VALUES (?, ?, ?, ?, 0, 0, 0, 'active', '', ?, ?, '{}')
            """,
            (cid, (title or "New Chat").strip(), project_id, model_name, now, now),
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone())


def get_conversation(conv_id: str, db_path: str = "") -> dict | None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
        return dict(row) if row else None


def append_message(
    conv_id: str,
    role: str,
    content: str,
    *,
    metadata: dict | None = None,
    attachment_path: str = "",
    auto_title: bool = True,
    model_name: str = "",
    db_path: str = "",
) -> int:
    """Persist one completed message in a single transaction and index incrementally via FTS5."""
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role: {role}")
    body = (content or "").strip()
    if not body:
        raise ValueError("Empty message content")

    db = db_path or get_default_conv_db()
    now = _iso()
    h = _sha1(body)
    meta_str = json.dumps(metadata or {}, ensure_ascii=False)

    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conv = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
        if not conv:
            conn.execute(
                "INSERT INTO conversations (id, title, model_name, created_at, last_activity_at) VALUES (?, 'New Chat', ?, ?, ?)",
                (conv_id, model_name, now, now),
            )
            conv_title = "New Chat"
        else:
            conv_title = conv["title"]

        row_seq = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM messages WHERE conversation_id = ?",
            (conv_id,),
        ).fetchone()
        seq = int(row_seq["next_seq"])

        cur = conn.execute(
            """
            INSERT INTO messages (conversation_id, seq, role, content, content_hash, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (conv_id, seq, role, body, h, meta_str, now),
        )
        msg_id = int(cur.lastrowid)

        new_title = conv_title
        if auto_title and role == "user" and conv_title in ("New Chat", ""):
            new_title = generate_auto_title(body)

        if model_name:
            conn.execute(
                "UPDATE conversations SET title = ?, model_name = ?, last_activity_at = ?, status = 'active' WHERE id = ?",
                (new_title, model_name, now, conv_id),
            )
        else:
            conn.execute(
                "UPDATE conversations SET title = ?, last_activity_at = ?, status = 'active' WHERE id = ?",
                (new_title, now, conv_id),
            )

        conn.execute(
            "INSERT INTO messages_fts (conversation_id, message_id, title, content) VALUES (?, ?, ?, ?)",
            (conv_id, msg_id, new_title, body),
        )

        if attachment_path and os.path.exists(attachment_path):
            conn.execute(
                """
                INSERT INTO attachments_metadata (conversation_id, message_id, file_path, file_name, size_bytes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conv_id, msg_id, attachment_path, os.path.basename(attachment_path), os.path.getsize(attachment_path), now),
            )

        conn.commit()
        return msg_id


def get_messages(conv_id: str, limit: int = 200, db_path: str = "") -> list[dict]:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        rows = conn.execute(
            """
            SELECT * FROM (
                SELECT * FROM messages WHERE conversation_id = ? ORDER BY seq DESC LIMIT ?
            ) ORDER BY seq ASC
            """,
            (conv_id, limit),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["metadata"] = json.loads(d.get("metadata_json") or "{}")
            except Exception:
                d["metadata"] = {}
            out.append(d)
        return out


def update_message_and_truncate(conv_id: str, message_id: int, new_content: str, db_path: str = "") -> bool:
    """Edit a message and remove any subsequent messages in the conversation (for Edit & Resend)."""
    body = (new_content or "").strip()
    if not body:
        return False
    db = db_path or get_default_conv_db()
    now = _iso()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        target = conn.execute(
            "SELECT id, seq FROM messages WHERE id = ? AND conversation_id = ?",
            (message_id, conv_id),
        ).fetchone()
        if not target:
            return False
        seq = int(target["seq"])
        later = conn.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND seq > ?",
            (conv_id, seq),
        ).fetchall()
        for lr in later:
            conn.execute("DELETE FROM messages_fts WHERE message_id = ?", (lr["id"],))
            conn.execute("DELETE FROM attachments_metadata WHERE message_id = ?", (lr["id"],))
        conn.execute("DELETE FROM messages WHERE conversation_id = ? AND seq > ?", (conv_id, seq))
        conn.execute(
            "UPDATE messages SET content = ?, content_hash = ? WHERE id = ?",
            (body, _sha1(body), message_id),
        )
        conn.execute("UPDATE messages_fts SET content = ? WHERE message_id = ?", (body, message_id))
        conn.execute("UPDATE conversations SET last_activity_at = ? WHERE id = ?", (now, conv_id))
        conn.commit()
        return True


def delete_last_assistant_message(conv_id: str, db_path: str = "") -> bool:
    """Delete the latest assistant reply (if it is the last message) so Regenerate stays clean."""
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        last = conn.execute(
            "SELECT id, role FROM messages WHERE conversation_id = ? ORDER BY seq DESC LIMIT 1",
            (conv_id,),
        ).fetchone()
        if not last or last["role"] != "assistant":
            return False
        mid = int(last["id"])
        conn.execute("DELETE FROM messages_fts WHERE message_id = ?", (mid,))
        conn.execute("DELETE FROM attachments_metadata WHERE message_id = ?", (mid,))
        conn.execute("DELETE FROM messages WHERE id = ?", (mid,))
        conn.commit()
        return True


def update_active_state(conv_id: str, state: dict, rolling_summary: str | None = None, summary_msg_count: int | None = None, db_path: str = "") -> None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        state_json = json.dumps(state, ensure_ascii=False)
        if rolling_summary is not None and summary_msg_count is not None:
            conn.execute(
                "UPDATE conversations SET active_state_json=?, rolling_summary=?, summary_msg_count=? WHERE id=?",
                (state_json, rolling_summary, summary_msg_count, conv_id),
            )
        else:
            conn.execute("UPDATE conversations SET active_state_json=? WHERE id=?", (state_json, conv_id))
        conn.commit()


def get_active_state(conv_id: str, db_path: str = "") -> dict:
    row = get_conversation(conv_id, db_path=db_path)
    if not row:
        return {}
    try:
        return json.loads(row.get("active_state_json") or "{}")
    except Exception:
        return {}


# --- Export ---

def export_conversation_markdown(conv_id: str, out_path: str = "", db_path: str = "") -> str:
    conv = get_conversation(conv_id, db_path=db_path)
    if not conv:
        raise ValueError(f"Conversation '{conv_id}' not found.")
    msgs = get_messages(conv_id, limit=2000, db_path=db_path)
    lines = [
        f"# {conv.get('title', 'Conversation')}",
        "",
        f"- **ID:** `{conv['id']}`",
        f"- **Model:** {conv.get('model_name') or 'Unknown'}",
        f"- **Created:** {conv.get('created_at')}",
        f"- **Last Activity:** {conv.get('last_activity_at')}",
        "",
        "---",
        "",
    ]
    for m in msgs:
        role_lbl = "You" if m["role"] == "user" else m["role"].capitalize()
        lines.append(f"## {role_lbl} ({m.get('created_at', '')})")
        lines.append("")
        lines.append(m["content"])
        lines.append("")
    md = "\n".join(lines)
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(md)
    return md


def export_conversation_json(conv_id: str, out_path: str = "", db_path: str = "") -> dict:
    conv = get_conversation(conv_id, db_path=db_path)
    if not conv:
        raise ValueError(f"Conversation '{conv_id}' not found.")
    msgs = get_messages(conv_id, limit=2000, db_path=db_path)
    payload = {"conversation": conv, "messages": msgs, "exported_at": _iso()}
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
    return payload


# --- Sidebar Queries & Actions ---

def list_conversations(
    *,
    section: str = "all",   # 'pinned' | 'recents' | 'project' | 'archived' | 'trashed' | 'all'
    project_id: str = "",
    limit: int = 100,
    db_path: str = "",
) -> list[dict]:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        if section == "pinned":
            sql = "SELECT * FROM conversations WHERE status='active' AND archived=0 AND pinned=1 ORDER BY last_activity_at DESC LIMIT ?"
            params: tuple = (limit,)
        elif section == "recents":
            sql = "SELECT * FROM conversations WHERE status='active' AND archived=0 AND pinned=0 AND (project_id IS NULL OR project_id='') ORDER BY last_activity_at DESC LIMIT ?"
            params = (limit,)
        elif section == "project":
            sql = "SELECT * FROM conversations WHERE status='active' AND archived=0 AND project_id=? ORDER BY last_activity_at DESC LIMIT ?"
            params = (project_id, limit)
        elif section == "archived":
            sql = "SELECT * FROM conversations WHERE status='active' AND archived=1 ORDER BY last_activity_at DESC LIMIT ?"
            params = (limit,)
        elif section == "trashed":
            sql = "SELECT * FROM conversations WHERE status='trashed' ORDER BY trashed_at DESC LIMIT ?"
            params = (limit,)
        else:
            sql = "SELECT * FROM conversations WHERE status='active' ORDER BY pinned DESC, last_activity_at DESC LIMIT ?"
            params = (limit,)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def search_conversations(query: str, limit: int = 40, db_path: str = "") -> list[dict]:
    """Full-text FTS5 search across conversation titles and message contents."""
    db = db_path or get_default_conv_db()
    q = (query or "").strip()
    if not q:
        return list_conversations(section="all", limit=limit, db_path=db)

    tokens = [re.sub(r"[^a-zA-Z0-9_\u0980-\u09FF\u0900-\u097F\u0600-\u06FF]", "", w) for w in q.split()]
    fts_terms = [f"{t}*" for t in tokens if t]

    with open_db(db) as conn:
        ensure_conv_schema(conn)
        results: dict[str, dict] = {}
        if fts_terms:
            fts_q = " AND ".join(fts_terms)
            try:
                rows = conn.execute(
                    """
                    SELECT DISTINCT c.*
                    FROM messages_fts f
                    JOIN conversations c ON c.id = f.conversation_id
                    WHERE messages_fts MATCH ? AND c.status != 'trashed'
                    ORDER BY c.last_activity_at DESC LIMIT ?
                    """,
                    (fts_q, limit),
                ).fetchall()
                for r in rows:
                    results[r["id"]] = dict(r)
            except Exception:
                pass
        like = f"%{q}%"
        rows2 = conn.execute(
            "SELECT * FROM conversations WHERE title LIKE ? AND status != 'trashed' ORDER BY last_activity_at DESC LIMIT ?",
            (like, limit),
        ).fetchall()
        for r in rows2:
            results.setdefault(r["id"], dict(r))
        return sorted(results.values(), key=lambda x: x["last_activity_at"], reverse=True)[:limit]


def rename_conversation(conv_id: str, new_title: str, db_path: str = "") -> bool:
    clean = (new_title or "").strip()
    if not clean:
        return False
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        cur = conn.execute("UPDATE conversations SET title=? WHERE id=?", (clean, conv_id))
        conn.execute("UPDATE messages_fts SET title=? WHERE conversation_id=?", (clean, conv_id))
        conn.commit()
        return cur.rowcount > 0


def set_pinned(conv_id: str, pinned: bool, db_path: str = "") -> None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute("UPDATE conversations SET pinned=? WHERE id=?", (1 if pinned else 0, conv_id))
        conn.commit()


def set_archived(conv_id: str, archived: bool, db_path: str = "") -> None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute("UPDATE conversations SET archived=? WHERE id=?", (1 if archived else 0, conv_id))
        conn.commit()


def set_permanent(conv_id: str, permanent: bool, db_path: str = "") -> None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute("UPDATE conversations SET is_permanent=? WHERE id=?", (1 if permanent else 0, conv_id))
        conn.commit()


def move_to_project(conv_id: str, project_id: str | None, db_path: str = "") -> None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute("UPDATE conversations SET project_id=? WHERE id=?", (project_id, conv_id))
        conn.commit()


def move_to_trash(conv_id: str, db_path: str = "") -> None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute(
            "UPDATE conversations SET status='trashed', pinned=0, trashed_at=? WHERE id=?",
            (_iso(), conv_id),
        )
        conn.commit()


def restore_from_trash(conv_id: str, db_path: str = "") -> None:
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute(
            "UPDATE conversations SET status='active', trashed_at='', last_activity_at=? WHERE id=?",
            (_iso(), conv_id),
        )
        conn.commit()


def permanently_delete_conversation(conv_id: str, db_path: str = "") -> bool:
    """Purge conversation, messages, FTS5 index rows, summaries, state & attachment metadata."""
    db = db_path or get_default_conv_db()
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        conn.execute("DELETE FROM messages_fts WHERE conversation_id=?", (conv_id,))
        conn.execute("DELETE FROM attachments_metadata WHERE conversation_id=?", (conv_id,))
        conn.execute("DELETE FROM messages WHERE conversation_id=?", (conv_id,))
        cur = conn.execute("DELETE FROM conversations WHERE id=?", (conv_id,))
        conn.commit()
        return cur.rowcount > 0


# --- Retention & Expiration Engine (30-day inactivity default + 7-day trash grace) ---

def run_retention_sweep(settings: dict | None = None, now: datetime | None = None, db_path: str = "") -> dict:
    """Move expired inactive chats to Trash and permanently purge past-grace Trash items."""
    cfg = settings or load_settings()
    retention_days = int(cfg.get("retention_days") if cfg.get("retention_days") is not None else 30)
    grace_days = int(cfg.get("trash_grace_days") if cfg.get("trash_grace_days") is not None else 7)
    excl_pinned = bool(cfg.get("exclude_pinned", True))
    excl_projects = bool(cfg.get("exclude_projects", True))

    ref_now = now or _now_dt()
    db = db_path or get_default_conv_db()
    trashed_ids: list[str] = []
    purged_ids: list[str] = []

    with open_db(db) as conn:
        ensure_conv_schema(conn)

        if retention_days > 0:
            cutoff_iso = _iso(ref_now - timedelta(days=retention_days))
            sql = "SELECT id FROM conversations WHERE status='active' AND is_permanent=0 AND last_activity_at < ?"
            if excl_pinned:
                sql += " AND pinned=0"
            if excl_projects:
                sql += " AND (project_id IS NULL OR project_id='')"
            rows = conn.execute(sql, (cutoff_iso,)).fetchall()
            trashed_ids = [r["id"] for r in rows]
            if trashed_ids:
                now_iso = _iso(ref_now)
                conn.executemany(
                    "UPDATE conversations SET status='trashed', trashed_at=? WHERE id=?",
                    [(now_iso, cid) for cid in trashed_ids],
                )

        if grace_days >= 0:
            grace_cutoff = _iso(ref_now - timedelta(days=grace_days))
            rows_t = conn.execute(
                "SELECT id FROM conversations WHERE status='trashed' AND trashed_at != '' AND trashed_at <= ?",
                (grace_cutoff,),
            ).fetchall()
            purged_ids = [r["id"] for r in rows_t]
            for cid in purged_ids:
                conn.execute("DELETE FROM messages_fts WHERE conversation_id=?", (cid,))
                conn.execute("DELETE FROM attachments_metadata WHERE conversation_id=?", (cid,))
                conn.execute("DELETE FROM messages WHERE conversation_id=?", (cid,))
                conn.execute("DELETE FROM conversations WHERE id=?", (cid,))

        conn.commit()
    return {"trashed": trashed_ids, "purged": purged_ids}


def get_expiring_soon(warn_days: int = 5, settings: dict | None = None, now: datetime | None = None, db_path: str = "") -> list[dict]:
    """Return active conversations expiring within warn_days with exact days_left."""
    cfg = settings or load_settings()
    retention_days = int(cfg.get("retention_days") if cfg.get("retention_days") is not None else 30)
    if retention_days <= 0:
        return []
    excl_pinned = bool(cfg.get("exclude_pinned", True))
    excl_projects = bool(cfg.get("exclude_projects", True))
    ref_now = now or _now_dt()
    db = db_path or get_default_conv_db()

    expiring: list[dict] = []
    with open_db(db) as conn:
        ensure_conv_schema(conn)
        sql = "SELECT * FROM conversations WHERE status='active' AND is_permanent=0"
        if excl_pinned:
            sql += " AND pinned=0"
        if excl_projects:
            sql += " AND (project_id IS NULL OR project_id='')"
        for r in conn.execute(sql).fetchall():
            last_dt = _parse_iso(r["last_activity_at"])
            if not last_dt:
                continue
            exp_dt = last_dt + timedelta(days=retention_days)
            days_left = (exp_dt - ref_now).total_seconds() / 86400.0
            if 0 <= days_left <= warn_days:
                d = dict(r)
                d["expires_at"] = _iso(exp_dt)
                d["days_left"] = round(days_left, 1)
                expiring.append(d)
    return expiring
