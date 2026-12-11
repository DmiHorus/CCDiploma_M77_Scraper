from __future__ import annotations

from pathlib import Path

from ai_web_scraper.application.dto import JobOptions, JobStatus
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.service import ApplicationService, stages_for_options
from ai_web_scraper.log import EventKind, StageInfo

PAGE_DONE = StageInfo(EventKind.PAGE_DONE)


def media(done: int, total: int) -> StageInfo:
    return StageInfo(EventKind.MEDIA_COUNT, done, total)
from ai_web_scraper.config import AppConfig
from ai_web_scraper.exceptions import ScraperError
from tests.conftest import FIXTURES
from tests.web.helpers import fail_scrape, fake_scrape, make_service, slow_scrape, wait_job


def test_rejects_non_http_urls(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        for url in ("file:///tmp/x.html", "ftp://example.com/a", "javascript:alert(1)", "data:text/html,hi"):
            try:
                service.create_job([url], str(tmp_path / "out"))
                raise AssertionError(f"expected rejection for {url}")
            except ScraperError:
                pass
    finally:
        service.shutdown()


def test_project_name_is_required(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        for options in (None, JobOptions(), JobOptions(project_name=""), JobOptions(project_name="   ")):
            try:
                service.create_job(["https://example.com/lesson-1"], str(tmp_path / "out"), options=options)
                raise AssertionError("expected rejection for a missing project name")
            except ScraperError:
                pass
    finally:
        service.shutdown()


def test_job_title_is_the_project_name_never_a_url(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/some-lesson-url"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="My Course"),
        )
        assert job.title == "My Course"
        assert "http" not in job.title
        assert str(Path(tmp_path / "out" / "my-course")) == job.output_path
    finally:
        service.shutdown()


def test_job_title_survives_completion_for_a_single_url_job(tmp_path: Path) -> None:
    # Regression test: completing a single-URL job used to overwrite
    # job.title with the scraped page's own title (e.g. "Example Domain"),
    # silently discarding the project name the user was required to set.
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/lesson-1"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="My Course"),
        )
        service.start_job(job.id)
        job = wait_job(service, job.id)
        assert job.title == "My Course"
    finally:
        service.shutdown()


def test_recent_project_names_deduplicates_most_recent_first(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        service.create_job(["https://example.com/a"], str(tmp_path / "out"), options=JobOptions(project_name="Alpha"))
        service.create_job(["https://example.com/b"], str(tmp_path / "out"), options=JobOptions(project_name="Beta"))
        service.create_job(["https://example.com/c"], str(tmp_path / "out"), options=JobOptions(project_name="Alpha"))
        names = service.recent_project_names()
        assert names[0] == "Alpha"
        assert "Beta" in names
        assert names.count("Alpha") == 1
        assert service.urls_for_project("Alpha") == ["https://example.com/c", "https://example.com/a"]
        assert service.urls_for_project("Beta") == ["https://example.com/b"]
        assert service.urls_for_project("Missing") == []
        locked = service.lock_project_pages(
            "Alpha",
            [
                "https://example.com/a",
                "https://example.com/c",
                "https://example.com/d",
                "https://example.com/c",
            ],
        )
        assert locked["locked"] is True
        assert locked["count"] == 3
        assert locked["duplicates_dropped"] == 1
        assert service.urls_for_project("Alpha") == [
            "https://example.com/a",
            "https://example.com/c",
            "https://example.com/d",
        ]
        appended = service.append_project_pages(
            "Alpha",
            ["https://example.com/d", "https://example.com/e"],
        )
        assert appended["added"] == 1
        assert appended["count"] == 4
        assert service.urls_for_project("Alpha")[-1] == "https://example.com/e"
        job = service.create_job(
            ["https://example.com/f"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Alpha"),
        )
        assert job.urls == [
            "https://example.com/a",
            "https://example.com/c",
            "https://example.com/d",
            "https://example.com/e",
            "https://example.com/f",
        ]
    finally:
        service.shutdown()


def test_whole_project_progress_does_not_reset_on_later_pages(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/a", "https://example.com/b"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Two Pages", save_pdf=False, ocr="off", vision="off"),
        )
        stages = stages_for_options(job.options)
        assert "PDF" not in stages
        service.runner.on_stage(job.id, "FETCH", "info", "Загрузка", StageInfo(url="https://example.com/a"))
        first = service.require_job(job.id).progress
        service.runner.on_stage(job.id, "DONE", "info", "page-a", PAGE_DONE)
        after_first = service.require_job(job.id).progress
        service.runner.on_stage(job.id, "FETCH", "info", "Загрузка", StageInfo(url="https://example.com/b"))
        second_fetch = service.require_job(job.id).progress
        assert first < after_first
        assert after_first == 50
        assert second_fetch >= after_first
        service.runner.on_stage(job.id, "DONE", "info", "page-b", PAGE_DONE)
        assert service.require_job(job.id).progress >= 99 or service.require_job(job.id).progress == 99
        job_media = service.create_job(
            ["https://example.com/only"],
            str(tmp_path / "out2"),
            options=JobOptions(project_name="Media Progress", save_pdf=False, ocr="off", vision="off"),
        )
        service.runner.on_stage(job_media.id, "MEDIA", "info", "0/10 images", media(0, 10))
        start = service.require_job(job_media.id).progress
        service.runner.on_stage(job_media.id, "MEDIA", "info", "5/10 images", media(5, 10))
        mid = service.require_job(job_media.id).progress
        service.runner.on_stage(job_media.id, "MEDIA", "info", "10/10 images", media(10, 10))
        end = service.require_job(job_media.id).progress
        assert start < mid < end
        job_url = service.create_job(
            ["https://example.com/lesson"],
            str(tmp_path / "out3"),
            options=JobOptions(project_name="Keep Lesson URL", save_pdf=False, ocr="off", vision="off"),
        )
        service.runner.on_stage(
            job_url.id, "FETCH", "info", "Загрузка", StageInfo(url="https://example.com/lesson")
        )
        service.runner.on_stage(
            job_url.id,
            "MEDIA",
            "warning",
            "failed to download https://storage.example.com/image-1: таймаут загрузки изображения (12 с)",
        )
        service.runner.on_stage(job_url.id, "MEDIA", "info", "2/28 images", media(2, 28))
        kept = service.require_job(job_url.id)
        assert kept.current_url == "https://example.com/lesson"
        assert kept.extra.get("media_progress") == "2/28"
        job_vision = service.create_job(
            ["https://example.com/diagrams"],
            str(tmp_path / "out4"),
            options=JobOptions(project_name="Vision Progress", save_pdf=False, ocr="off", vision="on"),
        )
        service.runner.on_stage(job_vision.id, "VISION", "info", "Найдено изображений для ИИ: 2.")
        service.runner.on_stage(
            job_vision.id,
            "VISION",
            "info",
            "Модель не найдена локально. Начинается загрузка весов — это может занять много времени.",
        )
        before = service.require_job(job_vision.id).progress
        service.runner.on_stage(
            job_vision.id,
            "VISION",
            "info",
            "Загрузка модели: 40% (2.0 ГБ / 5.0 ГБ)",
            StageInfo(EventKind.VISION_DOWNLOAD, 2, 5),
        )
        mid_job = service.require_job(job_vision.id)
        mid = mid_job.progress
        assert "40%" in (mid_job.extra.get("vision_status") or "")
        service.runner.on_stage(
            job_vision.id, "VISION", "info", "Анализ схем 1/2", StageInfo(EventKind.VISION_ANALYZE, 1, 2)
        )
        after = service.require_job(job_vision.id).progress
        seen = service.require_job(job_vision.id)
        assert before < mid < after
        assert seen.extra.get("vision_status") == "Анализ схем 1/2"
        assert seen.extra.get("activity")
    finally:
        service.shutdown()


def test_progress_events_and_warnings(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/lesson-1"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Test Project"),
        )
        service.start_job(job.id)
        job = wait_job(service, job.id)
        assert job.status == JobStatus.COMPLETED_WITH_WARNINGS
        assert any("2 images" in item for item in job.warnings)
        types = [event.type for event in service.events.history(job.id)]
        assert "job_started" in types
        assert "stage_progress" in types
        assert "warning" in types
        assert "job_completed" in types
        assert job.pages
        assert job.pages[0].has_markdown
    finally:
        service.shutdown()


def test_failure_propagation(tmp_path: Path) -> None:
    service = make_service(tmp_path, fail_scrape)
    try:
        job = service.create_job(
            ["https://example.com/x"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Test Project"),
        )
        service.start_job(job.id)
        job = wait_job(service, job.id)
        assert job.status == JobStatus.FAILED
        assert job.errors
        assert any(event.type == "job_failed" for event in service.events.history(job.id))
    finally:
        service.shutdown()


def test_one_page_error_does_not_emit_job_failed(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        job = service.create_job(
            ["https://example.com/a", "https://example.com/b"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Keep Going"),
        )
        service.runner.on_stage(job.id, "DONE", "error", "Страница 1/2: Playwright timeout", PAGE_DONE)
        stored = service.require_job(job.id)
        assert stored.errors
        assert stored.status != JobStatus.FAILED
        types = [event.type for event in service.events.history(job.id)]
        assert "job_failed" not in types
    finally:
        service.shutdown()


def test_cancel_pending_and_running(tmp_path: Path) -> None:
    service = make_service(tmp_path, slow_scrape)
    try:
        pending = service.create_job(
            ["https://example.com/a"],
            str(tmp_path / "p"),
            options=JobOptions(project_name="Pending Project"),
        )
        cancelled = service.cancel(pending.id)
        assert cancelled.status == JobStatus.CANCELLED

        running = service.create_job(
            ["https://example.com/b"],
            str(tmp_path / "r"),
            options=JobOptions(project_name="Running Project"),
        )
        service.start_job(running.id)
        time_wait = 0.0
        while service.require_job(running.id).status == JobStatus.PENDING and time_wait < 2:
            import time

            time.sleep(0.05)
            time_wait += 0.05
        service.cancel(running.id)
        job = wait_job(service, running.id)
        assert job.status == JobStatus.CANCELLED
    finally:
        service.shutdown()


def test_scrape_cli_uses_real_core_without_vision(tmp_path: Path, monkeypatch) -> None:
    html = (FIXTURES / "static_article.html").read_text(encoding="utf-8")

    def handler(request):
        import httpx

        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    import httpx

    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("httpx.AsyncClient", FakeClient)

    config = AppConfig()
    config.fetch.browser = "never"
    config.ocr.enabled = "off"
    config.vision.enabled = "off"
    config.cache.directory = str(tmp_path / "cache")
    config.output.css_template = str(Path("src/ai_web_scraper/templates/default.css").resolve())
    service = ApplicationService(config, store=JobStore(tmp_path / "cache" / "jobs.sqlite"))
    try:
        results = service.scrape_cli(["https://example.com/lesson-1"], tmp_path / "out", language="en")
        assert results
        slug = results[0]
        assert (tmp_path / "out" / "MD" / f"{slug}.md").is_file()
        assert (tmp_path / "out" / "PDF" / f"{slug}.pdf").is_file()
        markdown = (tmp_path / "out" / "MD" / f"{slug}.md").read_text(encoding="utf-8")
        assert "HTTP caching" in markdown
    finally:
        service.shutdown()


def test_output_format_is_required(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        try:
            service.create_job(
                ["https://example.com/lesson-1"],
                str(tmp_path / "out"),
                options=JobOptions(
                    project_name="Formats",
                    save_html=False,
                    save_json=False,
                    save_markdown=False,
                    save_pdf=False,
                ),
            )
            raise AssertionError("expected rejection when no output format is selected")
        except ScraperError as exc:
            assert "формат" in str(exc).lower()
    finally:
        service.shutdown()


def test_apply_options_and_settings(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    try:
        config = service.apply_options(
            JobOptions(
                browser="never",
                ocr="off",
                vision="off",
                language="ru",
                save_html=False,
                save_json=True,
                save_markdown=False,
                save_pdf=True,
            )
        )
        assert config.fetch.browser == "never"
        assert config.ocr.enabled == "off"
        assert config.output.save_source_html is False
        assert config.output.save_metadata is True
        assert config.output.markdown is False
        assert config.output.pdf is True
        service.save_ui_settings({"language": "ru"})
        assert service.load_ui_settings()["language"] == "ru"
        stats = service.cache_stats()
        assert "directory" in stats
    finally:
        service.shutdown()


def test_close_project_cancels_jobs_and_drops_sidebar(tmp_path: Path) -> None:
    service = make_service(tmp_path, slow_scrape)
    try:
        job = service.create_job(
            ["https://example.com/live"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Live"),
        )
        service.lock_project_pages("Live", ["https://example.com/live"])
        assert [item["name"] for item in service.sidebar_projects()] == ["Live"]
        closed = service.close_project("Live")
        assert closed["closed"] == "Live"
        assert job.id in closed["cancelled"]
        assert service.require_job(job.id).status == JobStatus.CANCELLED
        assert service.sidebar_projects() == []
        assert "Live" not in service.projects._read_project_catalog()
    finally:
        service.shutdown()
