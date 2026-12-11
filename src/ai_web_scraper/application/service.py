from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import uuid
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from ai_web_scraper.acquisition.auth import Credentials, CredentialProvider, LoginContext
from ai_web_scraper.application.dto import Job, JobOptions, JobStatus, PageResult, ProgressEvent, output_root
from ai_web_scraper.application.events import EventHub
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.journal import ErrorJournal
from ai_web_scraper.application.resume import (
    INTERRUPT_MESSAGE,
    completed_for_job,
    remaining_urls as remaining_job_urls,
)
from ai_web_scraper.document.outputs import completed_slugs_by_url
from ai_web_scraper.application.site_env import load_site_credentials, save_site_credentials
from ai_web_scraper.config import AppConfig
from ai_web_scraper.exceptions import ScraperError
from ai_web_scraper.log import progress_hook
from ai_web_scraper.pipeline import scrape_urls
from ai_web_scraper.slugs import slugify

STAGES = ("FETCH", "EXTRACT", "MEDIA", "OCR", "VISION", "BUILD", "PDF", "DONE")


def stages_for_options(options: JobOptions | None) -> tuple[str, ...]:
    """Pipeline stages that actually run for this job's settings."""
    options = options or JobOptions()
    stages = ["FETCH", "EXTRACT", "MEDIA"]
    if options.ocr != "off":
        stages.append("OCR")
    if options.vision != "off":
        stages.append("VISION")
    stages.append("BUILD")
    if options.save_pdf:
        stages.append("PDF")
    stages.append("DONE")
    return tuple(stages)


def _intra_stage_fraction(stage: str, message: str) -> float | None:
    text = message or ""
    if stage == "MEDIA":
        match = re.search(r"(\d+)\s*/\s*(\d+)", text)
        if not match:
            return 0.0 if "images found" in text else None
        done, total = int(match.group(1)), int(match.group(2))
        if total <= 0:
            return 1.0
        return min(1.0, max(0.0, done / total))
    if stage != "VISION":
        return None
    lowered = text.lower()
    if "диаграмм" in lowered and "нет" in lowered:
        return 1.0
    if "кэш" in lowered and "не нужна" in lowered:
        return 1.0
    ratio = re.search(r"(\d+)\s*/\s*(\d+)", text)
    pct = re.search(r"(\d+)\s*%", text)
    if "загрузк" in lowered or "скачива" in lowered:
        if pct:
            return min(0.45, 0.05 + 0.40 * int(pct.group(1)) / 100.0)
        if ratio and int(ratio.group(2)) > 0:
            return min(0.45, 0.05 + 0.40 * int(ratio.group(1)) / int(ratio.group(2)))
        return 0.08
    if "уже на диске" in lowered:
        return 0.5
    if ratio and int(ratio.group(2)) > 0:
        done, total = int(ratio.group(1)), int(ratio.group(2))
        return min(1.0, 0.55 + 0.45 * done / total)
    return 0.2


def _is_page_done_message(message: str) -> bool:
    text = (message or "").strip()
    if not text or text == "Job cancelled":
        return False
    if "URL(s) failed" in text:
        return False
    return True


_HTTP_SCHEMES = {"http", "https"}
_ACTIVE_STATUSES = {JobStatus.PENDING, JobStatus.RUNNING, JobStatus.AWAITING_CREDENTIALS}

ScrapeFn = Callable[..., Awaitable[list[Path]]]


