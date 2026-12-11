from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_web_scraper.application.dto import JobStatus
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.service import ApplicationService
from ai_web_scraper.config import AppConfig
from ai_web_scraper.pipeline import scrape_urls
from ai_web_scraper.web.app import create_app
from tests.conftest import read_fixture
from tests.web.helpers import wait_job


def _png() -> bytes:
    from tests.web.helpers import png_bytes

    return png_bytes()


@pytest.fixture
def mocked_http(monkeypatch: pytest.MonkeyPatch) -> None:
    html = read_fixture("static_article.html")
    image_html = read_fixture("images.html")
    diagram = _png()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("diagram.png"):
            return httpx.Response(200, content=diagram, headers={"content-type": "image/png"})
        if path.endswith("photo.jpg"):
            return httpx.Response(200, content=diagram, headers={"content-type": "image/jpeg"})
        if path.endswith("missing.png"):
            return httpx.Response(404, text="nope")
        if "images" in path:
            return httpx.Response(200, text=image_html, headers={"content-type": "text/html"})
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", FakeClient)


def test_e2e_local_fixture_through_ui(tmp_path: Path, mocked_http: None) -> None:
    config = AppConfig()
    config.fetch.browser = "never"
    config.ocr.enabled = "off"
    config.vision.enabled = "off"
    config.cache.directory = str(tmp_path / "cache")
    config.output.css_template = str(Path("templates/default.css").resolve())
    service = ApplicationService(
        config,
        store=JobStore(tmp_path / "cache" / "jobs.sqlite"),
        scrape_fn=scrape_urls,
    )
    app = create_app(config=config, service=service)
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/jobs",
                json={
                    "urls": ["https://example.com/lesson-1", "https://example.com/images"],
                    "output_path": str(tmp_path / "course"),
                    "options": {
                        "browser": "never",
                        "ocr": "off",
                        "vision": "off",
                        "language": "en",
                        "project_name": "Test Course",
                    },
                },
            )
            assert created.status_code == 200, created.text
            job_id = created.json()["job_id"]
            job = wait_job(service, job_id, timeout=60)
            assert job.status in {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}, job.errors
            root = tmp_path / "course" / "test-course"
            lessons = list((root / "MD").glob("*.md"))
            assert any(path.stem != "index" for path in lessons)
            assert any((root / "PDF" / f"{path.stem}.pdf").is_file() for path in lessons if path.stem != "index")
            workspace = client.get(f"/jobs/{job_id}")
            assert workspace.status_code == 200
            assert "Обработка завершена" in workspace.text
            preview = client.get(f"/jobs/{job_id}/partials/workspace")
            assert preview.status_code == 200
            assert "HTTP caching" in preview.text or "Images lesson" in preview.text
            docs = client.get(f"/api/jobs/{job_id}/documents").json()["documents"]
            image_doc = next((item for item in docs if item.get("image_count")), docs[0])
            inspector = client.get(
                f"/jobs/{job_id}/partials/workspace",
                params={"document_id": image_doc["id"]},
            )
            assert inspector.status_code == 200
            assert "Инспектор" in inspector.text
            events = [event.type for event in service.events.history(job_id)]
            assert "job_started" in events
            assert "job_completed" in events
    finally:
        service.shutdown()
