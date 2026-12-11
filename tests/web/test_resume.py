from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from ai_web_scraper.application.dto import Job, JobOptions, JobStatus
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.resume import INTERRUPT_MESSAGE
from ai_web_scraper.application.service import ApplicationService
from ai_web_scraper.config import AppConfig
from ai_web_scraper.web.app import create_app
from tests.web.helpers import fake_scrape, make_service, wait_job, write_lesson


def test_recover_orphans_marks_crashed_jobs_interrupted(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "cache" / "jobs.sqlite")
    job = Job(
        id="deadjob12ab",
        created_at=datetime.now(UTC),
        urls=["https://example.com/lesson-1", "https://example.com/images"],
        output_path=str(tmp_path / "out" / "course"),
        options=JobOptions(project_name="Course"),
        title="Course",
        status=JobStatus.RUNNING,
    )
    store.save(job)
    write_lesson(Path(job.output_path), slug="01-intro")
    json_path = Path(job.output_path) / "JSON" / "01-intro.json"
    json_path.write_text(
        json_path.read_text(encoding="utf-8").replace(
            "https://example.com/lesson-1",
            "https://example.com/lesson-1",
        ),
        encoding="utf-8",
    )

    service = make_service(tmp_path, fake_scrape)
    service.store = store
    try:
        recovered = service.recover_orphaned_jobs(auto_resume=False)
        assert len(recovered) == 1
        stored = service.require_job(job.id)
        assert stored.status == JobStatus.INTERRUPTED
        assert INTERRUPT_MESSAGE in stored.errors
        assert service.remaining_urls(stored) == ["https://example.com/images"]
    finally:
        service.shutdown()


def test_recover_does_not_touch_jobs_owned_by_this_process(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/lesson-1"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Live"),
        )
        recovered = service.recover_orphaned_jobs(auto_resume=True)
        assert recovered == []
        assert service.require_job(job.id).status == JobStatus.PENDING
    finally:
        service.shutdown()


def test_resume_job_reruns_from_disk_and_completes(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/lesson-1"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Resume Me"),
        )
        job.status = JobStatus.INTERRUPTED
        job.errors.append(INTERRUPT_MESSAGE)
        service.store.save(job)
        service.resume_job(job.id)
        finished = wait_job(service, job.id)
        assert finished.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
        assert INTERRUPT_MESSAGE not in finished.errors
    finally:
        service.shutdown()


def test_resume_api_and_home_banner(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = Job(
            id="bannerjob0001",
            created_at=datetime.now(UTC),
            urls=["https://example.com/lesson-1", "https://example.com/images"],
            output_path=str(tmp_path / "out" / "banner"),
            options=JobOptions(project_name="Banner"),
            title="Banner",
            status=JobStatus.INTERRUPTED,
            errors=[INTERRUPT_MESSAGE],
        )
        service.store.save(job)
        write_lesson(Path(job.output_path), slug="01-intro")
        with TestClient(app) as client:
            home = client.get("/")
            assert home.status_code == 200
            assert "Есть незавершённая обработка" in home.text
            assert "/jobs/bannerjob0001" in home.text
            page = client.get("/jobs/bannerjob0001")
            assert page.status_code == 200
            assert "Обработка прервалась" in page.text
            assert "resume-form" in page.text
            response = client.post("/api/jobs/bannerjob0001/resume")
            assert response.status_code == 200
            finished = wait_job(service, job.id)
            assert finished.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
    finally:
        service.shutdown()


def test_lifespan_recovers_running_job_from_previous_process(tmp_path: Path) -> None:
    config = AppConfig()
    config.cache.directory = str(tmp_path / "cache")
    store = JobStore(tmp_path / "cache" / "jobs.sqlite")
    job = Job(
        id="orphanjob001",
        created_at=datetime.now(UTC),
        urls=["https://example.com/lesson-1"],
        output_path=str(tmp_path / "out" / "orphan"),
        options=JobOptions(project_name="Orphan"),
        title="Orphan",
        status=JobStatus.RUNNING,
    )
    store.save(job)
    service = ApplicationService(
        config,
        store=store,
        scrape_fn=fake_scrape,
        env_path=tmp_path / ".env",
    )
    app = create_app(config=config, service=service)
    try:
        with TestClient(app):
            finished = wait_job(service, job.id)
            assert finished.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
    finally:
        service.shutdown()