class _ServiceCredentialProvider:
    """Bridges the pipeline's login pre-flight to the web UI.

    Pauses the job (status -> AWAITING_CREDENTIALS, an SSE event is emitted
    so the job page can show a login form) and blocks until either
    POST /jobs/{id}/credentials resolves it or the job is cancelled — the
    existing Cancel button doubles as "decline the login".
    """

    def __init__(
        self,
        service: "ApplicationService",
        job_id: str,
        cancel_event: threading.Event,
        preset: Credentials | None = None,
    ) -> None:
        self._service = service
        self._job_id = job_id
        self._cancel_event = cancel_event
        self.preset = preset

    async def request(self, context: LoginContext) -> Credentials | None:
        service = self._service
        preset = service._preset_credentials.get(self._job_id)
        if preset is not None:
            return preset
        job = service.require_job(self._job_id)
        job.status = JobStatus.AWAITING_CREDENTIALS
        job.extra["login_url"] = context.url
        service.store.save(job)
        service._emit(job, "credentials_required", message=f"Требуется вход: {context.url}")
        wait_event = threading.Event()
        box: dict[str, Credentials] = {}
        service._credential_waits[self._job_id] = (wait_event, box)
        try:
            while not wait_event.is_set():
                if self._cancel_event.is_set():
                    return None
                await asyncio.to_thread(wait_event.wait, 0.5)
            credentials = box.get("credentials")
            if credentials is not None:
                job = service.require_job(self._job_id)
                job.status = JobStatus.RUNNING
                service.store.save(job)
                service._emit(job, "stage_progress", message="Данные для входа получены; продолжаем.")
            return credentials
        finally:
            service._credential_waits.pop(self._job_id, None)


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
        self._cancels: dict[str, threading.Event] = {}
        self._credential_waits: dict[str, tuple[threading.Event, dict[str, Credentials]]] = {}
        self._preset_credentials: dict[str, Credentials] = {}
        self._lock = threading.Lock()
        self._running: str | None = None
        self._accepting = True
        self._loop = loop
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-scraper-job")
        self._settings_path = cache_dir / "ui-settings.json"
        self.journal = ErrorJournal(cache_dir / "error-journal.jsonl")

    def record_error(
        self,
        message: str,
        *,
        source: str = "app",
        job_id: str | None = None,
        path: str | None = None,
        detail: str | None = None,
    ) -> dict:
        return self.journal.record(
            message,
            source=source,
            job_id=job_id,
            path=path,
            detail=detail,
        )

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

    def create_job(
        self,
        urls: list[str],
        output_path: str,
        options: JobOptions | None = None,
        credentials: Credentials | None = None,
    ) -> Job:
        if not self._accepting:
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
        cleaned = self._merge_locked_project_urls(project_name, cleaned)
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
        self._cancels[job.id] = threading.Event()
        remembered = self._remember_job_credentials(credentials)
        if remembered is not None:
            self._preset_credentials[job.id] = remembered
        self.open_project(project_name, job_id=job.id, output_path=job.output_path)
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

    def recent_project_names(self, limit: int = 20) -> list[str]:
        return [item["name"] for item in self.sidebar_projects(limit=limit)]

    def sidebar_projects(self, limit: int = 40) -> list[dict]:
        """Projects currently loaded in the UI — not job or catalog history."""
        records = self._read_open_projects()
        ranked = sorted(
            records.items(),
            key=lambda item: str((item[1] or {}).get("opened_at") or ""),
            reverse=True,
        )
        items: list[dict] = []
        for name, rec in ranked:
            label = (name or "").strip()
            if not label:
                continue
            rec = rec if isinstance(rec, dict) else {}
            job = self.store.get(rec.get("job_id") or "") if rec.get("job_id") else None
            if job is None:
                job = self._latest_job_for_project(label)
            items.append(
                {
                    "name": label,
                    "status": job.status.value if job else str(rec.get("status") or "PENDING"),
                    "job_id": job.id if job else rec.get("job_id"),
                    "output_path": (job.output_path if job else rec.get("output_path")) or "",
                }
            )
            if len(items) >= limit:
                break
        return items

    def open_project(
        self,
        project_name: str,
        *,
        job_id: str | None = None,
        output_path: str | None = None,
    ) -> dict:
        name = (project_name or "").strip()
        if not name:
            return {}
        with self._lock:
            records = self._read_open_projects()
            rec = records.get(name) if isinstance(records.get(name), dict) else {}
            if job_id:
                rec["job_id"] = job_id
            if output_path:
                rec["output_path"] = output_path
            rec["opened_at"] = datetime.now(UTC).isoformat()
            rec["name"] = name
            records[name] = rec
            self._write_open_projects(records)
        return rec

    def close_project(self, project_name: str) -> dict:
        name = (project_name or "").strip()
        if not name:
            raise ScraperError("Укажите название проекта, чтобы закрыть его.")
        cancelled: list[str] = []
        for job in self.store.recent(limit=200):
            job_name = (job.options.project_name or job.title or "").strip()
            if job_name != name:
                continue
            if job.status in _ACTIVE_STATUSES or job.status == JobStatus.INTERRUPTED:
                self.cancel(job.id)
                cancelled.append(job.id)
        with self._lock:
            catalog = self._read_project_catalog()
            catalog.pop(name, None)
            self._write_project_catalog(catalog)
            records = self._read_open_projects()
            records.pop(name, None)
            self._write_open_projects(records)
        return {"closed": name, "cancelled": cancelled}

    def urls_for_project(self, project_name: str, *, limit: int = 500) -> list[str]:
        return list(self.project_pages(project_name, limit=limit)["urls"])

    def project_pages(self, project_name: str, *, limit: int = 500) -> dict:
        """Canonical page list: locked catalog first, otherwise history union."""
        name = (project_name or "").strip()
        if not name:
            return {"name": "", "urls": [], "count": 0, "locked": False, "source": "empty"}
        catalog = self._read_project_catalog()
        record = catalog.get(name) or {}
        if record.get("locked") and record.get("urls"):
            urls = [item for item in record["urls"] if item]
            payload = {
                "name": name,
                "urls": urls,
                "count": len(urls),
                "locked": True,
                "source": "catalog",
                "locked_at": record.get("locked_at"),
            }
        else:
            urls = self._history_urls_for_project(name, limit=limit)
            payload = {
                "name": name,
                "urls": urls,
                "count": len(urls),
                "locked": False,
                "source": "history",
                "locked_at": None,
            }
        return self._with_download_coverage(payload)

    def lock_project_pages(self, project_name: str, urls: list[str]) -> dict:
        name = (project_name or "").strip()
        if not name:
            raise ScraperError("Укажите название проекта, чтобы зафиксировать список страниц.")
        cleaned, duplicate_count = unique_http_urls(urls)
        if not cleaned:
            raise ScraperError("Чтобы зафиксировать состав проекта, нужен хотя бы один http(s) адрес.")
        catalog = self._read_project_catalog()
        catalog[name] = {
            "urls": cleaned,
            "locked": True,
            "locked_at": datetime.now(UTC).isoformat(),
            "count": len(cleaned),
        }
        self._write_project_catalog(catalog)
        result = self.project_pages(name)
        result["duplicates_dropped"] = duplicate_count
        result["added"] = 0
        self.open_project(name)
        return result

    def append_project_pages(self, project_name: str, urls: list[str]) -> dict:
        name = (project_name or "").strip()
        if not name:
            raise ScraperError("Укажите название проекта, чтобы дополнить список страниц.")
        incoming, duplicate_count = unique_http_urls(urls)
        if not incoming:
            raise ScraperError("Чтобы дополнить проект, нужна хотя бы одна новая http(s) ссылка.")
        catalog = self._read_project_catalog()
        record = catalog.get(name) or {}
        existing = [item for item in (record.get("urls") or []) if item]
        if not existing:
            existing = self._history_urls_for_project(name)
        existing_set = set(existing)
        added = [url for url in incoming if url not in existing_set]
        merged, _dropped = unique_http_urls([*existing, *incoming])
        catalog[name] = {
            "urls": merged,
            "locked": True,
            "locked_at": datetime.now(UTC).isoformat(),
            "count": len(merged),
        }
        self._write_project_catalog(catalog)
        result = self.project_pages(name)
        result["duplicates_dropped"] = duplicate_count
        result["added"] = len(added)
        self.open_project(name)
        return result

    def _merge_locked_project_urls(self, project_name: str, urls: list[str]) -> list[str]:
        catalog = self._read_project_catalog()
        record = catalog.get(project_name) or {}
        existing = [item for item in (record.get("urls") or []) if item]
        if not record.get("locked") or not existing:
            return urls
        merged, _dropped = unique_http_urls([*existing, *urls])
        if merged != existing:
            catalog[project_name] = {
                **record,
                "urls": merged,
                "locked": True,
                "locked_at": datetime.now(UTC).isoformat(),
                "count": len(merged),
            }
            self._write_project_catalog(catalog)
        return merged

    def _latest_job_for_project(self, name: str) -> Job | None:
        for job in self.store.recent(limit=100):
            if (job.options.project_name or "").strip() == name:
                return job
        return None

    def _with_download_coverage(self, payload: dict) -> dict:
        urls = list(payload.get("urls") or [])
        payload["downloaded"] = []
        payload["missing"] = list(urls)
        payload["downloaded_count"] = 0
        payload["missing_count"] = len(urls)
        job = self._latest_job_for_project(payload.get("name") or "")
        if job is None or not urls:
            return payload
        found = completed_slugs_by_url(
            output_root(job),
            urls,
            require_markdown=job.options.save_markdown,
            require_pdf=job.options.save_pdf,
            require_json=job.options.save_json,
        )
        payload["downloaded"] = [url for url in urls if url in found]
        payload["missing"] = [url for url in urls if url not in found]
        payload["downloaded_count"] = len(payload["downloaded"])
        payload["missing_count"] = len(payload["missing"])
        return payload

    def _history_urls_for_project(self, name: str, *, limit: int = 500) -> list[str]:
        urls: list[str] = []
        for job in self.store.recent(limit):
            job_name = (job.options.project_name or "").strip()
            if job_name != name:
                continue
            for url in job.urls:
                if url and url not in urls:
                    urls.append(url)
            for page in job.pages:
                if page.url and page.url not in urls:
                    urls.append(page.url)
        return urls

    def _project_catalog_path(self) -> Path:
        return Path(self.config.cache.directory).expanduser() / "projects.json"

    def _open_projects_path(self) -> Path:
        return Path(self.config.cache.directory).expanduser() / "open_projects.json"

    def _read_open_projects(self) -> dict:
        path = self._open_projects_path()
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write_open_projects(self, records: dict) -> None:
        path = self._open_projects_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _read_project_catalog(self) -> dict:
        path = self._project_catalog_path()
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write_project_catalog(self, catalog: dict) -> None:
        path = self._project_catalog_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def start_job(self, job_id: str) -> Job:
        job = self.require_job(job_id)
        if job.status != JobStatus.PENDING:
            return job
        self._cancels.setdefault(job_id, threading.Event())
        self._pool.submit(self._run_job_thread, job_id)
        return job

    def resume_job(self, job_id: str) -> Job:
        job = self.require_job(job_id)
        if job.status not in {JobStatus.INTERRUPTED, JobStatus.FAILED}:
            raise ScraperError("Продолжить можно только оборванную или завершившуюся с ошибкой задачу.")
        if not self._accepting:
            raise ScraperError("Сервер завершает работу; новые задачи не принимаются.")
        leftover = remaining_job_urls(job)
        if not leftover:
            job.pages = self.collect_pages(job)
            job.warnings = _collect_job_warnings(job)
            job.status = (
                JobStatus.COMPLETED_WITH_WARNINGS if job.warnings else JobStatus.COMPLETED
            )
            job.progress = 100
            job.finished_at = datetime.now(UTC)
            self.store.save(job)
            return job
        job.status = JobStatus.PENDING
        job.finished_at = None
        job.errors = [item for item in job.errors if item != INTERRUPT_MESSAGE]
        job.extra["pages_completed"] = 0
        self._cancels[job.id] = threading.Event()
        self.store.save(job)
        self.open_project((job.options.project_name or job.title or "").strip(), job_id=job.id, output_path=job.output_path)
        self._pool.submit(self._run_job_thread, job.id)
        return job

    def recover_orphaned_jobs(self, *, auto_resume: bool = True) -> list[Job]:
        """Mark jobs left RUNNING after a process crash so they can continue."""
        recovered: list[Job] = []
        live = self._running
        owned = set(self._cancels)
        for job in self.store.list_by_status(
            {
                JobStatus.RUNNING.value,
                JobStatus.AWAITING_CREDENTIALS.value,
                JobStatus.PENDING.value,
            }
        ):
            if job.id == live or job.id in owned:
                continue
            job.status = JobStatus.INTERRUPTED
            job.finished_at = datetime.now(UTC)
            if INTERRUPT_MESSAGE not in job.errors:
                job.errors.append(INTERRUPT_MESSAGE)
            self.store.save(job)
            recovered.append(job)
        if auto_resume and recovered and self._running is None and self._accepting:
            for job in recovered:
                if remaining_job_urls(job):
                    try:
                        self.resume_job(job.id)
                    except ScraperError:
                        break
                    break
        return recovered

    def remaining_urls(self, job: Job) -> list[str]:
        return remaining_job_urls(job)

    def completed_pages(self, job: Job) -> dict[str, str]:
        return completed_for_job(job)

    def get_job(self, job_id: str) -> Job | None:
        return self.store.get(job_id)

    def require_job(self, job_id: str) -> Job:
        job = self.store.get(job_id)
        if job is None:
            raise ScraperError(f"Задача не найдена: {job_id}")
        return job

    def recent_jobs(self, limit: int = 20) -> list[Job]:
        return self.store.recent(limit)

    def preview_html(self, markdown: str) -> str:
        from ai_web_scraper.rendering.html import markdown_to_html

        return markdown_to_html(markdown)

    def cancel(self, job_id: str) -> Job:
        job = self.require_job(job_id)
        event = self._cancels.get(job_id)
        if event is not None:
            event.set()
        if job.status in _ACTIVE_STATUSES or job.status == JobStatus.INTERRUPTED:
            job.status = JobStatus.CANCELLED
            job.finished_at = datetime.now(UTC)
            self.store.save(job)
            self._emit(job, "job_cancelled", message="Задача отменена")
        return job

    def submit_credentials(self, job_id: str, username: str, password: str) -> None:
        pending = self._credential_waits.get(job_id)
        if pending is None:
            raise ScraperError("Нет ожидающего запроса на вход для этой задачи.")
        wait_event, box = pending
        box["credentials"] = Credentials(username=username, password=password)
        wait_event.set()

    def shutdown(self) -> None:
        self._accepting = False
        for job_id, event in list(self._cancels.items()):
            event.set()
            job = self.store.get(job_id)
            if job and job.status in _ACTIVE_STATUSES:
                job.status = JobStatus.CANCELLED
                job.finished_at = datetime.now(UTC)
                self.store.save(job)
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.store.close()

    def apply_options(self, options: JobOptions) -> AppConfig:
        config = self.config.model_copy(deep=True)
        config.fetch.browser = options.browser
        config.ocr.enabled = options.ocr
        config.vision.enabled = options.vision
        config.ocr.language = options.language
        if options.storage_state:
            config.fetch.storage_state = options.storage_state
        config.output.save_source_html = options.save_html
        config.output.save_metadata = options.save_json
        config.output.markdown = options.save_markdown
        config.output.pdf = options.save_pdf
        return config

    def dependency_status(self) -> list[dict[str, str]]:
        from ai_web_scraper.acquisition.playwright_runtime import chromium_is_installed

        playwright_ready = _try_import("playwright") and chromium_is_installed()
        items = [
            _dep(
                "Playwright",
                playwright_ready,
                "Установите Chromium: uv run playwright install chromium",
            ),
            _dep("PaddleOCR", _try_import("paddleocr"), "Диаграммы останутся изображениями; текст OCR не будет распознан."),
            _dep("Qwen2.5-VL", _vision_ready(self.config), "Диаграммы останутся изображениями; описания от ИИ не будут созданы."),
            _dep("WeasyPrint", _try_import("weasyprint"), "Markdown будет сохранён; PDF не будет создан."),
        ]
        return items

    def save_ui_settings(self, payload: dict) -> None:
        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        current = self.load_ui_settings()
        current.update(payload)
        self._settings_path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def load_ui_settings(self) -> dict:
        if not self._settings_path.is_file():
            return {
                "output_directory": self.config.output.directory,
                "browser": self.config.fetch.browser,
                "ocr": self.config.ocr.enabled,
                "vision": self.config.vision.enabled,
                "language": self.config.ocr.language,
                "storage_state": self.config.fetch.storage_state,
                "save_html": self.config.output.save_source_html,
                "save_json": self.config.output.save_metadata,
                "save_markdown": self.config.output.markdown,
                "save_pdf": self.config.output.pdf,
            }
        data = json.loads(self._settings_path.read_text(encoding="utf-8"))
        data.setdefault("save_html", True)
        data.setdefault("save_json", True)
        data.setdefault("save_markdown", True)
        data.setdefault("save_pdf", True)
        return data

    def cache_stats(self) -> dict[str, str | int]:
        root = Path(self.config.cache.directory).expanduser()
        total = 0
        if root.is_dir():
            for path in root.rglob("*"):
                if path.is_file() and path.name not in {"jobs.sqlite", "ui-settings.json"}:
                    total += path.stat().st_size
        return {"directory": str(root), "bytes": total}

    def clear_cache(self) -> dict[str, str | int]:
        root = Path(self.config.cache.directory).expanduser()
        for name in ("pages", "images", "ocr", "vision"):
            folder = root / name
            if not folder.is_dir():
                continue
            for path in folder.rglob("*"):
                if path.is_file():
                    path.unlink()
        return self.cache_stats()

    def collect_pages(self, job: Job) -> list[PageResult]:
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

    def _run_job_thread(self, job_id: str) -> None:
        with self._lock:
            self._running = job_id
        try:
            asyncio.run(self._execute(job_id))
        finally:
            with self._lock:
                if self._running == job_id:
                    self._running = None

    async def _execute(self, job_id: str) -> None:
        job = self.require_job(job_id)
        cancel = self._cancels.setdefault(job_id, threading.Event())
        if cancel.is_set():
            job.status = JobStatus.CANCELLED
            job.finished_at = datetime.now(UTC)
            self.store.save(job)
            self._preset_credentials.pop(job_id, None)
            return
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        job.current_stage = "FETCH"
        job.extra["pages_completed"] = 0
        self.store.save(job)
        self._emit(job, "job_started", message="Job started")
        token = progress_hook.set(lambda stage, level, message: self._on_stage(job_id, stage, level, message))
        try:
            config = self.apply_options(job.options)
            dest = Path(job.output_path)
            dest.mkdir(parents=True, exist_ok=True)
            provider = _ServiceCredentialProvider(
                self, job_id, cancel, preset=self._preset_credentials.get(job_id)
            )
            await self.scrape_fn(
                job.urls,
                config,
                dest,
                language=job.options.language,
                cancel_event=cancel,
                credential_provider=provider,
                job_id=job_id,
            )
            job = self.require_job(job_id)
            if cancel.is_set() or job.status == JobStatus.CANCELLED:
                job.status = JobStatus.CANCELLED
            else:
                job.pages = self.collect_pages(job)
                job.warnings = _collect_job_warnings(job)
                job.status = (
                    JobStatus.COMPLETED_WITH_WARNINGS if job.warnings else JobStatus.COMPLETED
                )
                # job.title is the user-chosen project name (required at
                # creation) and must stay put — it used to be overwritten
                # with the scraped page's own title for single-URL jobs,
                # which defeats the point of requiring a project name.
            job.progress = 100
            job.finished_at = datetime.now(UTC)
            self.store.save(job)
            event_type = "job_completed" if job.status != JobStatus.CANCELLED else "job_cancelled"
            self._emit(job, event_type, message=job.status.value, progress=100)
        except Exception as exc:
            job = self.require_job(job_id)
            if cancel.is_set() or job.status == JobStatus.CANCELLED:
                job.status = JobStatus.CANCELLED
            else:
                job.status = JobStatus.FAILED
                job.errors.append(str(exc))
                self.record_error(str(exc), source="job", job_id=job_id)
            job.finished_at = datetime.now(UTC)
            self.store.save(job)
            self._emit(job, "job_failed", message=str(exc), level="error")
        finally:
            progress_hook.reset(token)
            self.events.close(job_id)
            self._preset_credentials.pop(job_id, None)

    def _on_stage(self, job_id: str, stage: str, level: str, message: str) -> None:
        job = self.store.get(job_id)
        if job is None:
            return
        job.current_stage = stage
        job.log.append(f"[{stage}] {message}")
        if level == "warning":
            job.warnings.append(message)
            event_type = "warning"
        elif level == "error":
            job.errors.append(message)
            self.record_error(message, source="pipeline", job_id=job_id)
            # A single page can fail while the job keeps going. Closing the
            # SSE stream here froze the UI on «Выполняется».
            event_type = "warning"
        else:
            event_type = "stage_progress"
        job.progress = _project_progress(job, stage, message)
        if stage == "FETCH":
            match = re.search(r"https?://\S+", message)
            if match:
                job.current_url = match.group(0).rstrip(".,;")
        job.extra["activity"] = message
        media_match = re.search(r"(\d+)\s*/\s*(\d+)\s+images", message or "")
        if stage == "MEDIA" and media_match:
            job.extra["media_progress"] = f"{media_match.group(1)}/{media_match.group(2)}"
        elif stage != "MEDIA":
            job.extra.pop("media_progress", None)
        if stage == "VISION":
            job.extra["vision_status"] = message
        elif stage != "VISION":
            job.extra.pop("vision_status", None)
        self.store.save(job)
        self._emit(job, event_type, stage=stage, message=message, level=level)

    def _emit(
        self,
        job: Job,
        event_type: str,
        *,
        stage: str | None = None,
        message: str = "",
        level: str = "info",
        progress: float | None = None,
    ) -> None:
        event = ProgressEvent(
            type=event_type,
            job_id=job.id,
            stage=stage or job.current_stage,
            progress=progress if progress is not None else job.progress,
            message=message,
            url=job.current_url,
            level=level,
        )
        self.events.publish(event)


