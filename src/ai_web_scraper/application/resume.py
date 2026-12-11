from __future__ import annotations

from ai_web_scraper.application.dto import Job, JobOptions, output_root
from ai_web_scraper.document.outputs import completed_slugs_by_url

INTERRUPT_MESSAGE = (
    "Интерфейс или процесс оборвались. Можно продолжить с сохранённых страниц."
)


def completed_for_job(job: Job) -> dict[str, str]:
    options = job.options or JobOptions()
    return completed_slugs_by_url(
        output_root(job),
        job.urls,
        require_markdown=options.save_markdown,
        require_pdf=options.save_pdf,
        require_json=options.save_json,
    )


def remaining_urls(job: Job) -> list[str]:
    done = completed_for_job(job)
    return [url for url in job.urls if url not in done]
