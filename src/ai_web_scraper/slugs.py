from __future__ import annotations

import re
from urllib.parse import urlparse

_NON_SLUG = re.compile(r"[^\w\s-]", re.UNICODE)
_DASHES = re.compile(r"[-\s]+")


def slugify(value: str, max_length: int = 60) -> str:
    value = value.strip().lower()
    value = _NON_SLUG.sub("", value)
    value = _DASHES.sub("-", value).strip("-")
    if len(value) > max_length:
        value = value[:max_length].rstrip("-")
    return value


def slug_from_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    segment = path.split("/")[-1] if path else ""
    segment = segment.split("?")[0]
    if "." in segment and not segment.startswith("."):
        stem = segment.rsplit(".", 1)[0]
        if stem:
            segment = stem
    slug = slugify(segment)
    return slug or "page"
