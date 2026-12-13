"""Structured conversation context, follow-up resolution, and topic-state tracking."""

from __future__ import annotations

import re

_META_RESEARCH_PATTERNS = re.compile(
    r"^(?:please\s+|plz\s+|can\s+u\s+|can\s+you\s+|could\s+you\s+)?"
    r"(?:searce|serch|search|look\s*(?:it\s*)?up|google|check|verify|find\s+sources?|research)"
    r"(?:\s+(?:the\s+)?(?:web|internet|online|sources?|it|that|for\s+it|for\s+that|this))?[.?!\s]*$",
    re.I,
)

_ORDINAL_MAP = {
    "first": 0, "1st": 0,
    "second": 1, "2nd": 1,
    "third": 2, "3rd": 2,
    "fourth": 3, "4th": 3,
    "last": -1,
    "1": 0, "2": 1, "3": 2, "4": 3,
}

_ORDINAL_PATTERN = re.compile(
    r"\b(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|last|[1-4])"
    r"(?:\s+one|\s+option|\s+model|\s+item)?\b|\bno\s*([1-4])\b",
    re.I,
)

_FOLLOWUP_PATTERNS = re.compile(
    r"\b(it|its|they|them|their|that|those|this one|the first one|the second one|the third one|"
    r"the last one|the size|file size|the price|the cost|the weight|the specs|the release|"
    r"what about|how about|i mean|specifically|for ps5|for xbox|for pc|"
    r"is it|does it|can it|will it|would it|compare it|same for|and its|what happened next|"
    r"can you improve it|improve it|make it better|explain it|more details|elaborate)\b",
    re.I,
)

_TOPIC_RESET_PATTERNS = re.compile(
    r"\b(new topic|unrelated question|by the way|switch topic|forget that|instead,?\s*tell me|changing topic)\b",
    re.I,
)

_ENTITY_IGNORE = {
    "I", "The", "A", "An", "This", "That", "What", "When", "Where", "Who", "Why", "How",
    "Do", "Does", "Did", "Can", "Could", "Would", "Should", "Will", "May", "Might", "Must",
    "Tell", "Explain", "Please", "Latest", "Previous", "You", "Assistant", "User", "Yes", "No",
    "OK", "Ok", "And", "But", "Or", "If", "In", "On", "At", "By", "For", "To", "Of", "With",
    "From", "Based", "It", "Its", "Here", "Welcome", "Guess", "Number", "Actually", "However",
    "Generally", "Once", "Since", "Also", "Because", "First", "Second", "Third", "Fourth",
    "Knowing", "Sorry", "Thanks", "Thank", "Sure", "Note", "Example", "Step", "Below", "Above",
    "Usually", "Maybe", "Probably", "Let", "Lets", "Make", "Write", "Create", "Show", "Give",
    "Search", "Check", "Find", "Using", "While", "There", "Their", "These", "Those", "Some",
    "Many", "Most", "Much", "More", "Very", "Just", "Only", "Still", "Even", "Every", "Each",
    "Both", "Either", "Neither", "Other", "Another", "Such", "Next", "Last", "New", "Old",
    "Good", "Better", "Best", "Simple", "Compare", "Summary", "Answer", "Question", "Result",
    "Output", "Input", "Error", "Warning", "Notice", "Option", "Options", "Topic", "Mode",
    "Assistant:", "User:", "System", "General", "Overall", "Instead", "Although", "Though",
    "Before", "After", "During", "Until", "Without", "Within", "Between", "Among", "Under",
}

_LOWERCASE_TECH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(qwen\s*[\d.]+[a-z0-9\-]*(?:[\s\-]+(?:coder|instruct|vl|heretic|abliterated|uncensored|omni|thinking|\d+[bm]|[a-z0-9\-]+)){0,3})\b", re.I),
    re.compile(r"\b(qween\s*[\d.]+[a-z0-9\-]*(?:[\s\-]+[a-z0-9\-]+){0,3})\b", re.I),
    re.compile(r"\b(gemma\s*[\d.]+[a-z0-9\-]*(?:[\s\-]+(?:e?\d+b|it|heretic|abliterated|uncensored)){0,4})\b", re.I),
    re.compile(r"\b(llama\s*[\d.]+[a-z0-9\-]*(?:[\s\-]+(?:instruct|vision|coder|heretic|abliterated|\d+b)){0,3})\b", re.I),
    re.compile(r"\b(deepseek[\s\-]+(?:r1|v\d+|coder)(?:[\s\-]+distill)?(?:[\s\-]+qwen)?(?:[\s\-]+\d+b)?)\b", re.I),
    re.compile(r"\b(gta\s*(?:vi|iv|v|\d+))\b", re.I),
    re.compile(r"\b(rtx\s*\d{3,4}(?:\s*(?:ti|super))?)\b", re.I),
    re.compile(r"\b((?:intel\s+)?arc\s*[ab]\d{3})\b", re.I),
    re.compile(r"\b(ryzen\s*\d\s*\d{4}[a-z]*)\b", re.I),
    re.compile(r"\b(blender\s*\d+(?:\.\d+)?)\b", re.I),
    re.compile(r"\b(ps[345]|xbox\s*(?:series\s*[xs]|one)|switch\s*2?)\b", re.I),
    re.compile(r"\b(hydraulic\s+(?:pump|motor|cylinder)|gear\s+pump|vane\s+pump|piston\s+pump)\b", re.I),
)


