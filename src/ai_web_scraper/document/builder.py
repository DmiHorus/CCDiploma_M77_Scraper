from __future__ import annotations

import json
from pathlib import Path

from ai_web_scraper.document.markdown import document_to_markdown
from ai_web_scraper.document.metadata import build_metadata
from ai_web_scraper.language import detect_language
from ai_web_scraper.log import stage
from ai_web_scraper.models import Document, FetchResult, ParagraphBlock
from ai_web_scraper.slugs import slug_from_url, slugify


def choose_language(override: str, document: Document) -> str | None:
    if override and override != "auto":
        return override
    texts = []
    if document.title:
        texts.append(document.title)
    for block in document.blocks:
        if isinstance(block, ParagraphBlock):
            texts.append(block.text)
        elif hasattr(block, "text"):
            texts.append(getattr(block, "text"))
    return detect_language("\n".join(texts))


def output_slug(document: Document) -> str:
    if document.title:
        slug = slugify(document.title)
        if slug:
            return slug
    return slug_from_url(document.source_url)


def write_canonical(
    document: Document,
    fetch: FetchResult,
    output_root: Path,
    slug: str,
    *,
    save_html: bool,
    save_metadata: bool,
    save_markdown: bool = True,
    warnings: list[str] | None = None,
) -> Path:
    markdown = document_to_markdown(document, asset_prefix="../")
    md_dir = output_root / "MD"
    md_dir.mkdir(parents=True, exist_ok=True)
    md_path = md_dir / f"{slug}.md"
    md_path.write_text(markdown, encoding="utf-8")
    if save_markdown:
        stage("BUILD", "Markdown created")
    if save_html:
        html_dir = output_root / "HTML"
        html_dir.mkdir(parents=True, exist_ok=True)
        (html_dir / f"{slug}.html").write_text(fetch.html, encoding="utf-8")
    if save_metadata:
        json_dir = output_root / "JSON"
        json_dir.mkdir(parents=True, exist_ok=True)
        payload = build_metadata(document, fetch, output_dir=str(output_root), warnings=warnings)
        (json_dir / f"{slug}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return md_path
