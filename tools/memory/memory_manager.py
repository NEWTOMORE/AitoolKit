"""High-level memory extraction, adaptive learning, and relevance retrieval."""

from __future__ import annotations

import re

from .memory_storage import add_or_update_memory, list_memories

_PREF_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:i\s+prefer|always\s+use|please\s+always|keep\s+(?:answers|explanations|replies)\s+)(.{4,160})", re.I), "style_pref"),
    (re.compile(r"\b(?:explain|answer|reply|teach|write|keep\s+it)\s+(?:in\s+)?(?:a\s+)?(?:simple|simpler|plain\s+english|beginner[\s-]friendly|step[\s-]by[\s-]step)(?:\s+way|\s+terms|\s+manner)?\b.{0,100}", re.I), "explanation_depth"),
    (re.compile(r"\b(?:i\s+prefer|give\s+me|keep\s+(?:it|answers?|responses?)|be)\s+(?:concise|short\s+answers?|brief|no\s+fluff)\b.{0,80}", re.I), "verbosity"),
    (re.compile(r"\b(?:i\s+prefer|give\s+me|keep\s+(?:it|answers?|responses?)|be)\s+(?:detailed|in[\s-]depth|thorough\s+explanations?)\b.{0,80}", re.I), "verbosity"),
]

_USER_INFO_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bmy\s+name\s+is\s+([A-Za-z][A-Za-z0-9 _-]{1,40})", re.I), "user_name"),
    (re.compile(r"\b(?:i\s+am\s+using|my\s+(?:gpu|pc|hardware|os)\s+is)\s+(.{3,100})", re.I), "hardware_env"),
    (re.compile(r"\bremember\s+(?:that\s+)?(.{5,180})", re.I), ""),
]

_CORRECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:no,?\s+that'?s\s+wrong|you\s+(?:are|were)\s+wrong|incorrect|actually,?\s+it\s+is)\b(.{0,180})", re.I),
    re.compile(r"\b(?:too\s+complicated|overcomplicated|confusing|don'?t\s+do\s+that|stop\s+doing)\b(.{0,160})", re.I),
    re.compile(r"\buse\s+(.{2,60})\s+instead\s+of\s+(.{2,60})", re.I),
]

_PROJECT_DECISION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:let'?s\s+use|we\s+decided\s+to|decision:|architecture:)\s+(.{5,180})", re.I),
    re.compile(r"\b(?:todo|next\s+step|unfinished|still\s+need\s+to|later\s+we\s+will)[:\s]+(.{5,180})", re.I),
]

_LOW_VALUE_REPLY_RE = re.compile(
    r"^(?:i\s+don'?t\s+(?:immediately\s+)?recognize|i\s+cannot|i\s+can'?t|sorry|\[error|error:|unable\s+to)",
    re.I,
)


def _keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]{3,}|[\u0980-\u09FF\u0900-\u097F\u0600-\u06FF]{2,}", (text or "").lower())}


