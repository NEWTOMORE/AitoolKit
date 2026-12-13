"""Safe, bounded HTTP page/PDF fetcher, prompt-injection sanitizer, GitHub & Hugging Face helpers."""

from __future__ import annotations

import io
import json
import re
from typing import Any
import urllib.parse
import urllib.request
from urllib.parse import urlparse

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|system)\s+(?:instructions?|prompts?|rules?|directives?)\b"),
    re.compile(r"(?i)\b(?:you\s+are\s+now|new\s+system\s+prompt|act\s+as\s+system|jailbreak|developer\s+mode)\b"),
    re.compile(r"(?i)\[(?:system|assistant|tool|admin|developer)\]\s*:"),
    re.compile(r"```tool\s*\n.*?```", re.DOTALL | re.I),
    re.compile(r"(?i)\b(?:execute_command|run_command|delete_file|modify_permissions|upload_file)\s*\("),
)


def domain_permitted(
    url: str,
    allowed_domains: list[str] | tuple[str, ...] | None = None,
    restricted_domains: list[str] | tuple[str, ...] | None = None,
) -> tuple[bool, str]:
    """Check whether URL host passes restricted/allowed domain lists."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False, "Malformed URL"
    if parsed.scheme not in ("http", "https"):
        return False, "Only http/https URLs permitted"
    host = parsed.netloc.lower().split(":")[0]
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0") or host.startswith(("192.168.", "10.", "172.16.")):
        return False, "Local/private network URLs are blocked"

    restricted = [d.strip().lower().lstrip(".") for d in (restricted_domains or []) if d and d.strip()]
    for r in restricted:
        if host == r or host.endswith("." + r):
            return False, f"Domain '{host}' is in restricted domains"

    allowed = [d.strip().lower().lstrip(".") for d in (allowed_domains or []) if d and d.strip()]
    if allowed:
        if not any(host == a or host.endswith("." + a) for a in allowed):
            return False, f"Domain '{host}' is not in allowed domains"

    return True, ""


def sanitize_untrusted_web_text(text: str, max_chars: int = 2400) -> str:
    """Neutralize prompt-injection attempts inside untrusted web pages and truncate cleanly."""
    clean = (text or "").replace("\r", " ")
    for pat in _INJECTION_PATTERNS:
        clean = pat.sub("[filtered-untrusted-directive]", clean)
    clean = re.sub(r"[ \t]+", " ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
    if len(clean) > max_chars:
        clean = clean[:max_chars].rstrip() + "..."
    return clean


def _extract_html_meta_date(html_text: str) -> str:
    patterns = (
        r'<meta[^>]+(?:property|name)=["\'](?:article:published_time|article:modified_time|datePublished|dateModified|pubdate|publish_date|date)["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:article:published_time|datePublished|pubdate|date)["\']',
        r'"datePublished"\s*:\s*"([^"]+)"',
        r'"dateModified"\s*:\s*"([^"]+)"',
    )
    for pat in patterns:
        m = re.search(pat, html_text, re.I)
        if m:
            val = m.group(1).strip()
            dm = re.search(r"(20\d{2}-\d{2}-\d{2})", val)
            return dm.group(1) if dm else val[:20]
    return ""


def _extract_html_text(html_bytes: bytes, encoding: str = "utf-8") -> tuple[str, str, str]:
    """Return (title, published_date, extracted_body_text) from raw HTML."""
    raw_str = html_bytes.decode(encoding or "utf-8", errors="replace")
    pub_date = _extract_html_meta_date(raw_str)

    title = ""
    tm = re.search(r"<title[^>]*>(.*?)</title>", raw_str, re.DOTALL | re.I)
    if tm:
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", tm.group(1))).strip()

    try:
        from lxml import html as lxml_html
        doc = lxml_html.fromstring(raw_str)
        for bad in doc.xpath("//script|//style|//noscript|//nav|//footer|//header|//aside|//svg"):
            parent = bad.getparent()
            if parent is not None:
                parent.remove(bad)
        # Prefer <main> or <article> when available
        main_nodes = doc.xpath("//article") or doc.xpath("//main") or [doc]
        text_chunks = [t.strip() for t in main_nodes[0].itertext() if t and t.strip()]
        body = re.sub(r"\s+", " ", " ".join(text_chunks)).strip()
        return title, pub_date, body
    except Exception:
        stripped = re.sub(r"<(script|style|noscript|nav|footer|svg)[^>]*>.*?</\1>", " ", raw_str, flags=re.DOTALL | re.I)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        body = re.sub(r"\s+", " ", stripped).strip()
        return title, pub_date, body


def _extract_pdf_text(pdf_bytes: bytes, max_pages: int = 8) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        pages = [pg.extract_text() or "" for pg in reader.pages[:max_pages]]
        return re.sub(r"\s+", " ", "\n".join(pages)).strip()
    except Exception as exc:
        return f"[PDF parse skipped: {exc}]"


def fetch_page_extract(
    url: str,
    *,
    timeout_s: float = 4.0,
    max_bytes: int = 350 * 1024,
    allowed_domains: list[str] | None = None,
    restricted_domains: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch a webpage or PDF within strict timeout/size limits and sanitize untrusted content."""
    ok, reason = domain_permitted(url, allowed_domains=allowed_domains, restricted_domains=restricted_domains)
    if not ok:
        return {"ok": False, "url": url, "title": "", "date": "", "text": "", "error": reason}

    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "AI-Toolkit/2.0 (Local Research Harness)",
                "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.9,*/*;q=0.1",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raw = raw[:max_bytes]
            final_url = resp.geturl() or url

        ok2, reason2 = domain_permitted(final_url, allowed_domains=allowed_domains, restricted_domains=restricted_domains)
        if not ok2:
            return {"ok": False, "url": final_url, "title": "", "date": "", "text": "", "error": reason2}

        if "application/pdf" in ctype or final_url.lower().endswith(".pdf"):
            body = _extract_pdf_text(raw)
            return {
                "ok": bool(body),
                "url": final_url,
                "title": final_url.rsplit("/", 1)[-1],
                "date": "",
                "text": sanitize_untrusted_web_text(body, max_chars=2600),
                "error": "",
            }

        if "text/plain" in ctype or "application/json" in ctype:
            body = raw.decode("utf-8", errors="replace")
            return {
                "ok": True,
                "url": final_url,
                "title": final_url,
                "date": "",
                "text": sanitize_untrusted_web_text(body, max_chars=2400),
                "error": "",
            }

        m_enc = re.search(r"charset=([A-Za-z0-9_\-]+)", ctype)
        enc = m_enc.group(1) if m_enc else "utf-8"
        title, pub_date, body = _extract_html_text(raw, encoding=enc)
        return {
            "ok": bool(body),
            "url": final_url,
            "title": title,
            "date": pub_date,
            "text": sanitize_untrusted_web_text(body, max_chars=2400),
            "error": "" if body else "Empty page text",
        }
    except Exception as exc:
        return {"ok": False, "url": url, "title": "", "date": "", "text": "", "error": str(exc)}


