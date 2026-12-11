from __future__ import annotations

import json
from pathlib import Path


def completed_slugs_by_url(
    dest: Path,
    urls: list[str],
    *,
    require_markdown: bool = True,
    require_pdf: bool = True,
    require_json: bool = True,
) -> dict[str, str]:
    """Map source URL → slug for pages that already have required outputs."""
    wanted = {url for url in urls if url}
    if not wanted:
        return {}
    found: dict[str, str] = {}
    json_dir = dest / "JSON"
    if json_dir.is_dir():
        for path in json_dir.glob("*.json"):
            if path.stem == "index":
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            url = payload.get("source_url")
            slug = path.stem
            if isinstance(url, str) and url in wanted and outputs_complete(
                dest,
                slug,
                require_markdown=require_markdown,
                require_pdf=require_pdf,
                require_json=require_json,
            ):
                found[url] = slug
        index_path = json_dir / "index.json"
        if index_path.is_file():
            try:
                index = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                index = {}
            for page in index.get("pages") or []:
                if not isinstance(page, dict):
                    continue
                url = page.get("url")
                slug = page.get("slug")
                if (
                    isinstance(url, str)
                    and isinstance(slug, str)
                    and url in wanted
                    and url not in found
                    and outputs_complete(
                        dest,
                        slug,
                        require_markdown=require_markdown,
                        require_pdf=require_pdf,
                        require_json=require_json,
                    )
                ):
                    found[url] = slug
    return found


def outputs_complete(
    dest: Path,
    slug: str,
    *,
    require_markdown: bool,
    require_pdf: bool,
    require_json: bool,
) -> bool:
    if require_markdown and not (dest / "MD" / f"{slug}.md").is_file():
        return False
    if require_pdf and not (dest / "PDF" / f"{slug}.pdf").is_file():
        return False
    if require_json and not (dest / "JSON" / f"{slug}.json").is_file():
        return False
    if not require_markdown and not require_json:
        return (dest / "MD" / f"{slug}.md").is_file() or (dest / "JSON" / f"{slug}.json").is_file()
    return True
