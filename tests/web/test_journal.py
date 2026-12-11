from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from ai_web_scraper.application.journal import ErrorJournal
from ai_web_scraper.web.app import create_app
from tests.web.helpers import fail_scrape, fake_scrape, make_service, wait_job


def test_error_journal_persists_and_lists(tmp_path: Path) -> None:
    journal = ErrorJournal(tmp_path / "error-journal.jsonl")
    journal.record("boom", source="job", job_id="abc", detail="traceback")
    journal.record("second", source="ui")
    entries = journal.list_entries()
    assert entries[0]["message"] == "second"
    assert entries[1]["message"] == "boom"
    assert entries[1]["job_id"] == "abc"


def test_journal_api_and_page(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            posted = client.post(
                "/api/journal",
                json={"message": "Клиентская ошибка", "source": "ui", "path": "/"},
            )
            assert posted.status_code == 200
            listed = client.get("/api/journal")
            assert listed.status_code == 200
            messages = [item["message"] for item in listed.json()["entries"]]
            assert "Клиентская ошибка" in messages
            page = client.get("/journal")
            assert page.status_code == 200
            assert "Журнал ошибок" in page.text
            assert "Клиентская ошибка" in page.text
            assert "Назад" in page.text
    finally:
        service.shutdown()


def test_failed_job_is_written_to_journal(tmp_path: Path) -> None:
    service = make_service(tmp_path, fail_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/jobs",
                json={
                    "urls": ["https://example.com/x"],
                    "output_path": str(tmp_path / "out"),
                    "options": {"project_name": "Fail"},
                },
            )
            job_id = created.json()["job_id"]
            wait_job(service, job_id)
            entries = client.get("/api/journal").json()["entries"]
            assert any("fetch failed" in item["message"] or item.get("job_id") == job_id for item in entries)
    finally:
        service.shutdown()


def test_invalid_url_is_written_to_journal(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/jobs",
                json={"urls": ["ftp://example.com/a"], "output_path": str(tmp_path / "out")},
            )
            assert response.status_code == 400
            entries = client.get("/api/journal").json()["entries"]
            assert entries
            assert any("HTTP 400" in item["message"] or "ftp" in item["message"] for item in entries)
    finally:
        service.shutdown()
