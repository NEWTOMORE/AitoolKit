"""SQLite storage backend for persistent harness memory with schema migration & JSON export/import."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re

from storage.storage_manager import ensure_storage_layout, open_db


def get_default_memory_db() -> str:
    return ensure_storage_layout()["memory_db"]


DB_PATH = get_default_memory_db()

CATEGORIES = (
    "preference",
    "user_info",
    "project",
    "decision",
    "technical",
    "summary",
    "unfinished",
    "lesson",
    "workspace",
    "model_pref",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_]{2,}|[\u0980-\u09FF\u0900-\u097F\u0600-\u06FF]{2,}", _norm(text)))


def _jaccard(a: str, b: str) -> float:
    sa, sb = _token_set(a), _token_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def _ensure_schema(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            topic_key TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'user_provided',
            project_dir TEXT NOT NULL DEFAULT '',
            importance INTEGER NOT NULL DEFAULT 5,
            confidence REAL NOT NULL DEFAULT 0.85,
            model_name TEXT NOT NULL DEFAULT '',
            expires_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(memories)").fetchall()}
    if "expires_at" not in cols:
        conn.execute("ALTER TABLE memories ADD COLUMN expires_at TEXT NOT NULL DEFAULT ''")
    if "confidence" not in cols:
        conn.execute("ALTER TABLE memories ADD COLUMN confidence REAL NOT NULL DEFAULT 0.85")
    if "model_name" not in cols:
        conn.execute("ALTER TABLE memories ADD COLUMN model_name TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mem_cat ON memories(category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mem_proj ON memories(project_dir)")
    conn.commit()


def add_or_update_memory(
    category: str,
    content: str,
    *,
    topic_key: str = "",
    source_type: str = "user_provided",
    project_dir: str = "",
    importance: int = 5,
    confidence: float = 0.85,
    model_name: str = "",
    expires_at: str = "",
    db_path: str = "",
) -> tuple[int, str]:
    """Insert memory, avoiding exact/near duplicates and updating contradictory topic_key entries.

    Returns (memory_id, action) where action is 'inserted', 'updated', or 'duplicate'.
    """
    if category not in CATEGORIES:
        raise ValueError(f"Invalid memory category: {category}")
    clean = re.sub(r"\s+", " ", (content or "").strip())
    if not clean:
        raise ValueError("Memory content cannot be empty.")

    target_db = db_path or get_default_memory_db()
    now = _now_iso()
    norm_new = _norm(clean)
    tkey = _norm(topic_key)
    conf = max(0.0, min(1.0, float(confidence)))

    with open_db(target_db) as conn:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT id, content, topic_key FROM memories WHERE category = ? AND project_dir = ?",
            (category, project_dir),
        ).fetchall()
        for r in rows:
            if _norm(r["content"]) == norm_new or (not tkey and _jaccard(r["content"], clean) >= 0.88):
                conn.execute(
                    "UPDATE memories SET updated_at = ?, confidence = MAX(confidence, ?) WHERE id = ?",
                    (now, conf, r["id"]),
                )
                conn.commit()
                return int(r["id"]), "duplicate"

        if tkey:
            existing = conn.execute(
                "SELECT id FROM memories WHERE category = ? AND topic_key = ? AND project_dir = ?",
                (category, tkey, project_dir),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE memories SET content = ?, source_type = ?, importance = ?, confidence = ?, "
                    "model_name = ?, expires_at = ?, updated_at = ? WHERE id = ?",
                    (clean, source_type, importance, conf, model_name, expires_at, now, existing["id"]),
                )
                conn.commit()
                return int(existing["id"]), "updated"

        cur = conn.execute(
            """
            INSERT INTO memories (
                category, topic_key, content, source_type, project_dir,
                importance, confidence, model_name, expires_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (category, tkey, clean, source_type, project_dir, importance, conf, model_name, expires_at, now, now),
        )
        conn.commit()
        return int(cur.lastrowid), "inserted"


def list_memories(
    category: str = "",
    project_dir: str | None = None,
    limit: int = 100,
    db_path: str = "",
) -> list[dict]:
    target_db = db_path or get_default_memory_db()
    now = _now_iso()
    with open_db(target_db) as conn:
        _ensure_schema(conn)
        sql = "SELECT * FROM memories WHERE (expires_at = '' OR expires_at > ?)"
        params: list[object] = [now]
        if category:
            sql += " AND category = ?"
            params.append(category)
        if project_dir is not None:
            sql += " AND (project_dir = ? OR project_dir = '')"
            params.append(project_dir)
        sql += " ORDER BY importance DESC, updated_at DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def update_memory_by_id(mem_id: int, content: str, category: str | None = None, db_path: str = "") -> bool:
    clean = re.sub(r"\s+", " ", (content or "").strip())
    if not clean:
        return False
    target_db = db_path or get_default_memory_db()
    now = _now_iso()
    with open_db(target_db) as conn:
        _ensure_schema(conn)
        if category and category in CATEGORIES:
            cur = conn.execute(
                "UPDATE memories SET content = ?, category = ?, updated_at = ? WHERE id = ?",
                (clean, category, now, mem_id),
            )
        else:
            cur = conn.execute(
                "UPDATE memories SET content = ?, updated_at = ? WHERE id = ?",
                (clean, now, mem_id),
            )
        conn.commit()
        return cur.rowcount > 0


def delete_memory(mem_id: int, db_path: str = "") -> bool:
    target_db = db_path or get_default_memory_db()
    with open_db(target_db) as conn:
        _ensure_schema(conn)
        cur = conn.execute("DELETE FROM memories WHERE id = ?", (mem_id,))
        conn.commit()
        return cur.rowcount > 0


def export_memories_json(out_path: str, db_path: str = "") -> int:
    """Export all non-expired memories to a portable JSON file; returns exported count."""
    rows = list_memories(category="", project_dir=None, limit=5000, db_path=db_path)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    payload = {"exported_at": _now_iso(), "count": len(rows), "memories": rows}
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    os.replace(tmp, out_path)
    return len(rows)


def import_memories_json(in_path: str, db_path: str = "") -> dict[str, int]:
    """Import memories from JSON with deduplication; returns counts of inserted/updated/duplicate."""
    with open(in_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("memories") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("Invalid memory JSON format.")
    stats = {"inserted": 0, "updated": 0, "duplicate": 0, "skipped": 0}
    for item in items:
        if not isinstance(item, dict):
            stats["skipped"] += 1
            continue
        cat = str(item.get("category") or "user_info")
        if cat not in CATEGORIES:
            cat = "user_info"
        content = str(item.get("content") or "").strip()
        if not content:
            stats["skipped"] += 1
            continue
        _mid, act = add_or_update_memory(
            cat,
            content,
            topic_key=str(item.get("topic_key") or ""),
            source_type=str(item.get("source_type") or "imported"),
            project_dir=str(item.get("project_dir") or ""),
            importance=int(item.get("importance") or 5),
            confidence=float(item.get("confidence") or 0.8),
            model_name=str(item.get("model_name") or ""),
            expires_at=str(item.get("expires_at") or ""),
            db_path=db_path,
        )
        stats[act] = stats.get(act, 0) + 1
    return stats