def _clean_subject_phrase(text: str) -> str:
    """Extract core subject phrase from a user question, stripping conversational wrappers."""
    q = re.sub(r"\s+", " ", (text or "").strip())
    q = re.sub(
        r"^(?:hey|hi|hello|please|plz|can\s+u|can\s+you|could\s+you|do\s+u\s+know|do\s+you\s+know|"
        r"tell\s+me\s+about|tell\s+me|what\s+do\s+you\s+know\s+about|what\s+is|what\s+are|"
        r"who\s+is|explain|describe|find\s+me|search\s+for|look\s+up)\s+",
        "",
        q,
        flags=re.I,
    )
    return q.strip(" ?!.,\"'")


def _extract_list_items(assistant_text: str) -> list[str]:
    """Extract numbered/bulleted item labels from the latest assistant response for ordinal follow-ups."""
    items: list[str] = []
    for line in (assistant_text or "").splitlines():
        m = re.match(r"^\s*(?:\d+[.)]|[-*•])\s+(?:\*\*([^*\n:]{2,60})\*\*|([A-Za-z0-9][A-Za-z0-9 ._\-+/]{1,60}?)(?::|\s+—|\s+-|$))", line)
        if m:
            lbl = (m.group(1) or m.group(2) or "").strip(" .:*")
            if lbl and lbl not in _ENTITY_IGNORE and len(lbl) >= 2:
                items.append(lbl)
    return items[:8]


def extract_entities(text: str) -> list[str]:
    """Extract likely named entities, product/game names, model/platform tags (case-insensitive safe)."""
    if not text:
        return []
    candidates: list[str] = []
    seen_lower: set[str] = set()

    def _add(raw: str) -> None:
        ent = re.sub(r"\s+", " ", raw.strip(" .,!?;:\"'()[]"))
        if not ent or len(ent) < 2:
            return
        if ent in _ENTITY_IGNORE or ent.capitalize() in _ENTITY_IGNORE:
            return
        # Reject purely numeric or punctuation strings
        if re.fullmatch(r"[\d.\-]+", ent):
            return
        low = ent.lower()
        if low not in seen_lower:
            seen_lower.add(low)
            candidates.append(ent)

    # 1. Explicit quoted subjects
    for m in re.finditer(r'["\']([^"\'\n]{2,60})["\']', text):
        _add(m.group(1))

    # 2. Lowercase/mixed technical product & AI model patterns
    for pat in _LOWERCASE_TECH_PATTERNS:
        for m in pat.finditer(text):
            _add(m.group(1))

    # 3. Multi-word capitalized phrases or alphanumeric codes (e.g., "GTA 6", "PS5", "Blender 5.2")
    for m in re.finditer(
        r"\b(?:[A-Z]{2,}[A-Za-z0-9\-]*(?:\s+\d+(?:\.\d+)?)?|"
        r"[A-Z][a-z]+(?:\s+(?:[A-Z][a-z0-9\-]+|\d+(?:\.\d+)?)){0,3})\b",
        text,
    ):
        ent = m.group(0).strip()
        words = ent.split()
        # Drop leading stopword if multi-word (e.g. "The Witcher" vs "In Python")
        while words and words[0] in _ENTITY_IGNORE:
            words.pop(0)
        if not words:
            continue
        cleaned = " ".join(words)
        if cleaned not in _ENTITY_IGNORE:
            _add(cleaned)

    # 4. Subject phrase following "know / about / regarding <subject>" if nothing captured yet
    if not candidates:
        m_sub = re.search(
            r"\b(?:know|about|regarding|for|called|named)\s+([a-z0-9][a-z0-9._\-\s]{2,48})",
            text,
            re.I,
        )
        if m_sub:
            sub = re.sub(r"\b(?:is|are|was|were|please|plz|in|on|for|and)\b.*$", "", m_sub.group(1), flags=re.I).strip()
            # Ignore generic follow-up attribute slots ("the size", "the price", "it", "that")
            if (
                sub
                and len(sub) >= 3
                and not re.fullmatch(
                    r"(?:the\s+)?(?:it|that|this|them|those|size|file\s*size|price|cost|weight|specs?|release|date|one|second\s+one|first\s+one)",
                    sub,
                    re.I,
                )
            ):
                _add(sub)

    return candidates[:8]


