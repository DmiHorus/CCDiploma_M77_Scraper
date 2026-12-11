from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from ai_web_scraper.acquisition.auth import Credentials, LoginContext
from ai_web_scraper.application.dto import ACTIVE_STATUSES, Job, JobOptions, JobStatus, ProgressEvent
from ai_web_scraper.application.events import EventHub
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.journal import ErrorJournal
from ai_web_scraper.application.progress import project_progress
from ai_web_scraper.application.resume import (
    INTERRUPT_MESSAGE,
    completed_for_job,
)
from ai_web_scraper.application.resume import remaining_urls as remaining_job_urls
from ai_web_scraper.application.results import collect_job_warnings, collect_pages
from ai_web_scraper.config import AppConfig
from ai_web_scraper.exceptions import ScraperError
from ai_web_scraper.log import NO_INFO, EventKind, Stage, StageInfo, progress_hook

ScrapeFn = Callable[..., Awaitable[list[Path]]]


class _RunnerCredentialProvider:
    """Bridges the pipeline's login pre-flight to the web UI.

    Pauses the job (status -> AWAITING_CREDENTIALS, an SSE event is emitted
    so the job page can show a login form) and blocks until either
    POST /jobs/{id}/credentials resolves it or the job is cancelled — the
    existing Cancel button doubles as "decline the login".
    """

    def __init__(
        self,
        runner: "JobRunner",
        job_id: str,
        cancel_event: threading.Event,
        preset: Credentials | None = None,
    ) -> None:
        self._runner = runner
        self._job_id = job_id
        self._cancel_event = cancel_event
        self.preset = preset

    async def request(self, context: LoginContext) -> Credentials | None:
        runner = self._runner
        preset = runner.preset_credentials.get(self._job_id)
        if preset is not None:
            return preset
        job = runner.require_job(self._job_id)
        job.status = JobStatus.AWAITING_CREDENTIALS
        job.extra["login_url"] = context.url
        runner.store.save(job)
        runner.emit(job, "credentials_required", message=f"Требуется вход: {context.url}")
        wait_event = threading.Event()
        box: dict[str, Credentials] = {}
        runner.credential_waits[self._job_id] = (wait_event, box)
        try:
            while not wait_event.is_set():
                if self._cancel_event.is_set():
                    return None
                await asyncio.to_thread(wait_event.wait, 0.5)
            credentials = box.get("credentials")
            if credentials is not None:
                job = runner.require_job(self._job_id)
                job.status = JobStatus.RUNNING
                runner.store.save(job)
                runner.emit(job, "stage_progress", message="Данные для входа получены; продолжаем.")
            return credentials
        finally:
            runner.credential_waits.pop(self._job_id, None)


