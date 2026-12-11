"""Application facade used by the CLI and the web UI.

The work itself lives in focused collaborators: ``ProjectRegistry``
(projects.py), ``JobRunner`` (runner.py), ``SettingsService`` (settings.py),
plus the pure helpers in progress.py, results.py and urls.py.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

from ai_web_scraper.acquisition.auth import CredentialProvider, Credentials
from ai_web_scraper.application.dto import Job, JobOptions
from ai_web_scraper.application.events import EventHub
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.journal import ErrorJournal
from ai_web_scraper.application.progress import STAGES, stages_for_options
from ai_web_scraper.application.projects import ProjectRegistry
from ai_web_scraper.application.results import collect_pages
from ai_web_scraper.application.runner import JobRunner, ScrapeFn
from ai_web_scraper.application.settings import SettingsService
from ai_web_scraper.application.site_env import load_site_credentials, save_site_credentials
from ai_web_scraper.application.urls import unique_http_urls, validate_http_url
from ai_web_scraper.config import AppConfig
from ai_web_scraper.exceptions import ScraperError
from ai_web_scraper.pipeline import scrape_urls
from ai_web_scraper.slugs import slugify

__all__ = [
    "STAGES",
    "ApplicationService",
    "stages_for_options",
    "unique_http_urls",
    "validate_http_url",
]


class ApplicationService:
    def __init__(
        self,
        config: AppConfig,
        *,
        store: JobStore | None = None,
        scrape_fn: ScrapeFn | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
        env_path: Path | None = None,
    ) -> None:
        self.config = config
        cache_dir = Path(config.cache.directory).expanduser()
        self.env_path = env_path or Path.cwd() / ".env"
        self.store = store or JobStore(cache_dir / "jobs.sqlite")
        self.events = EventHub()
        self.scrape_fn = scrape_fn or scrape_urls
        self._loop = loop
        self.journal = ErrorJournal(cache_dir / "error-journal.jsonl")
        self.settings = SettingsService(config, cache_dir / "ui-settings.json")
        self.projects = ProjectRegistry(config, self.store, cancel=lambda job_id: self.runner.cancel(job_id))
        self.runner = JobRunner(
            store=self.store,
            events=self.events,
            journal=self.journal,
            scrape_fn=self.scrape_fn,
            apply_options=self.settings.apply_options,
            open_project=self.projects.open_project,
        )

    # --- errors / CLI ------------------------------------------------------

    def record_error(
        self,
        message: str,
        *,
        source: str = "app",
        job_id: str | None = None,
        path: str | None = None,
        detail: str | None = None,
    ) -> dict:
        return self.runner.record_error(message, source=source, job_id=job_id, path=path, detail=detail)

    def scrape_cli(
        self,
        urls: list[str],
        output_root_path: Path,
        *,
        language: str = "auto",
        credential_provider: CredentialProvider | None = None,
    ) -> list[Path]:
        return asyncio.run(
            self.scrape_fn(
                urls,
                self.config,
                output_root_path,
                language=language,
                credential_provider=credential_provider,
            )
        )

    # --- job creation --------------------------------------------------------

    def create_job(
        self,
        urls: list[str],
        output_path: str,
        options: JobOptions | None = None,
        credentials: Credentials | None = None,
    ) -> Job:
        if not self.runner.accepting:
            raise ScraperError("Сервер завершает работу; новые задачи не принимаются.")
        cleaned, _duplicate_count = unique_http_urls(urls)
        if not cleaned:
            raise ScraperError("Укажите хотя бы одну ссылку http(s).")
        options = options or JobOptions()
        project_name = (options.project_name or "").strip()
        if not project_name:
            raise ScraperError("Укажите название проекта или выберите один из существующих.")
        if not any([options.save_html, options.save_json, options.save_markdown, options.save_pdf]):
            raise ScraperError("Выберите хотя бы один формат вывода: HTML, JSON, MD или PDF.")
        options.project_name = project_name
        cleaned = self.projects.merge_locked_urls(project_name, cleaned)
        slug = slugify(project_name) or "course"
        root = Path(output_path).expanduser() / slug
        job = Job(
            id=uuid.uuid4().hex[:12],
            created_at=datetime.now(UTC),
            urls=cleaned,
            output_path=str(root),
            options=options,
            title=project_name,
        )
        self.store.save(job)
        self.runner.register(job.id)
        remembered = self._remember_job_credentials(credentials)
        if remembered is not None:
            self.runner.preset_credentials[job.id] = remembered
        self.projects.open_project(project_name, job_id=job.id, output_path=job.output_path)
        return job

    def site_credentials(self) -> Credentials | None:
        return load_site_credentials(self.env_path)

    def _remember_job_credentials(self, credentials: Credentials | None) -> Credentials | None:
        username = (credentials.username if credentials else "").strip()
        password = credentials.password if credentials else ""
        if username and password:
            save_site_credentials(username, password, self.env_path)
            return Credentials(username=username, password=password)
        return load_site_credentials(self.env_path)

    # --- projects ------------------------------------------------------------

    def recent_project_names(self, limit: int = 20) -> list[str]:
        return self.projects.recent_project_names(limit)

    def sidebar_projects(self, limit: int = 40) -> list[dict]:
        return self.projects.sidebar_projects(limit)

    def open_project(
        self, project_name: str, *, job_id: str | None = None, output_path: str | None = None
    ) -> dict:
        return self.projects.open_project(project_name, job_id=job_id, output_path=output_path)

    def close_project(self, project_name: str) -> dict:
        return self.projects.close_project(project_name)

    def urls_for_project(self, project_name: str, *, limit: int = 500) -> list[str]:
        return self.projects.urls_for_project(project_name, limit=limit)

    def project_pages(self, project_name: str, *, limit: int = 500) -> dict:
        return self.projects.project_pages(project_name, limit=limit)

    def lock_project_pages(self, project_name: str, urls: list[str]) -> dict:
        return self.projects.lock_project_pages(project_name, urls)

    def append_project_pages(self, project_name: str, urls: list[str]) -> dict:
        return self.projects.append_project_pages(project_name, urls)

    # --- jobs ----------------------------------------------------------------

    def start_job(self, job_id: str) -> Job:
        return self.runner.start_job(job_id)

    def resume_job(self, job_id: str) -> Job:
        return self.runner.resume_job(job_id)

    def recover_orphaned_jobs(self, *, auto_resume: bool = True) -> list[Job]:
        return self.runner.recover_orphaned_jobs(auto_resume=auto_resume)

    def remaining_urls(self, job: Job) -> list[str]:
        return self.runner.remaining_urls(job)

    def completed_pages(self, job: Job) -> dict[str, str]:
        return self.runner.completed_pages(job)

    def get_job(self, job_id: str) -> Job | None:
        return self.store.get(job_id)

    def require_job(self, job_id: str) -> Job:
        return self.runner.require_job(job_id)

    def recent_jobs(self, limit: int = 20) -> list[Job]:
        return self.store.recent(limit)

    def cancel(self, job_id: str) -> Job:
        return self.runner.cancel(job_id)

    def submit_credentials(self, job_id: str, username: str, password: str) -> None:
        self.runner.submit_credentials(job_id, username, password)

    def collect_pages(self, job: Job):
        return collect_pages(job)

    def preview_html(self, markdown: str) -> str:
        from ai_web_scraper.rendering.html import markdown_to_html

        return markdown_to_html(markdown)

    def shutdown(self) -> None:
        self.runner.shutdown()

    # --- settings ------------------------------------------------------------

    def apply_options(self, options: JobOptions) -> AppConfig:
        return self.settings.apply_options(options)

    def dependency_status(self) -> list[dict[str, str]]:
        return self.settings.dependency_status()

    def save_ui_settings(self, payload: dict) -> None:
        self.settings.save_ui_settings(payload)

    def load_ui_settings(self) -> dict:
        return self.settings.load_ui_settings()

    def cache_stats(self) -> dict[str, str | int]:
        return self.settings.cache_stats()

    def clear_cache(self) -> dict[str, str | int]:
        return self.settings.clear_cache()
