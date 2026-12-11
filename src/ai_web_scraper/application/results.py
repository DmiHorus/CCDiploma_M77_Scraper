from __future__ import annotations

import json

from ai_web_scraper.application.dto import Job, PageResult, output_root


def collect_pages(job: Job) -> list[PageResult]:
    """Read the finished pages of a job back from its output folder."""
    root = output_root(job)
    md_dir = root / "MD"
    if not md_dir.is_dir():
        return []
    pages: list[PageResult] = []
    for md_file in sorted(md_dir.glob("*.md")):
        slug = md_file.stem
        if slug == "index":
            continue
        meta_path = root / "JSON" / f"{slug}.json"
        title = slug
        warnings: list[str] = []
        url = None
        images = 0
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            title = meta.get("title") or title
            warnings = list(meta.get("warnings") or [])
            url = meta.get("source_url")
            images = len(meta.get("images") or [])
        pages.append(
            PageResult(
                id=slug,
                title=title,
                url=url,
                directory=slug,
                warnings=warnings,
                has_markdown=True,
                has_pdf=(root / "PDF" / f"{slug}.pdf").is_file(),
                has_source=(root / "HTML" / f"{slug}.html").is_file(),
                image_count=images,
            )
        )
    return pages


def collect_job_warnings(job: Job) -> list[str]:
    warnings: list[str] = list(job.warnings)
    for page in job.pages:
        for item in page.warnings:
            if item not in warnings:
                warnings.append(item)
    return warnings
