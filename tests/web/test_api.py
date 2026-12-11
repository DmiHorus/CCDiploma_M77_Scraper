from __future__ import annotations

import importlib
from pathlib import Path

from fastapi.testclient import TestClient

from ai_web_scraper.application.dto import JobOptions, JobStatus
from ai_web_scraper.web.app import create_app
from tests.web.helpers import fail_scrape, fake_scrape, make_service, wait_job

# ai_web_scraper.api's __init__ re-exports the `router` APIRouter instance
# under the name "router", which shadows the `ai_web_scraper.api.router`
# *submodule* for any attribute-chain based access (`import a.b.c as x` and
# `getattr`/dotted-string monkeypatching both resolve attributes, so they
# find the re-exported instance instead). Pulling the module straight out
# of sys.modules via importlib is the only way to get the real submodule.
api_router_module = importlib.import_module("ai_web_scraper.api.router")


def test_create_get_and_completed_job(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/jobs",
                json={
                    "urls": ["https://example.com/lesson-1"],
                    "output_path": str(tmp_path / "out"),
                    "options": {"browser": "never", "ocr": "off", "vision": "off", "project_name": "Test Project"},
                },
            )
            assert response.status_code == 200
            job_id = response.json()["job_id"]
            got = client.get(f"/api/jobs/{job_id}")
            assert got.status_code == 200
            job = wait_job(service, job_id)
            assert job.status == JobStatus.COMPLETED_WITH_WARNINGS
            docs = client.get(f"/api/jobs/{job_id}/documents")
            assert docs.status_code == 200
            assert docs.json()["documents"]
            page_id = docs.json()["documents"][0]["id"]
            document = client.get(f"/api/jobs/{job_id}/documents/{page_id}")
            assert "HTTP caching" in document.json()["markdown"]
            asset = client.get(f"/api/jobs/{job_id}/assets/img-1")
            assert asset.status_code == 200
            assert asset.json()["ocr"]["engine"] == "PaddleOCR"
            file_ok = client.get(f"/api/jobs/{job_id}/files/MD/{page_id}.md")
            assert file_ok.status_code == 200
    finally:
        service.shutdown()


def test_create_job_does_not_persist_site_credentials(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/jobs",
                json={
                    "urls": ["https://example.com/lesson-1"],
                    "output_path": str(tmp_path / "out"),
                    "options": {"project_name": "Secret Course"},
                    "username": "site-user",
                    "password": "site-pass-not-in-history",
                },
            )
            assert response.status_code == 200
            job_id = response.json()["job_id"]
            got = client.get(f"/api/jobs/{job_id}")
            body = got.text
            assert "site-pass-not-in-history" not in body
            assert "site-user" not in body
            wait_job(service, job_id)
            stored = client.get(f"/api/jobs/{job_id}").text
            assert "site-pass-not-in-history" not in stored
    finally:
        service.shutdown()