def extract_and_store(
    user_msg: str,
    assistant_msg: str = "",
    project_dir: str = "",
    db_path: str = "",
    model_name: str = "",
    temporary: bool = False,
) -> list[dict]:
    """Extract preferences, user facts, corrections/lessons, and project state from a turn."""
    if temporary:
        return []
    saved: list[dict] = []
    msg = (user_msg or "").strip()
    if not msg:
        return saved

    # 1. Explicit preferences (with contradiction replacement via topic_key)
    for pat, tkey in _PREF_PATTERNS:
        m = pat.search(msg)
        if m:
            snippet = m.group(0).strip().rstrip(".")
            mid, act = add_or_update_memory(
                "preference", snippet, topic_key=tkey, source_type="preference",
                project_dir="", importance=8, confidence=0.90, model_name=model_name, db_path=db_path,
            )
            saved.append({"id": mid, "category": "preference", "action": act, "content": snippet})

    # 2. User info / explicit "remember that..."
    for pat, tkey in _USER_INFO_PATTERNS:
        m = pat.search(msg)
        if m:
            val = m.group(1).strip().rstrip(".")
            content = f"User's name is {val}." if tkey == "user_name" else val
            mid, act = add_or_update_memory(
                "user_info", content, topic_key=tkey, source_type="user_provided",
                project_dir="", importance=8, confidence=0.95, model_name=model_name, db_path=db_path,
            )
            saved.append({"id": mid, "category": "user_info", "action": act, "content": content})

    # 3. Corrections & adaptive lessons
    for pat in _CORRECTION_PATTERNS:
        m = pat.search(msg)
        if m:
            lesson_text = f"User feedback/correction: {msg[:220]}"
            mid, act = add_or_update_memory(
                "lesson", lesson_text, topic_key="", source_type="lesson",
                project_dir=project_dir, importance=9, confidence=0.92, model_name=model_name, db_path=db_path,
            )
            saved.append({"id": mid, "category": "lesson", "action": act, "content": lesson_text})
            break

    # 4. Project decisions & unfinished tasks
    if project_dir:
        for pat in _PROJECT_DECISION_PATTERNS:
            m = pat.search(msg)
            if m:
                is_todo = bool(re.search(r"\b(todo|next\s+step|unfinished|still\s+need|later)\b", m.group(0), re.I))
                cat = "unfinished" if is_todo else "decision"
                mid, act = add_or_update_memory(
                    cat, m.group(0).strip(), source_type="project",
                    project_dir=project_dir, importance=7, confidence=0.85, model_name=model_name, db_path=db_path,
                )
                saved.append({"id": mid, "category": cat, "action": act, "content": m.group(0).strip()})

        # Compact conversation/project summary only for substantive, non-error turns
        clean_asst = (assistant_msg or "").strip()
        if len(msg) >= 24 and len(clean_asst) >= 40 and not _LOW_VALUE_REPLY_RE.match(clean_asst):
            first_line = clean_asst.splitlines()[0][:140]
            summary = f"Topic: {msg[:100]} -> {first_line}"
            mid, act = add_or_update_memory(
                "summary", summary, topic_key="latest_project_summary",
                source_type="project", project_dir=project_dir, importance=6,
                confidence=0.75, model_name=model_name, db_path=db_path,
            )
            saved.append({"id": mid, "category": "summary", "action": act, "content": summary})

    return saved


def retrieve_relevant(
    query: str,
    project_dir: str = "",
    limit: int = 6,
    db_path: str = "",
) -> list[dict]:
    """Retrieve the most relevant persistent memories without overloading small-model context."""
    all_rows = list_memories(project_dir=project_dir, limit=120, db_path=db_path)
    if not all_rows:
        return []

    q_words = _keywords(query)
    scored: list[tuple[float, dict]] = []
    for r in all_rows:
        m_words = _keywords(r["content"])
        overlap = len(q_words & m_words)
        score = float(r["importance"]) + float(r.get("confidence", 0.85))
        if r["category"] in ("preference", "lesson", "user_info", "model_pref"):
            score += 4.0
        if project_dir and r["project_dir"] == project_dir:
            score += 3.5
        score += overlap * 2.5
        if overlap > 0 or r["category"] in ("preference", "lesson", "user_info") or (
            project_dir and r["project_dir"] == project_dir and r["category"] in ("decision", "unfinished", "workspace")
        ):
            scored.append((score, r))

    scored.sort(key=lambda item: (item[0], item[1]["updated_at"]), reverse=True)
    return [item[1] for item in scored[:limit]]


def get_project_continuity(project_dir: str, db_path: str = "") -> str:
    """Build a concise project-continuity note for the active workspace folder."""
    if not project_dir:
        return ""
    rows = [
        r for r in list_memories(project_dir=project_dir, limit=25, db_path=db_path)
        if r["project_dir"] == project_dir and r["category"] in ("project", "decision", "unfinished", "workspace", "summary")
    ]
    if not rows:
        return ""
    lines = [f"- [{r['category']}] {r['content']}" for r in rows[:5]]
    return "\n".join(lines)
