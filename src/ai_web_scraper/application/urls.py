from __future__ import annotations

from urllib.parse import urlparse

from ai_web_scraper.exceptions import ScraperError

_HTTP_SCHEMES = {"http", "https"}


def validate_http_url(url: str) -> str:
    text = url.strip()
    parsed = urlparse(text)
    if parsed.scheme.lower() not in _HTTP_SCHEMES or not parsed.netloc:
        raise ScraperError(f"Разрешены только ссылки http(s): {url}")
    return text


def unique_http_urls(urls: list[str]) -> tuple[list[str], int]:
    """Keep first occurrence of each http(s) address; count later repeats."""
    cleaned: list[str] = []
    seen: set[str] = set()
    duplicates = 0
    for item in urls:
        if not item or not str(item).strip():
            continue
        url = validate_http_url(str(item))
        if url in seen:
            duplicates += 1
            continue
        seen.add(url)
        cleaned.append(url)
    return cleaned, duplicates