def _content_words(text: str) -> set[str]:
    stop = {
        "what", "when", "where", "which", "about", "does", "have", "know", "mean",
        "this", "that", "with", "from", "tell", "explain", "please", "could", "would",
        "should", "there", "their", "they", "them", "your", "mine", "make", "give",
        "show", "some", "more", "very", "just", "also", "want", "need", "like",
        "will", "into", "than", "then", "them", "here", "does", "dont", "cant",
    }
    return {
        w for w in re.findall(r"[a-z0-9]{3,}|[\u0900-\u09FF\u0600-\u06FF]{2,}", (text or "").lower())
        if w not in stop
    }


def resolve_context(
    user_query: str,
    history_messages: list[dict] | list[tuple[str, str]],
    active_state: dict | None = None,
    *,
    active_project: str = "",
    selected_model: str = "",
    current_task: str = "",
) -> dict:
    """Analyze follow-ups, resolve entity references, detect topic shifts, and return updated state + resolved query."""
    q = (user_query or "").strip()
    state = dict(active_state or {})
    prev_entities: list[str] = [
        e for e in (state.get("entities") or [])
        if e and e not in _ENTITY_IGNORE and e.capitalize() not in _ENTITY_IGNORE
    ]
    prev_topic: str = str(state.get("topic") or "")
    prev_constraints: list[str] = list(state.get("constraints") or [])
    prev_items: list[str] = list(state.get("last_items") or [])

    # Normalize history to (role, content)
    turns: list[tuple[str, str]] = []
    for item in history_messages or []:
        if isinstance(item, dict):
            turns.append((str(item.get("role", "")).lower(), str(item.get("content", ""))))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            turns.append((str(item[0]).lower(), str(item[1])))

    recent_user_turns = [c for r, c in turns if r == "user"][-3:]
    last_user = recent_user_turns[-1] if recent_user_turns else ""
    last_ai = next((c for r, c in reversed(turns) if r == "assistant"), "")

    # Harvest entities primarily from recent USER turns (weighted), then latest assistant turn
    recent_user_entities: list[str] = []
    for u_txt in reversed(recent_user_turns[-2:]):
        for ent in extract_entities(u_txt):
            if ent.lower() not in [x.lower() for x in recent_user_entities]:
                recent_user_entities.append(ent)

    if not recent_user_entities and last_user:
        subj = _clean_subject_phrase(last_user)
        if subj and len(subj.split()) <= 6:
            recent_user_entities.append(subj)

    recent_ai_entities = extract_entities(last_ai) if last_ai else []
    ai_items = _extract_list_items(last_ai) or prev_items

    # Decay ancient entities: combine recent user entities + state entities only if relevant
    if recent_user_entities:
        harvested = list(recent_user_entities)
        for ent in prev_entities:
            if ent.lower() not in [h.lower() for h in harvested] and len(harvested) < 6:
                harvested.append(ent)
    elif prev_entities:
        harvested = prev_entities[:6]
    else:
        harvested = recent_ai_entities[:6]

    new_entities = extract_entities(q)
    explicit_reset = bool(_TOPIC_RESET_PATTERNS.search(q))
    is_meta_research = bool(_META_RESEARCH_PATTERNS.match(q))
    has_followup_cue = bool(_FOLLOWUP_PATTERNS.search(q)) or bool(_ORDINAL_PATTERN.search(q)) or is_meta_research
    short_question = len(q.split()) <= 8 and not new_entities

    # Content-word overlap with recent user context (catches lowercase topic switches accurately!)
    q_words = _content_words(q)
    prev_words = _content_words(" ".join(recent_user_turns[-2:])) | _content_words(prev_topic)
    has_word_overlap = bool(q_words & prev_words)

    topic_shifted = False
    if explicit_reset:
        topic_shifted = True
    elif not has_followup_cue and turns:
        if new_entities and harvested:
            prev_l = {e.lower() for e in harvested}
            if not any(ne.lower() in prev_l or any(ne.lower() in pl or pl in ne.lower() for pl in prev_l) for ne in new_entities):
                if len(q.split()) >= 4 and not has_word_overlap:
                    topic_shifted = True
        elif not new_entities and len(q_words) >= 3 and prev_words and not has_word_overlap:
            topic_shifted = True

    is_followup = (has_followup_cue or short_question) and not topic_shifted and bool(harvested or prev_topic or last_user)

    # Constraints (platform/version qualifiers like PS5, Windows 11, Python)
    new_constraints = re.findall(
        r"\b(PS5|PS4|Xbox(?:\s+Series\s+[XS])?|PC|Windows\s+\d+|Linux|Mac|Android|Blender\s*\d+(?:\.\d+)?)\b",
        q,
        re.I,
    )
    if topic_shifted:
        active_entities = new_entities or ([_clean_subject_phrase(q)] if len(_clean_subject_phrase(q).split()) <= 6 else [])
        active_constraints = list(dict.fromkeys(new_constraints))
        active_topic = _clean_subject_phrase(q)[:120] or q[:120]
    else:
        merged_entities = list(new_entities)
        for pe in harvested:
            if pe.lower() not in [e.lower() for e in merged_entities]:
                merged_entities.append(pe)
        active_entities = merged_entities[:6]
        active_constraints = list(dict.fromkeys(prev_constraints + new_constraints))[-4:]
        if is_followup and prev_topic and not new_entities:
            active_topic = prev_topic
        elif is_followup and active_entities:
            active_topic = active_entities[0]
        else:
            active_topic = _clean_subject_phrase(q)[:120] or prev_topic

    # Resolve query for retrieval, web search, and small-model clarity
    resolved_query = q
    if is_meta_research:
        subject = ""
        if recent_user_entities:
            subject = recent_user_entities[0]
        elif last_user and not _META_RESEARCH_PATTERNS.match(last_user):
            subject = _clean_subject_phrase(last_user)
        elif active_entities:
            subject = active_entities[0]
        elif prev_topic:
            subject = _clean_subject_phrase(prev_topic)
        if subject:
            resolved_query = subject
    elif is_followup:
        # Handle ordinal references ("the second one", "the first option")
        ord_m = _ORDINAL_PATTERN.search(q)
        target_entity = ""
        if ord_m and ai_items:
            ordinal = (ord_m.group(1) or ord_m.group(2) or "1").lower()
            idx = _ORDINAL_MAP.get(ordinal, 0)
            if -len(ai_items) <= idx < len(ai_items):
                target_entity = ai_items[idx]
        if not target_entity and active_entities:
            target_entity = active_entities[0]
        elif not target_entity and last_user:
            target_entity = _clean_subject_phrase(last_user)

        if target_entity and target_entity.lower() not in q.lower():
            core_q = re.sub(
                r"^(?:do\s+you\s+know|can\s+you\s+tell\s+me|what\s+is|i\s+mean|tell\s+me|what\s+about|how\s+about)\s+",
                "",
                q,
                flags=re.I,
            )
            if ord_m and ai_items:
                core_q = _ORDINAL_PATTERN.sub(target_entity, core_q)
            core_q = re.sub(r"\b(?:it|its|that|those|they|them|this\s+one)\b", target_entity, core_q, flags=re.I)
            if target_entity.lower() not in core_q.lower():
                core_q = f"{target_entity} {core_q}"
            for c in active_constraints:
                if c.lower() not in core_q.lower():
                    core_q = f"{core_q} {c}"
            resolved_query = re.sub(r"\s+", " ", core_q).strip(" ?.")

    updated_state = {
        "topic": active_topic,
        "entities": active_entities,
        "constraints": active_constraints,
        "last_items": ai_items,
        "is_followup": is_followup,
        "topic_shifted": topic_shifted,
        "is_meta_research": is_meta_research,
        "resolved_query": resolved_query,
        "last_question": q,
        "previous_question": last_user[:200],
        "last_answer_summary": (last_ai.splitlines()[0][:200] if last_ai else ""),
        "active_project": active_project or state.get("active_project", ""),
        "selected_model": selected_model or state.get("selected_model", ""),
        "current_task": current_task or state.get("current_task", ""),
        "objective": (
            active_topic
            if topic_shifted or not state.get("objective")
            else state.get("objective")
        ),
        "unfinished_tasks": state.get("unfinished_tasks") or [],
    }
    return updated_state


def build_incremental_summary(existing_summary: str, messages: list[dict], prev_count: int) -> tuple[str, int]:
    """Build compact summary only for older messages when >= 4 new messages accumulate."""
    total = len(messages)
    if total <= 6 or (total - prev_count) < 4:
        return existing_summary, prev_count

    older = messages[:-4]
    lines: list[str] = []
    for m in older[-8:]:
        role = m.get("role", "user").capitalize()
        first_line = re.sub(r"\s+", " ", (m.get("content") or "").strip()).strip()[:110]
        if first_line:
            lines.append(f"{role}: {first_line}")
    return "\n".join(lines), total
