"""Web page fetching + HTML-to-text cleaning (shared by researcher and upload)."""

from __future__ import annotations

import logging
from typing import Optional

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("fetcher")

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
_STRIP_TAGS = ["script", "style", "noscript", "header", "footer", "nav", "form", "aside"]


def clean_html(html: str) -> tuple[str, str]:
    """Return (text, title) from raw HTML."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for tag in soup(_STRIP_TAGS):
        tag.decompose()
    text = soup.get_text(separator=" ", strip=True)
    return text, title


def word_count(text: str) -> int:
    return len((text or "").split())


async def fetch_page(client: httpx.AsyncClient, url: str) -> Optional[tuple[str, str]]:
    """Fetch a URL and return (text, title), or None on failure."""
    try:
        resp = await client.get(url, headers={"User-Agent": _UA}, follow_redirects=True,
                                timeout=20.0)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "")
        if "html" not in ctype and "text" not in ctype:
            return None
        return clean_html(resp.text)
    except Exception as exc:  # noqa: BLE001
        logger.info("fetch failed for %s: %s", url, exc)
        return None
