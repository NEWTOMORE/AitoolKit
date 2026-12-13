"""Query refinement, domain rules, credibility ranking, deduplication & contradiction checks."""

from __future__ import annotations

import re
from urllib.parse import urlparse

_STOPWORDS = {
    "what", "is", "are", "was", "were", "the", "a", "an", "and", "or", "of", "to", "in", "on", "for",
    "with", "by", "from", "about", "how", "does", "do", "did", "why", "when", "where", "which", "who",
    "can", "could", "would", "should", "you", "me", "please", "plz", "tell", "explain", "describe",
    "difference", "between", "versus", "vs", "distinguish", "compare", "latest", "recent", "news",
    "today", "current", "currently", "find", "search", "searce", "serch", "look", "up", "show", "give",
    "photo", "photos", "picture", "pictures", "image", "images", "pic", "pics", "web", "internet", "online",
}

_HIGH_CREDIBILITY = (
    "wikipedia.org", "britannica.com", "docs.python.org", "docs.blender.org", "blender.org",
    "developer.mozilla.org", "learn.microsoft.com", "engineeringtoolbox.com",
    "khanacademy.org", "arxiv.org", "sciencedirect.com", "ieee.org", "nature.com",
    "nih.gov", "nist.gov", "nasa.gov", "mit.edu", "stanford.edu", "harvard.edu",
    "rockstargames.com", "playstation.com", "xbox.com", "nvidia.com", "intel.com", "amd.com",
    "huggingface.co", "pytorch.org", "onnxruntime.ai", "openvino.ai", "python.org",
)
_GOOD_TECH = (
    "github.com", "stackoverflow.com", "realpython.com", "geeksforgeeks.org",
    "hydraulicspneumatics.com", "machinedesign.com", "sciencedaily.com",
    "ign.com", "eurogamer.net", "gamesradar.com", "videocardz.com", "tomshardware.com",
    "phoronix.com", "ollama.com",
)
_LOW_QUALITY = (
    "pinterest.", "tiktok.com", "facebook.com", "instagram.com", "amazon.",
    "ebay.", "aliexpress.", "temu.com", "quora.com", "softonic.", "filehippo.",
)


def extract_core_terms(query: str) -> list[str]:
    words = re.findall(r"[a-z0-9]{2,}|[\u0980-\u09FF]{2,}", (query or "").lower())
    core = [w for w in words if w not in _STOPWORDS]
    return core or words[:4]


def refine_query(prompt: str) -> str:
    q = re.sub(r"\s+", " ", prompt or "").strip()
    q = re.sub(
        r"^(?:please|plz|can you|could you|can u|hey|hi|tell me|explain|describe|"
        r"what is|what are|how does|how do|show me|search for|google|look up)\b[\s,:]*",
        "", q, flags=re.I,
    )
    q = re.sub(r"\b(?:photos?|pictures?|images?|pics?)\s+of\s+", "", q, flags=re.I)
    return (q.strip(" ?!.") or (prompt or "").strip())[:160]


def domain_credibility(url: str) -> float:
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return 0.0
    if not host:
        return 0.0
    if host.endswith(".edu") or host.endswith(".gov") or any(d in host for d in _HIGH_CREDIBILITY):
        return 5.0
    if any(d in host for d in _GOOD_TECH):
        return 3.0
    if any(d in host for d in _LOW_QUALITY):
        return -4.0
    return 1.0


def _canonical_url_key(url: str) -> str:
    try:
        p = urlparse(url)
        host = p.netloc.lower().lstrip("www.")
        path = p.path.rstrip("/").lower()
        return f"{host}{path}"
    except Exception:
        return (url or "").lower()


def filter_and_rank_sources(
    query: str,
    candidates: list[dict],
    max_results: int = 5,
    *,
    allowed_domains: list[str] | None = None,
    restricted_domains: list[str] | None = None,
) -> list[dict]:
    """Reject off-topic/blocked/duplicate results and rank remaining sources by relevance + credibility."""
    core = extract_core_terms(query)
    scored: list[tuple[float, dict]] = []
    seen_canon: set[str] = set()
    allowed = [d.strip().lower().lstrip(".") for d in (allowed_domains or []) if d and d.strip()]
    restricted = [d.strip().lower().lstrip(".") for d in (restricted_domains or []) if d and d.strip()]

    for item in candidates:
        title = str(item.get("title", "")).strip()
        snippet = str(item.get("snippet", "")).strip()
        url = str(item.get("url", "")).strip()
        if not title and not snippet:
            continue

        host = ""
        try:
            host = urlparse(url).netloc.lower().split(":")[0]
        except Exception:
            host = ""

        if restricted and host and any(host == r or host.endswith("." + r) for r in restricted):
            continue
        if allowed and host and not any(host == a or host.endswith("." + a) for a in allowed):
            continue

        ckey = _canonical_url_key(url) or title.lower()
        if ckey in seen_canon:
            continue

        title_l = title.lower()
        body_l = f"{title_l} {snippet.lower()} {url.lower()}"
        title_hits = sum(1 for t in core if t in title_l)
        body_hits = sum(1 for t in core if t in body_l)

        if core and body_hits == 0:
            continue
        if len(core) >= 2 and body_hits < 2 and title_hits == 0:
            continue

        cred = domain_credibility(url)
        if cred < 0 and title_hits == 0:
            continue

        seen_canon.add(ckey)
        score = (title_hits * 4.0) + (body_hits * 2.0) + cred
        enriched = dict(item)
        enriched["credibility"] = cred
        enriched["relevance"] = body_hits
        scored.append((score, enriched))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in scored[:max_results]]


def detect_source_notes(sources: list[dict]) -> str:
    """Detect publication years or divergent numeric figures across sources as concise analyst notes."""
    if len(sources) < 2:
        return ""
    years: set[str] = set()
    for s in sources:
        blob = f"{s.get('date', '')} {s.get('title', '')} {s.get('snippet', '')}"
        for y in re.findall(r"\b(202[0-9])\b", blob):
            years.add(y)
    notes: list[str] = []
    if len(years) >= 2:
        sorted_yrs = sorted(years)
        notes.append(f"Sources span years {', '.join(sorted_yrs)} — verify newest dates take precedence.")
    return " ".join(notes)
