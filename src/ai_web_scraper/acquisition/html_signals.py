from __future__ import annotations

from bs4 import BeautifulSoup, Tag

MIN_TEXT_CHARS = 80
SPA_ROOTS = ("#app", "#root", "#__next", "#___gatsby")


def visible_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return soup.get_text(" ", strip=True)


def _inner_text(node: Tag | None) -> str:
    if node is None:
        return ""
    clone = BeautifulSoup(str(node), "lxml")
    for tag in clone.find_all(["script", "style", "noscript"]):
        tag.decompose()
    return clone.get_text(" ", strip=True)


def requires_browser(html: str) -> bool:
    """Heuristic: HTTP HTML is insufficient and JS rendering is needed."""
    if not html or not html.strip():
        return True

    soup = BeautifulSoup(html, "lxml")
    body = soup.body
    if body is None:
        return True

    text = _inner_text(body)
    if len(text) < MIN_TEXT_CHARS:
        return True

    scripts = soup.find_all("script")
    script_chars = 0
    for script in scripts:
        src = script.get("src") or ""
        script_chars += len(src)
        if script.string:
            script_chars += len(script.string)

    if script_chars > 4000 and len(text) < 400:
        return True

    for selector in SPA_ROOTS:
        root = soup.select_one(selector)
        if root is not None and len(_inner_text(root)) < 80:
            return True

    article = soup.find("article") or soup.find("main") or soup.find(attrs={"role": "main"})
    if article is None and len(scripts) >= 5 and len(text) < 500:
        return True

    lowered = text.lower()
    js_hints = (
        "enable javascript",
        "javascript is required",
        "requires javascript",
        "please enable js",
    )
    if any(hint in lowered for hint in js_hints) and len(text) < 800:
        return True

    return False


def looks_like_html(payload: str, content_type: str | None) -> bool:
    if content_type:
        lowered = content_type.lower()
        if "html" in lowered or "xml" in lowered or "text/plain" in lowered:
            return True
        if lowered.startswith("text/"):
            return True
    sample = payload.lstrip()[:200].lower()
    return sample.startswith("<!doctype html") or sample.startswith("<html") or "<body" in sample
