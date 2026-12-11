from __future__ import annotations

from pathlib import Path

from ai_web_scraper.acquisition.auth import Credentials
from ai_web_scraper.application.dto import JobOptions
from ai_web_scraper.application.site_env import (
    PASSWORD_KEY,
    USERNAME_KEY,
    load_site_credentials,
    save_site_credentials,
)
from tests.web.helpers import fake_scrape, make_service


def test_save_and_load_site_credentials(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("EXISTING=keep\n", encoding="utf-8")
    save_site_credentials("bob", "s3cret", path)
    loaded = load_site_credentials(path)
    assert loaded == Credentials(username="bob", password="s3cret")
    text = path.read_text(encoding="utf-8")
    assert "EXISTING=keep" in text
    assert f"{USERNAME_KEY}=bob" in text
    assert f"{PASSWORD_KEY}=s3cret" in text


def test_create_job_writes_credentials_to_env(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        service.create_job(
            ["https://example.com/lesson"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Course"),
            credentials=Credentials(username="alice", password="hunter2"),
        )
        loaded = load_site_credentials(tmp_path / ".env")
        assert loaded == Credentials(username="alice", password="hunter2")
    finally:
        service.shutdown()


def test_create_job_reuses_env_credentials_when_form_is_empty(tmp_path: Path) -> None:
    save_site_credentials("alice", "hunter2", tmp_path / ".env")
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/lesson"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Course"),
        )
        assert service.runner.preset_credentials[job.id] == Credentials(username="alice", password="hunter2")
    finally:
        service.shutdown()
