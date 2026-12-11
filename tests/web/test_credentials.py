from __future__ import annotations

import time
from pathlib import Path

import pytest

from ai_web_scraper.acquisition.auth import AuthenticationRequiredError, Credentials, LoginContext, LoginFormInfo
from ai_web_scraper.application.dto import JobOptions, JobStatus
from ai_web_scraper.exceptions import ScraperError
from tests.web.helpers import make_service, wait_job, write_lesson


async def auth_gated_scrape(urls, config, dest, language="auto", cancel_event=None, credential_provider=None, job_id=None, **kwargs):
    context = LoginContext(
        url=urls[0],
        form=LoginFormInfo(action="/login", username_field="email", password_field="password"),
        job_id=job_id,
    )
    credentials = await credential_provider.request(context)
    if credentials is None:
        raise AuthenticationRequiredError(f"Login required at {urls[0]}, but no credentials were provided.")
    dest.mkdir(parents=True, exist_ok=True)
    return [write_lesson(Path(dest))]


def _wait_for_status(service, job_id: str, status: JobStatus, timeout: float = 5) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if service.require_job(job_id).status == status:
            return
        time.sleep(0.05)
    raise TimeoutError(f"job {job_id} never reached {status}")


def test_job_pauses_and_resumes_after_credentials_are_submitted(tmp_path: Path) -> None:
    service = make_service(tmp_path, auth_gated_scrape)
    try:
        job = service.create_job(
            ["https://university.zerocoder.ru/lesson"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Test Project"),
        )
        service.start_job(job.id)

        _wait_for_status(service, job.id, JobStatus.AWAITING_CREDENTIALS)
        paused = service.require_job(job.id)
        assert paused.extra.get("login_url") == "https://university.zerocoder.ru/lesson"
        assert any(event.type == "credentials_required" for event in service.events.history(job.id))

        service.submit_credentials(job.id, "bob", "secret")
        job = wait_job(service, job.id)

        assert job.status == JobStatus.COMPLETED
        assert job.pages
    finally:
        service.shutdown()


def test_preset_credentials_skip_the_login_pause(tmp_path: Path) -> None:
    seen: dict[str, Credentials] = {}

    async def scrape_that_records_credentials(
        urls, config, dest, language="auto", cancel_event=None, credential_provider=None, job_id=None, **kwargs
    ):
        context = LoginContext(
            url=urls[0],
            form=LoginFormInfo(action="/login", username_field="email", password_field="password"),
            job_id=job_id,
        )
        credentials = await credential_provider.request(context)
        seen["value"] = credentials
        dest.mkdir(parents=True, exist_ok=True)
        return [write_lesson(Path(dest))]

    service = make_service(tmp_path, scrape_that_records_credentials)
    try:
        job = service.create_job(
            ["https://university.zerocoder.ru/lesson"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Test Project"),
            credentials=Credentials(username="bob", password="secret"),
        )
        service.start_job(job.id)
        job = wait_job(service, job.id)
        assert job.status == JobStatus.COMPLETED
        assert seen["value"] == Credentials(username="bob", password="secret")
        assert job.id not in service.runner.preset_credentials
        dumped = job.model_dump_json()
        assert "secret" not in dumped
        assert "bob" not in dumped
    finally:
        service.shutdown()


def test_cancel_while_awaiting_credentials_stops_the_job(tmp_path: Path) -> None:
    service = make_service(tmp_path, auth_gated_scrape)
    try:
        out_dir = tmp_path / "out"
        job = service.create_job(
            ["https://university.zerocoder.ru/lesson"],
            str(out_dir),
            options=JobOptions(project_name="Test Project"),
        )
        service.start_job(job.id)

        _wait_for_status(service, job.id, JobStatus.AWAITING_CREDENTIALS)
        service.cancel(job.id)
        job = wait_job(service, job.id)

        assert job.status == JobStatus.CANCELLED
        assert not job.pages
        # the "main process" (writing lesson output) must never have run
        assert not out_dir.exists() or not any(out_dir.rglob("document.md"))
    finally:
        service.shutdown()


def test_submit_credentials_without_pending_request_raises(tmp_path: Path) -> None:
    from tests.web.helpers import fake_scrape

    service = make_service(tmp_path, fake_scrape)
    try:
        with pytest.raises(ScraperError):
            service.submit_credentials("no-such-job", "bob", "secret")
    finally:
        service.shutdown()
