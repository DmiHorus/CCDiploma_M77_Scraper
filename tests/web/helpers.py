from __future__ import annotations

import io
import json
import time
from pathlib import Path

from PIL import Image

from ai_web_scraper.application.dto import JobStatus
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.service import ApplicationService
from ai_web_scraper.config import AppConfig
from ai_web_scraper.log import stage, stage_warning


def png_bytes() -> bytes:
    image = Image.new("RGB", (20, 12), (12, 80, 180))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def write_lesson(root: Path, slug: str = "intro", *, warnings: list[str] | None = None, with_image: bool = True) -> Path:
    md_dir = root / "MD"
    html_dir = root / "HTML"
    pdf_dir = root / "PDF"
    json_dir = root / "JSON"
    assets = root / "assets" / slug
    for directory in (md_dir, html_dir, pdf_dir, json_dir, assets):
        directory.mkdir(parents=True, exist_ok=True)
    markdown = "# Introduction\n\nHTTP caching stores a response.\n"
    if with_image:
        markdown += f"\n![Architecture diagram](../assets/{slug}/diagram.png)\n"
        (assets / "diagram.png").write_bytes(png_bytes())
    (md_dir / f"{slug}.md").write_text(markdown, encoding="utf-8")
    (pdf_dir / f"{slug}.pdf").write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n")
    (html_dir / f"{slug}.html").write_text("<html><body>source</body></html>", encoding="utf-8")
    images = []
    if with_image:
        images.append(
            {
                "id": "img-1",
                "file": f"assets/{slug}/diagram.png",
                "source_url": "https://example.com/diagram.png",
                "original_filename": "diagram.png",
                "mime_type": "image/png",
                "width": 20,
                "height": 12,
                "sha256": "abc123",
                "original_alt": "Architecture diagram",
                "original_caption": "System overview",
                "image_class": "diagram",
                "ocr": {"engine": "PaddleOCR", "text": "API Gateway", "language": "en"},
                "ai": {
                    "model": "qwen2.5-vl-7b",
                    "description": "API Gateway routes requests",
                    "uncertainties": ["Label near Service B partially unreadable"],
                },
            }
        )
    (json_dir / f"{slug}.json").write_text(
        json.dumps(
            {
                "title": "Introduction",
                "source_url": "https://example.com/lesson-1",
                "language": "en",
                "warnings": warnings or [],
                "images": images,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return root


async def fake_scrape(urls, config, dest, language="auto", cancel_event=None, **kwargs):
    dest.mkdir(parents=True, exist_ok=True)
    stage("FETCH", f"https://example.com/lesson-1")
    stage("EXTRACT", "ok")
    stage("MEDIA", "1 images found")
    stage_warning("MEDIA", "2 images could not be downloaded")
    stage("OCR", "1 images processed")
    stage("VISION", "1 diagrams analyzed")
    stage("BUILD", "Markdown created")
    stage("PDF", "PDF created")
    page = write_lesson(Path(dest), warnings=["2 images could not be downloaded"])
    stage("DONE", str(page))
    return [page]


def make_service(tmp_path, scrape_fn, store=None):
    config = AppConfig()
    config.cache.directory = str(tmp_path / "cache")
    config.output.directory = str(tmp_path / "output")
    store = store or JobStore(tmp_path / "cache" / "jobs.sqlite")
    return ApplicationService(config, store=store, scrape_fn=scrape_fn, env_path=tmp_path / ".env")


def wait_job(service: ApplicationService, job_id: str, timeout: float = 20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = service.require_job(job_id)
        if job.status in {
            JobStatus.COMPLETED,
            JobStatus.COMPLETED_WITH_WARNINGS,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        }:
            return job
        time.sleep(0.05)
    raise TimeoutError(f"job {job_id} stuck in {job.status}")


async def fail_scrape(urls, config, dest, language="auto", cancel_event=None, **kwargs):
    from ai_web_scraper.exceptions import ScraperError

    raise ScraperError("fetch failed")


async def slow_scrape(urls, config, dest, language="auto", cancel_event=None, **kwargs):
    import asyncio

    for _ in range(200):
        if cancel_event is not None and cancel_event.is_set():
            return []
        await asyncio.sleep(0.05)
    dest.mkdir(parents=True, exist_ok=True)
    return [write_lesson(Path(dest))]
