"""Bounded, read-only discovery of likely task-listing pages on one site."""
from __future__ import annotations

from urllib.parse import urlparse

from .browser import BrowserManager

TASK_HINTS = (
    "task", "tasks", "microtask", "job", "jobs", "work", "earn", "earning",
    "survey", "surveys", "offer", "offers", "project", "projects", "gig",
    "مهام", "مهمة", "وظائف", "عمل", "استبيان", "استطلاع", "ربح",
)
BLOCKED_HINTS = ("logout", "signout", "delete", "checkout", "payment", "billing", "admin")


def candidate_task_pages(snapshot: dict, limit: int = 6) -> list[str]:
    """Return only same-origin links whose visible label or path suggests task listings."""
    base = urlparse(str(snapshot.get("url", "")))
    if not base.scheme or not base.hostname:
        return []
    origin = (base.scheme.lower(), base.hostname.lower(), base.port)
    candidates: list[str] = []
    seen = {str(snapshot.get("url", ""))}
    for link in snapshot.get("links", []):
        if not isinstance(link, dict):
            continue
        href = str(link.get("href", "")).strip()
        parsed = urlparse(href)
        if not parsed.scheme or not parsed.hostname:
            continue
        if (parsed.scheme.lower(), parsed.hostname.lower(), parsed.port) != origin:
            continue
        path = (parsed.path + " " + str(link.get("text", ""))).casefold()
        if any(word in path for word in BLOCKED_HINTS):
            continue
        if not any(word in path for word in TASK_HINTS):
            continue
        clean_url = parsed._replace(fragment="").geturl()
        if clean_url not in seen:
            seen.add(clean_url)
            candidates.append(clean_url)
        if len(candidates) >= max(0, min(limit, 8)):
            break
    return candidates


async def scan_task_pages(browser: BrowserManager, session_id: str, max_pages: int = 6) -> dict:
    """Inspect a small number of same-origin task pages, then restore the starting page."""
    original = await browser.snapshot(session_id)
    urls = candidate_task_pages(original, max_pages)
    pages = [original]
    try:
        for url in urls:
            await browser.execute(session_id, "navigate", value=url)
            pages.append(await browser.snapshot(session_id))
    finally:
        if urls:
            await browser.execute(session_id, "navigate", value=str(original.get("url", "")))
    combined_text = []
    all_links = []
    for index, page in enumerate(pages):
        combined_text.append(
            f"PAGE {index + 1}: {page.get('title', '')} | {page.get('url', '')}\n"
            f"{page.get('text', '')}"
        )
        all_links.extend(page.get("links", []))
    return {
        "title": original.get("title", ""),
        "url": original.get("url", ""),
        "text": "\n\n".join(combined_text)[:14000],
        "links": all_links[:300],
        "controls": original.get("controls", []),
        "pages_scanned": len(pages),
        "candidate_pages": urls,
    }