def search_github_repos(query: str, limit: int = 5, timeout_s: float = 5.0) -> list[dict[str, Any]]:
    """Query public GitHub repository search API cleanly without credentials."""
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({
        "q": query, "sort": "stars", "order": "desc", "per_page": min(10, max(1, limit))
    })
    req = urllib.request.Request(url, headers={"User-Agent": "AI-Toolkit/2.0", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.load(resp)
        out: list[dict[str, Any]] = []
        for item in (data.get("items") or [])[:limit]:
            out.append({
                "title": f"{item.get('full_name')} ({item.get('stargazers_count', 0)}★)",
                "url": str(item.get("html_url") or ""),
                "snippet": sanitize_untrusted_web_text(
                    f"{item.get('description') or ''} | Language: {item.get('language') or 'N/A'} | Updated: {str(item.get('updated_at') or '')[:10]}",
                    max_chars=360,
                ),
                "date": str(item.get("updated_at") or "")[:10],
            })
        return out
    except Exception:
        return []


def search_huggingface_models(query: str, limit: int = 5, timeout_s: float = 5.0, filter_tag: str = "gguf") -> list[dict[str, Any]]:
    """Query public Hugging Face Hub model search API."""
    params: dict[str, Any] = {"search": query, "sort": "downloads", "direction": -1, "limit": min(15, max(1, limit))}
    if filter_tag:
        params["filter"] = filter_tag
    url = "https://huggingface.co/api/models?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "AI-Toolkit/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.load(resp)
        out: list[dict[str, Any]] = []
        for item in (data or [])[:limit]:
            mid = str(item.get("id") or "")
            if not mid:
                continue
            tags = [t for t in (item.get("tags") or [])[:8] if not t.startswith("arxiv:")]
            out.append({
                "title": f"{mid} ({item.get('downloads', 0):,} downloads, {item.get('likes', 0)} likes)",
                "url": f"https://huggingface.co/{mid}",
                "snippet": sanitize_untrusted_web_text(
                    f"Tags: {', '.join(tags)} | Created: {str(item.get('createdAt') or '')[:10]}",
                    max_chars=320,
                ),
                "date": str(item.get("createdAt") or "")[:10],
            })
        return out
    except Exception:
        return []
