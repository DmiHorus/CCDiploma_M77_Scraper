"""UX scenarios from the modernisation plan, phase A (S3–S7, S9–S10)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from ai_web_scraper.application.dto import JobOptions, JobStatus, output_root
from ai_web_scraper.web.app import create_app, format_size
from tests.web.helpers import fake_scrape, make_service, write_lesson

URLS = ["https://example.com/lesson-1", "https://example.com/lesson-2", "https://example.com/lesson-3"]


def _job(service, tmp_path: Path, name: str = "UX"):
    return service.create_job(URLS, str(tmp_path / "out"), options=JobOptions(project_name=name))


def test_progress_card_shows_page_counter_and_eta(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = _job(service, tmp_path)
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC) - timedelta(seconds=300)
        job.extra["pages_completed"] = 1
        service.store.save(job)
        write_lesson(output_root(job), slug="01-intro")  # page 1 is really on disk
        with TestClient(app) as client:
            html = client.get(f"/jobs/{job.id}/partials/progress").text
        assert "data-page-counter" in html
        assert "Страница 2 из 3" in html
        assert "осталось примерно" in html
    finally:
        service.shutdown()


def test_pending_job_explains_queue(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = _job(service, tmp_path)
        with TestClient(app) as client:
            assert "data-queued-note" in client.get(f"/jobs/{job.id}/partials/progress").text
            service.runner.running = "another-job"
            html = client.get(f"/jobs/{job.id}/partials/progress").text
        assert "сейчас выполняется другая задача" in html
    finally:
        service.runner.running = None
        service.shutdown()


def test_stopped_job_offers_saved_pages_and_resume(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = _job(service, tmp_path)
        write_lesson(output_root(job), slug="01-intro")
        job.status = JobStatus.FAILED
        job.errors.append("Страница 2/3: timeout")
        service.store.save(job)
        with TestClient(app) as client:
            html = client.get(f"/jobs/{job.id}").text
            assert "data-stopped-summary" in html
            assert "Готово 1 из 3" in html
            assert "ошибок: 1" in html
            assert "Повторить оставшиеся" in html
            assert f"/jobs/{job.id}?view=result" in html
            saved = client.get(f"/jobs/{job.id}", params={"view": "result"})
            assert saved.status_code == 200
            assert "data-workspace" in saved.text
            assert "Показаны сохранённые страницы" in saved.text
    finally:
        service.shutdown()


def test_cancelled_job_links_back_to_setup(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = _job(service, tmp_path)
        job.status = JobStatus.CANCELLED
        service.store.save(job)
        with TestClient(app) as client:
            html = client.get(f"/jobs/{job.id}").text
        assert "Обработка отменена" in html
        assert "Изменить и повторить" in html
        assert "Открыть готовые страницы" not in html
        assert "Повторить оставшиеся" not in html
    finally:
        service.shutdown()


def test_view_result_is_ignored_for_running_job(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = _job(service, tmp_path)
        job.status = JobStatus.RUNNING
        service.store.save(job)
        with TestClient(app) as client:
            html = client.get(f"/jobs/{job.id}", params={"view": "result"}).text
        assert "data-job-page" in html
    finally:
        service.shutdown()


def test_saved_site_password_is_not_rendered(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        service.create_job(
            [URLS[0]],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Secret"),
            credentials=__import__(
                "ai_web_scraper.acquisition.auth", fromlist=["Credentials"]
            ).Credentials(username="alice", password="hunter2-secret"),
        )
        with TestClient(app) as client:
            html = client.get("/").text
        assert "hunter2-secret" not in html
        assert "alice" in html
        assert "сохранён в .env" in html
    finally:
        service.shutdown()


def test_settings_show_human_readable_cache_size(tmp_path: Path) -> None:
    assert format_size(0) == "0 Б"
    assert format_size(1536) == "1.5 КБ"
    assert format_size(5 * 1024**3) == "5.0 ГБ"
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            html = client.get("/settings").text
        assert "байт" not in html
        assert "Размер кэша" in html
    finally:
        service.shutdown()


def test_navigation_and_a11y_markup(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = _job(service, tmp_path, name="Nav")
        job.status = JobStatus.COMPLETED
        service.store.save(job)
        write_lesson(output_root(job), slug="01-intro")
        with TestClient(app) as client:
            home = client.get("/").text
            assert ">Новый проект</a>" in home
            assert 'id="form-error" role="alert"' in home
            assert "— Завершено" in home  # sidebar status is text, not just colour
            body = client.get(f"/jobs/{job.id}/partials/workspace").text
        assert 'tabindex="0"' in body and 'tabindex="-1"' in body
    finally:
        service.shutdown()


def test_ui_works_offline(tmp_path: Path) -> None:
    """Phase B: no page pulls CSS, fonts or scripts from another host."""
    import re

    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = _job(service, tmp_path, name="Offline")
        with TestClient(app) as client:
            pages = [client.get(path).text for path in ("/", "/settings", "/journal", f"/jobs/{job.id}")]
            for html in pages:
                external = re.findall(r'(?:src|href)="(https?://[^"]+)"', html)
                assert external == [], external
                assert "cdn.tailwindcss.com" not in html
                assert "fonts.googleapis.com" not in html
            tailwind = client.get("/static/css/tailwind.css")
            assert tailwind.status_code == 200 and "text/css" in tailwind.headers["content-type"]
            assert len(tailwind.text) > 5000
            fonts_css = client.get("/static/css/fonts.css")
            assert fonts_css.status_code == 200
            assert "https://" not in fonts_css.text
            font_urls = re.findall(r"url\((/static/fonts/[^)]+)\)", fonts_css.text)
            assert font_urls
            for url in set(font_urls):
                response = client.get(url)
                assert response.status_code == 200, url
                assert response.content[:4] == b"wOF2"
            app_css = client.get("/static/css/app.css").text
            assert "@import" not in app_css and "https://" not in app_css
    finally:
        service.shutdown()


def test_settings_has_chime_toggle(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            html = client.get("/settings").text
        assert 'id="chime-enabled"' in html
        assert "Звуковой сигнал" in html
    finally:
        service.shutdown()
