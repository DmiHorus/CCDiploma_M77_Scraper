from __future__ import annotations

import threading
from pathlib import Path

from ai_web_scraper.acquisition.auth import CredentialProvider
from ai_web_scraper.config import AppConfig
from ai_web_scraper.document.course import CourseEntry, title_from_lesson, write_course_index
from ai_web_scraper.document.outputs import completed_slugs_by_url
from ai_web_scraper.exceptions import ScraperError
from ai_web_scraper.log import EventKind, stage, stage_error, stage_warning
from ai_web_scraper.pipeline.page import ScrapePipeline


async def scrape_urls(
    urls: list[str],
    config: AppConfig,
    output_root: Path,
    *,
    language: str = "auto",
    cancel_event: threading.Event | None = None,
    credential_provider: CredentialProvider | None = None,
    job_id: str | None = None,
) -> list[str]:
    pipeline = ScrapePipeline(config, language=language)
    already = completed_slugs_by_url(
        output_root,
        urls,
        require_markdown=config.output.markdown,
        require_pdf=config.output.pdf,
        require_json=config.output.save_metadata,
    )
    pending = [url for url in urls if url not in already]
    if pending:
        await pipeline.ensure_authenticated(pending, credential_provider, job_id=job_id)
    results: list[str] = []
    failures: list[str] = []
    entries: list[CourseEntry] = []
    total = len(urls)
    for index, url in enumerate(urls, start=1):
        if cancel_event is not None and cancel_event.is_set():
            stage_warning("DONE", "Job cancelled")
            break
        saved = already.get(url)
        if saved:
            stage("DONE", f"Страница {index}/{total}: уже сохранена ({saved})", kind=EventKind.PAGE_DONE)
            results.append(saved)
            entries.append(
                CourseEntry(order=index, url=url, slug=saved, title=title_from_lesson(output_root, saved))
            )
            continue
        try:
            slug = await pipeline.scrape_url(url, output_root, order=index, total=total)
            results.append(slug)
            entries.append(
                CourseEntry(order=index, url=url, slug=slug, title=title_from_lesson(output_root, slug))
            )
        except ScraperError as exc:
            stage_error("DONE", f"Страница {index}/{total}: {exc}", kind=EventKind.PAGE_DONE)
            failures.append(f"{url}: {exc}")
            entries.append(CourseEntry(order=index, url=url, error=str(exc)))
    if failures and not results:
        raise ScraperError("All URLs failed:\n" + "\n".join(failures))
    if failures:
        stage_warning("DONE", f"{len(failures)} URL(s) failed")
    if total > 1:
        write_course_index(
            output_root,
            entries,
            pdf=config.output.pdf,
            css_path=Path(config.output.css_template),
        )
    return results