def _project_progress(job: Job, stage: str, message: str) -> float:
    """Percent of the whole job (all pages × enabled stages), never going backwards."""
    stages = stages_for_options(job.options)
    total_pages = max(len(job.urls), 1)
    completed = int(job.extra.get("pages_completed") or 0)
    if stage == "DONE" and _is_page_done_message(message):
        completed += 1
        job.extra["pages_completed"] = completed
        fraction = 1.0
    elif stage in stages:
        idx = stages.index(stage)
        fraction = (idx + 1) / len(stages)
        intra = _intra_stage_fraction(stage, message)
        if intra is not None:
            fraction = (idx + intra) / len(stages)
    else:
        fraction = 0.0
    if stage == "DONE":
        value = 100.0 * completed / total_pages
    else:
        value = 100.0 * (completed + fraction) / total_pages
    return min(99.0, max(job.progress, value))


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


def _collect_job_warnings(job: Job) -> list[str]:
    warnings: list[str] = list(job.warnings)
    for page in job.pages:
        for item in page.warnings:
            if item not in warnings:
                warnings.append(item)
    return warnings


def _try_import(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def _vision_ready(config: AppConfig) -> bool:
    if config.vision.model_path and Path(config.vision.model_path).expanduser().is_file():
        return True
    if os.environ.get("AI_SCRAPER_VLM_MODEL"):
        return True
    return _try_import("transformers")


def _dep(name: str, ready: bool, missing: str) -> dict[str, str]:
    if ready:
        return {"name": name, "status": "ready", "detail": "Готово"}
    return {"name": name, "status": "missing", "detail": missing}