class JobRunner:
    """Runs jobs one at a time on a worker thread and reports their progress.

    Owns the run-time state: cancel flags, credential hand-off, the worker
    pool and the SSE event hub wiring.
    """

    def __init__(
        self,
        *,
        store: JobStore,
        events: EventHub,
        journal: ErrorJournal,
        scrape_fn: ScrapeFn,
        apply_options: Callable[[JobOptions], AppConfig],
        open_project: Callable[..., dict],
    ) -> None:
        self.store = store
        self.events = events
        self.journal = journal
        self.scrape_fn = scrape_fn
        self._apply_options = apply_options
        self._open_project = open_project
        self.cancels: dict[str, threading.Event] = {}
        self.credential_waits: dict[str, tuple[threading.Event, dict[str, Credentials]]] = {}
        self.preset_credentials: dict[str, Credentials] = {}
        self.lock = threading.Lock()
        self.running: str | None = None
        self.accepting = True
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-scraper-job")

    def record_error(
        self,
        message: str,
        *,
        source: str = "app",
        job_id: str | None = None,
        path: str | None = None,
        detail: str | None = None,
    ) -> dict:
        return self.journal.record(message, source=source, job_id=job_id, path=path, detail=detail)

    def register(self, job_id: str) -> None:
        """Create the cancel flag for a freshly created job."""
        self.cancels[job_id] = threading.Event()

    def start_job(self, job_id: str) -> Job:
        job = self.require_job(job_id)
        if job.status != JobStatus.PENDING:
            return job
        self.cancels.setdefault(job_id, threading.Event())
        self.pool.submit(self._run_job_thread, job_id)
        return job

    def resume_job(self, job_id: str) -> Job:
        job = self.require_job(job_id)
        if job.status not in {JobStatus.INTERRUPTED, JobStatus.FAILED}:
            raise ScraperError("Продолжить можно только оборванную или завершившуюся с ошибкой задачу.")
        if not self.accepting:
            raise ScraperError("Сервер завершает работу; новые задачи не принимаются.")
        leftover = remaining_job_urls(job)
        if not leftover:
            job.pages = collect_pages(job)
            job.warnings = collect_job_warnings(job)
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
        self.cancels[job.id] = threading.Event()
        self.store.save(job)
        self._open_project((job.options.project_name or job.title or "").strip(), job_id=job.id, output_path=job.output_path)
        self.pool.submit(self._run_job_thread, job.id)
        return job

    def recover_orphaned_jobs(self, *, auto_resume: bool = True) -> list[Job]:
        """Mark jobs left RUNNING after a process crash so they can continue."""
        recovered: list[Job] = []
        live = self.running
        owned = set(self.cancels)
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
        if auto_resume and recovered and self.running is None and self.accepting:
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

    def require_job(self, job_id: str) -> Job:
        job = self.store.get(job_id)
        if job is None:
            raise ScraperError(f"Задача не найдена: {job_id}")
        return job

    def cancel(self, job_id: str) -> Job:
        job = self.require_job(job_id)
        event = self.cancels.get(job_id)
        if event is not None:
            event.set()
        if job.status in ACTIVE_STATUSES or job.status == JobStatus.INTERRUPTED:
            job.status = JobStatus.CANCELLED
            job.finished_at = datetime.now(UTC)
            self.store.save(job)
            self.emit(job, "job_cancelled", message="Задача отменена")
        return job

    def submit_credentials(self, job_id: str, username: str, password: str) -> None:
        pending = self.credential_waits.get(job_id)
        if pending is None:
            raise ScraperError("Нет ожидающего запроса на вход для этой задачи.")
        wait_event, box = pending
        box["credentials"] = Credentials(username=username, password=password)
        wait_event.set()

    def shutdown(self) -> None:
        self.accepting = False
        for job_id, event in list(self.cancels.items()):
            event.set()
            job = self.store.get(job_id)
            if job and job.status in ACTIVE_STATUSES:
                job.status = JobStatus.CANCELLED
                job.finished_at = datetime.now(UTC)
                self.store.save(job)
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.store.close()

    def _run_job_thread(self, job_id: str) -> None:
        with self.lock:
            self.running = job_id
        try:
            asyncio.run(self._execute(job_id))
        finally:
            with self.lock:
                if self.running == job_id:
                    self.running = None

    async def _execute(self, job_id: str) -> None:
        job = self.require_job(job_id)
        cancel = self.cancels.setdefault(job_id, threading.Event())
        if cancel.is_set():
            job.status = JobStatus.CANCELLED
            job.finished_at = datetime.now(UTC)
            self.store.save(job)
            self.preset_credentials.pop(job_id, None)
            return
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        job.current_stage = "FETCH"
        job.extra["pages_completed"] = 0
        self.store.save(job)
        self.emit(job, "job_started", message="Job started")
        token = progress_hook.set(
            lambda stage, level, message, info: self.on_stage(job_id, stage, level, message, info)
        )
        try:
            config = self._apply_options(job.options)
            dest = Path(job.output_path)
            dest.mkdir(parents=True, exist_ok=True)
            provider = _RunnerCredentialProvider(
                self, job_id, cancel, preset=self.preset_credentials.get(job_id)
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
                job.pages = collect_pages(job)
                job.warnings = collect_job_warnings(job)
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
            self.emit(job, event_type, message=job.status.value, progress=100)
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
            self.emit(job, "job_failed", message=str(exc), level="error")
        finally:
            progress_hook.reset(token)
            self.events.close(job_id)
            self.preset_credentials.pop(job_id, None)

    def on_stage(
        self, job_id: str, stage: str, level: str, message: str, info: StageInfo = NO_INFO
    ) -> None:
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
        job.progress = project_progress(job, stage, info)
        if info.url:
            job.current_url = info.url
        job.extra["activity"] = message
        if stage == Stage.MEDIA and info.kind is EventKind.MEDIA_COUNT:
            job.extra["media_progress"] = f"{info.done}/{info.total}"
        elif stage != Stage.MEDIA:
            job.extra.pop("media_progress", None)
        if stage == Stage.VISION:
            job.extra["vision_status"] = message
        else:
            job.extra.pop("vision_status", None)
        self.store.save(job)
        self.emit(job, event_type, stage=stage, message=message, level=level)

    def emit(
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