def test_invalid_url_rejected(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            for url in ("file:///tmp/x.html", "ftp://example.com/a"):
                response = client.post(
                    "/api/jobs",
                    json={"urls": [url], "output_path": str(tmp_path / "out")},
                )
                assert response.status_code == 400
    finally:
        service.shutdown()


def test_cancel_job(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = service.create_job(
            ["https://example.com/x"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Test Project"),
        )
        with TestClient(app) as client:
            response = client.post(f"/api/jobs/{job.id}/cancel")
            assert response.status_code == 200
            assert response.json()["status"] == "CANCELLED"
    finally:
        service.shutdown()


def test_failed_job(tmp_path: Path) -> None:
    service = make_service(tmp_path, fail_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/jobs",
                json={
                    "urls": ["https://example.com/x"],
                    "output_path": str(tmp_path / "out"),
                    "options": {"project_name": "Test Project"},
                },
            )
            job_id = response.json()["job_id"]
            job = wait_job(service, job_id)
            assert job.status == JobStatus.FAILED
            payload = client.get(f"/api/jobs/{job_id}").json()
            assert payload["status"] == "FAILED"
    finally:
        service.shutdown()


def test_path_traversal_rejected(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/jobs",
                json={
                    "urls": ["https://example.com/lesson-1"],
                    "output_path": str(tmp_path / "out"),
                    "options": {"project_name": "Test Project"},
                },
            )
            job_id = response.json()["job_id"]
            wait_job(service, job_id)
            traversed = client.get(f"/api/jobs/{job_id}/files/../../../../etc/passwd")
            assert traversed.status_code in {400, 404}
            encoded = client.get(f"/api/jobs/{job_id}/files/%2e%2e/%2e%2e/etc/passwd")
            assert encoded.status_code in {400, 404}
    finally:
        service.shutdown()


def test_validate_url_and_config(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            assert client.get("/api/validate-url", params={"url": "https://example.com"}).status_code == 200
            assert client.get("/api/validate-url", params={"url": "file://x"}).status_code == 400
            cfg = client.get("/api/config")
            assert cfg.status_code == 200
            assert "dependencies" in cfg.json()
            saved = client.put("/api/config", json={"language": "en"})
            assert saved.status_code == 200
            cleared = client.post("/api/cache/clear")
            assert cleared.status_code == 200
    finally:
        service.shutdown()


def test_get_project_returns_urls_from_previous_jobs(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        service.create_job(
            ["https://example.com/one", "https://example.com/two"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Course A"),
        )
        service.create_job(
            ["https://example.com/two", "https://example.com/three"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Course A"),
        )
        with TestClient(app) as client:
            response = client.get("/api/projects", params={"name": "Course A"})
            assert response.status_code == 200
            body = response.json()
            assert body["urls"] == [
                "https://example.com/two",
                "https://example.com/three",
                "https://example.com/one",
            ]
            assert body["locked"] is False
            assert body["count"] == 3
            locked = client.post(
                "/api/projects/lock",
                json={
                    "name": "Course A",
                    "urls": [
                        "https://example.com/one",
                        "https://example.com/two",
                        "https://example.com/three",
                        "https://example.com/four",
                        "https://example.com/five",
                        "https://example.com/six",
                        "https://example.com/seven",
                    ],
                },
            )
            assert locked.status_code == 200
            assert locked.json()["locked"] is True
            assert locked.json()["count"] == 7
            duped = client.post(
                "/api/projects/lock",
                json={
                    "name": "Course A",
                    "urls": [
                        "https://example.com/one",
                        "https://example.com/two",
                        "https://example.com/one",
                    ],
                },
            )
            assert duped.status_code == 200
            assert duped.json()["count"] == 2
            assert duped.json()["duplicates_dropped"] == 1
            assert duped.json()["urls"] == [
                "https://example.com/one",
                "https://example.com/two",
            ]
            restored = client.post(
                "/api/projects/lock",
                json={
                    "name": "Course A",
                    "urls": [
                        "https://example.com/one",
                        "https://example.com/two",
                        "https://example.com/three",
                        "https://example.com/four",
                        "https://example.com/five",
                        "https://example.com/six",
                        "https://example.com/seven",
                    ],
                },
            )
            assert restored.status_code == 200
            assert restored.json()["count"] == 7
            again = client.get("/api/projects", params={"name": "Course A"})
            assert again.json()["count"] == 7
            appended = client.post(
                "/api/projects/append",
                json={
                    "name": "Course A",
                    "urls": [
                        "https://example.com/seven",
                        "https://example.com/eight",
                    ],
                },
            )
            assert appended.status_code == 200
            assert appended.json()["added"] == 1
            assert appended.json()["count"] == 8
            assert appended.json()["urls"][-1] == "https://example.com/eight"
            assert again.json()["urls"][-1] == "https://example.com/seven"
            missing = client.get("/api/projects", params={"name": "Unknown"})
            assert missing.status_code == 200
            assert missing.json()["urls"] == []
            assert client.get("/api/projects").status_code == 422
            listed = client.get("/api/projects/sidebar")
            assert listed.status_code == 200
            assert any(item["name"] == "Course A" for item in listed.json()["projects"])
            closed = client.post("/api/projects/close", json={"name": "Course A"})
            assert closed.status_code == 200
            assert closed.json()["closed"] == "Course A"
            gone = client.get("/api/projects/sidebar")
            assert gone.json()["projects"] == []
    finally:
        service.shutdown()


def test_pick_folder_returns_the_chosen_path(tmp_path: Path, monkeypatch) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    seen_initial_dir = {}

    def fake_dialog(initial_dir: str, **kwargs):
        seen_initial_dir["value"] = initial_dir
        return "/Users/bob/Downloads/course"

    monkeypatch.setattr(api_router_module, "open_folder_dialog", fake_dialog)
    try:
        with TestClient(app) as client:
            response = client.post("/api/pick-folder", json={"initial_dir": "/Users/bob"})
            assert response.status_code == 200
            assert response.json() == {"path": "/Users/bob/Downloads/course"}
            assert seen_initial_dir["value"] == "/Users/bob"
    finally:
        service.shutdown()


def test_pick_folder_falls_back_to_downloads_dir_when_no_initial_dir(tmp_path: Path, monkeypatch) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    seen_initial_dir = {}

    monkeypatch.setattr(api_router_module, "default_downloads_dir", lambda: "/marker/downloads")

    def fake_dialog(initial_dir: str, **kwargs):
        seen_initial_dir["value"] = initial_dir
        return None

    monkeypatch.setattr(api_router_module, "open_folder_dialog", fake_dialog)
    try:
        with TestClient(app) as client:
            response = client.post("/api/pick-folder", json={})
            assert response.status_code == 200
            assert response.json() == {"path": None}
            assert seen_initial_dir["value"] == "/marker/downloads"
    finally:
        service.shutdown()


def test_pick_folder_reports_a_dialog_failure(tmp_path: Path, monkeypatch) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)

    def fake_dialog(initial_dir: str, **kwargs):
        from ai_web_scraper.web.folder_dialog import FolderDialogError

        raise FolderDialogError("Диалог выбора папки завершился с ошибкой: нет дисплея")

    monkeypatch.setattr(api_router_module, "open_folder_dialog", fake_dialog)
    try:
        with TestClient(app) as client:
            response = client.post("/api/pick-folder", json={"initial_dir": "/tmp"})
            assert response.status_code == 500
            assert "нет дисплея" in response.json()["detail"]
    finally:
        service.shutdown()
