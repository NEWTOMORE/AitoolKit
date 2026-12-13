"""Fast, privacy-safe, configurable internet helper for AI Toolkit.

Rules:
- Never delay the answer indefinitely: every network step obeys configurable deadlines.
- Privacy first: send ONLY concise search queries (never full conversations or local file contents).
- Untrusted web pages are sanitized against prompt injection.
- If offline / search fails -> return cleanly with honest offline notice.
"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
import re
import shutil
import socket
import tempfile
import time
import urllib.parse
import urllib.request
from typing import Any

TOTAL_DEADLINE_S = 6.5      # default total time spent on web before answering anyway
ONLINE_CHECK_S = 0.8        # quick connectivity probe
IMAGE_DL_TIMEOUT_S = 3.0
MAX_IMAGE_BYTES = 3 * 1024 * 1024
IMAGE_CACHE_DIR = os.path.join(tempfile.gettempdir(), "ai_toolkit_web_images")

OFFLINE_NOTICE_TEXT = (
    "Internet unavailable, so I could not verify the latest information. "
    "Here's what I can answer from local knowledge."
)

_WEB_HINTS = re.compile(
    r"\b(search|searce|serch|google|look\s*up|lookup|internet|online|web|website|link|url|source|sources|"
    r"huggingface|github|model\s+release|benchmark|"
    r"latest|newest|recent|recently|today|tonight|yesterday|tomorrow|this\s+(?:week|month|year)|"
    r"current|currently|right\s+now|news|released?|release\s+date|hype|official|file\s*size|size\s+of|specs?|"
    r"price|prices|cost|weather|forecast|score|stock|exchange\s+rate|"
    r"who\s+is|who\s+was|where\s+is|when\s+(?:is|was|did)|how\s+much|"
    r"20[2-9]\d|"
    r"photo|photos|picture|pictures|image|images|pic|pics|show\s+me|looks?\s+like)\b"
    r"|খবর|আজ|সর্বশেষ|দাম|ছবি|আবহাওয়া",
    re.IGNORECASE,
)
_IMAGE_HINTS = re.compile(
    r"\b(photo|photos|picture|pictures|image|images|pic|pics|"
    r"what\s+does\s+.+\s+look|looks?\s+like|show\s+me\s+(?:a\s+)?(?:pic|picture|photo|image|pictures|photos))\b|ছবি",
    re.IGNORECASE,
)
_NON_VISUAL_HINTS = re.compile(
    r"\b(code|script|python|javascript|function|error|traceback|syntax|equation|formula|story|poem)\b",
    re.IGNORECASE,
)
_NO_WEB_HINTS = re.compile(
    r"\b(?:write|create|compose|tell|generate)\s+(?:me\s+)?(?:an?\s+)?(?:\w+\s+){0,3}(?:story|poem|song|essay|roleplay|tale|novel|fiction|scene)\b|"
    r"\b(?:poem|translate|rewrite|roleplay|brainstorm|fix\s+(?:my|this)\s+code|summari[sz]e\s+this|this\s+(?:file|pdf|image|audio))\b",
    re.IGNORECASE,
)


def is_online(timeout: float = ONLINE_CHECK_S) -> bool:
    """Very fast connectivity probe (DNS servers over TCP 53)."""
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 53), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def needs_web(prompt: str) -> bool:
    p = (prompt or "").strip()
    if len(p) < 3:
        return False
    if _NO_WEB_HINTS.search(p) and not re.search(r"\b(search|searce|serch|internet|online|latest|news|verify)\b", p, re.I):
        return False
    return bool(_WEB_HINTS.search(p))


def should_search_web(
    prompt: str,
    resolved_query: str = "",
    *,
    mode: str = "auto",
    has_private_attachment: bool = False,
    manual_force: bool = False,
) -> bool:
    """Evaluate OFF / AUTO / ALWAYS modes cleanly without searching pure creative or private-file prompts."""
    if manual_force:
        return True
    m = (mode or "auto").strip().lower()
    if m == "off":
        return False
    p = (prompt or "").strip()
    rq = (resolved_query or p).strip()
    if has_private_attachment and not re.search(r"\b(search|internet|online|verify|web)\b", p, re.I):
        return False
    if m in ("always", "force"):
        if _NO_WEB_HINTS.search(p) and not re.search(r"\b(search|internet|online|latest|news|verify)\b", p, re.I):
            return False
        if len(p.split()) <= 2 and p.lower() in ("hi", "hello", "hey", "thanks", "ok", "bye"):
            return False
        return True
    return needs_web(rq) or needs_web(p)


def wants_images(prompt: str, *, enabled: bool = True) -> bool:
    if not enabled:
        return False
    p = (prompt or "").strip()
    if _NON_VISUAL_HINTS.search(p) and not re.search(r"\b(photo|picture|image|ছবি)\b", p, re.I):
        return False
    return bool(_IMAGE_HINTS.search(p))


def build_safe_search_query(query: str, *, has_attachment: bool = False) -> str:
    """Enforce privacy: send ONLY minimal search keywords (<=160 chars), never private attachment text."""
    raw = (query or "").strip()
    if has_attachment and "```" in raw:
        raw = raw.split("```")[-1].strip()
    return _clean_query(raw)[:160]


def clear_cache() -> None:
    """Delete cached web images so nothing persists after closing the app."""
    shutil.rmtree(IMAGE_CACHE_DIR, ignore_errors=True)


def _clean_query(prompt: str) -> str:
    try:
        from research.source_filter import refine_query
        return refine_query(prompt)
    except Exception:
        q = re.sub(r"\s+", " ", prompt or "").strip()
        q = re.sub(r"^(please|plz|can you|could you|can u|hey|hi)[\s,]+", "", q, flags=re.I)
        return q[:160] or (prompt or "")[:160]


def _ddgs_text(query: str, max_results: int) -> list[dict]:
    from ddgs import DDGS
    raw: list = []
    for backend in ("bing", "auto"):
        try:
            raw = DDGS(timeout=4).text(query, max_results=max_results, backend=backend) or []
        except Exception:
            raw = []
        if raw:
            break
    out = []
    for r in raw:
        out.append({
            "title": str(r.get("title", "")).strip(),
            "url": str(r.get("href") or r.get("url") or "").strip(),
            "snippet": str(r.get("body", "")).strip(),
        })
    return out


def _ddgs_news(query: str, max_results: int) -> list[dict]:
    from ddgs import DDGS
    out = []
    try:
        raw = DDGS(timeout=4).news(query, max_results=max_results) or []
    except Exception:
        raw = []
    for r in raw:
        date = str(r.get("date", ""))[:10]
        out.append({
            "title": (f"{r.get('title', '')} ({date})" if date else str(r.get("title", ""))).strip(),
            "url": str(r.get("url") or r.get("href") or "").strip(),
            "snippet": str(r.get("body", "")).strip(),
            "date": date,
        })
    return out


def _wiki_search(query: str, max_results: int = 3) -> list[dict]:
    """Direct Wikipedia API fallback (fast, keyless)."""
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "list": "search", "srsearch": query, "format": "json",
        "srlimit": max_results, "utf8": 1,
    })
    req = urllib.request.Request(url, headers={"User-Agent": "AI-Toolkit/2.0 (local desktop app)"})
    with urllib.request.urlopen(req, timeout=4) as resp:
        data = json.load(resp)
    out = []
    for item in data.get("query", {}).get("search", []):
        title = str(item.get("title", ""))
        snippet = re.sub(r"<[^>]+>", "", str(item.get("snippet", "")))
        out.append({
            "title": f"{title} - Wikipedia",
            "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
            "snippet": snippet,
            "date": str(item.get("timestamp") or "")[:10],
        })
    return out


def _ddgs_images(query: str, max_results: int) -> list[str]:
    from ddgs import DDGS
    urls = []
    for r in DDGS(timeout=5).images(query, max_results=max(4, max_results * 4), safesearch="moderate") or []:
        for key in ("image", "thumbnail"):
            u = r.get(key)
            if u and str(u) not in urls:
                urls.append(str(u))
    return urls


def _download_image(url: str) -> str | None:
    try:
        os.makedirs(IMAGE_CACHE_DIR, exist_ok=True)
        name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ".img"
        path = os.path.join(IMAGE_CACHE_DIR, name)
        png_path = path[:-4] + ".png"
        if os.path.exists(png_path) and os.path.getsize(png_path) > 0:
            return png_path
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 AI-Toolkit"})
        with urllib.request.urlopen(req, timeout=IMAGE_DL_TIMEOUT_S) as resp:
            data = resp.read(MAX_IMAGE_BYTES + 1)
        if not data or len(data) > MAX_IMAGE_BYTES:
            return None
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(data))
        img.load()
        img.convert("RGB").save(png_path, "PNG")
        return png_path
    except Exception:
        return None


def gather(
    prompt: str,
    want_images: bool | None = None,
    max_results: int = 5,
    max_images: int = 1,
    deadline: float = TOTAL_DEADLINE_S,
    *,
    page_timeout_s: float = 3.5,
    max_download_kb: int = 350,
    allowed_domains: list[str] | None = None,
    restricted_domains: list[str] | None = None,
    fetch_pages: bool = True,
    image_search_enabled: bool = True,
    has_attachment: bool = False,
) -> dict[str, Any]:
    """Search text (+ optional page extraction & smart images) in parallel under a hard deadline."""
    result: dict[str, Any] = {
        "online": False,
        "timed_out": False,
        "query": "",
        "results": [],
        "images": [],
        "notes": "",
        "offline_notice": "",
    }
    try:
        if not is_online():
            result["offline_notice"] = OFFLINE_NOTICE_TEXT
            return result
        result["online"] = True
        query = build_safe_search_query(prompt, has_attachment=has_attachment)
        result["query"] = query
        if not query:
            return result

        if want_images is None:
            want_images = wants_images(prompt, enabled=image_search_enabled)
        elif not image_search_enabled:
            want_images = False

        try:
            import ddgs  # noqa: F401
            from PIL import Image  # noqa: F401
        except Exception:
            return result

        t_end = time.monotonic() + max(1.0, float(deadline))
        img_query = re.split(r"\s+(?:and|then|also|,)\s+", query, maxsplit=1, flags=re.I)[0].strip() or query
        collected_images: list[str] = []

        def _image_job() -> None:
            urls = _ddgs_images(img_query, max_images)
            with cf.ThreadPoolExecutor(max_workers=4) as dl_pool:
                futs = [dl_pool.submit(_download_image, u) for u in urls[: max(2, max_images * 3)]]
                for fut in cf.as_completed(futs, timeout=max(0.2, t_end - time.monotonic())):
                    p = fut.result()
                    if p and len(collected_images) < max_images:
                        collected_images.append(p)

        pool = cf.ThreadPoolExecutor(max_workers=5)
        try:
            jobs = {pool.submit(_ddgs_text, query, max_results): "text"}
            if re.search(r"\b(news|latest|today|recent|released?|update)\b", prompt or "", re.I):
                jobs[pool.submit(_ddgs_news, query, max_results)] = "news"
            jobs[pool.submit(_wiki_search, img_query, 3)] = "wiki"

            # Add specialized GitHub / Hugging Face searches when relevant
            if re.search(r"\b(github|repo|open[\s-]source|code|library)\b", prompt or "", re.I):
                from research.web_fetcher import search_github_repos
                jobs[pool.submit(search_github_repos, query, 3, 4.0)] = "github"
            if re.search(r"\b(hugging\s*face|hf|gguf|model|llm|abliterated|uncensored|qwen|gemma|llama|deepseek)\b", prompt or "", re.I):
                from research.web_fetcher import search_huggingface_models
                jobs[pool.submit(search_huggingface_models, query, 4, 4.0)] = "hf"

            if want_images and max_images > 0:
                jobs[pool.submit(_image_job)] = "images"

            buckets: dict[str, list[dict]] = {"text": [], "news": [], "wiki": [], "github": [], "hf": []}
            pending = set(jobs)
            try:
                for fut in cf.as_completed(jobs, timeout=max(0.2, t_end - time.monotonic())):
                    pending.discard(fut)
                    kind = jobs[fut]
                    if kind in buckets:
                        try:
                            buckets[kind] = fut.result() or []
                        except Exception:
                            buckets[kind] = []
                    have = len(buckets["text"]) + len(buckets["news"]) + len(buckets["hf"]) + len(buckets["github"])
                    img_pending = any(jobs[f] == "images" for f in pending)
                    if have >= 4 and not img_pending and not any(jobs[f] in ("news", "hf", "github") for f in pending):
                        break
            except cf.TimeoutError:
                result["timed_out"] = True

            merged: list[dict] = []
            seen: set[str] = set()
            for bucket_name in ("hf", "github", "news", "text", "wiki"):
                for r in buckets[bucket_name]:
                    key = r.get("url") or r.get("title")
                    if key and key not in seen and (r.get("snippet") or r.get("title")):
                        seen.add(key)
                        merged.append(r)

            try:
                from research.source_filter import detect_source_notes, filter_and_rank_sources
                ranked = filter_and_rank_sources(
                    query,
                    merged,
                    max_results=max_results,
                    allowed_domains=allowed_domains,
                    restricted_domains=restricted_domains,
                )
                # Fetch top 2 pages cleanly if deadline permits (with prompt-injection sanitization!)
                if fetch_pages and ranked and (t_end - time.monotonic()) > 1.2:
                    from research.web_fetcher import fetch_page_extract, sanitize_untrusted_web_text
                    page_futs = {
                        pool.submit(
                            fetch_page_extract,
                            src["url"],
                            timeout_s=min(float(page_timeout_s), max(0.8, t_end - time.monotonic())),
                            max_bytes=int(max_download_kb) * 1024,
                            allowed_domains=allowed_domains,
                            restricted_domains=restricted_domains,
                        ): idx
                        for idx, src in enumerate(ranked[:2])
                        if src.get("url") and "huggingface.co/" not in src["url"]  # HF API already gives structured metadata
                    }
                    try:
                        for pf in cf.as_completed(page_futs, timeout=max(0.2, t_end - time.monotonic())):
                            idx = page_futs[pf]
                            try:
                                ex = pf.result()
                                if ex.get("ok") and ex.get("text"):
                                    ranked[idx]["extracted_text"] = sanitize_untrusted_web_text(ex["text"], max_chars=900)
                                    if ex.get("date") and not ranked[idx].get("date"):
                                        ranked[idx]["date"] = ex["date"]
                            except Exception:
                                pass
                    except cf.TimeoutError:
                        pass
                result["results"] = ranked
                result["notes"] = detect_source_notes(ranked)
            except Exception:
                result["results"] = merged[:max_results]
            result["images"] = list(collected_images[:max_images])
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    except Exception:
        pass
    return result


def format_context(results: list[dict], max_chars: int = 4200) -> str:
    if not results:
        return ""
    lines = []
    total = 0
    for i, r in enumerate(results, 1):
        date_str = f" (Date: {r['date']})" if r.get("date") else ""
        body = r.get("extracted_text") or r.get("snippet") or ""
        block = f"[{i}] {r['title']}{date_str}\n{body}\nSource: {r['url']}"
        if total + len(block) > max_chars:
            break
        lines.append(block)
        total += len(block)
    return "\n\n".join(lines)


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "latest Blender release photos"
    print("needs_web:", needs_web(q), "wants_images:", wants_images(q))
    g = gather(q)
    print("online:", g["online"], "results:", len(g["results"]), "images:", g["images"])
