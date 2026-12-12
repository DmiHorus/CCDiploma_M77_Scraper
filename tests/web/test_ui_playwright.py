"""Browser-level UI scenarios (Playwright + headless Chromium).

Marked ``browser``; skipped automatically when Chromium is not installed
(``uv run playwright install chromium``). Skip them explicitly with
``pytest -m "not browser"``.
"""

from __future__ import annotations

import re
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

import uvicorn  # noqa: E402
from playwright.sync_api import Page, expect, sync_playwright  # noqa: E402

from ai_web_scraper.acquisition.playwright_runtime import (  # noqa: E402
    chromium_is_installed,
    configure_playwright_browsers_path,
)
from ai_web_scraper.application.dto import JobOptions, JobStatus, output_root  # noqa: E402
from ai_web_scraper.web.app import create_app  # noqa: E402
from tests.web.helpers import fake_scrape, make_service, write_lesson  # noqa: E402

configure_playwright_browsers_path()

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not chromium_is_installed(), reason="Chromium for Playwright is not installed"),
]

URLS = ["https://example.com/lesson-1", "https://example.com/lesson-2", "https://example.com/lesson-3"]


class LiveServer:
    def __init__(self, service, url: str) -> None:
        self.service = service
        self.url = url


@pytest.fixture(scope="module")
def live(tmp_path_factory) -> LiveServer:
    tmp = tmp_path_factory.mktemp("ui")
    service = make_service(tmp, fake_scrape)
    app = create_app(config=service.config, service=service)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "uvicorn did not start"
    yield LiveServer(service, f"http://127.0.0.1:{port}")
    server.should_exit = True
    thread.join(timeout=5)
    service.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()


class Watched:
    """A page that records console errors and requests leaving localhost."""

    def __init__(self, page: Page, base: str) -> None:
        self.page = page
        self.errors: list[str] = []
        self.external: list[str] = []
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        page.on("request", lambda r: self.external.append(r.url) if not r.url.startswith(base) else None)

    def assert_clean(self) -> None:
        assert self.errors == []
        assert self.external == []


@pytest.fixture
def ui(browser, live):
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    page = context.new_page()
    watched = Watched(page, live.url)
    yield watched
    context.close()


def _seed_job(live: LiveServer, tmp: Path, name: str, status: JobStatus, **extra):
    service = live.service
    job = service.create_job(URLS, str(tmp / "out"), options=JobOptions(project_name=name))
    job.status = status
    job.extra.update(extra)
    service.store.save(job)
    return job


def test_pages_load_without_errors_or_external_requests(ui, live) -> None:
    for path in ("/", "/settings", "/journal"):
        ui.page.goto(f"{live.url}{path}", wait_until="networkidle")
        assert ui.page.evaluate("document.fonts.check('16px Inter')")
    ui.assert_clean()


def test_create_project_in_ui_and_reach_result(ui, live) -> None:
    page = ui.page
    page.goto(live.url, wait_until="networkidle")
    page.fill("#project-name-input", "Browser Flow")
    page.press("#project-name-input", "Enter")
    page.fill("#url-list input[name='urls']", "https://example.com/lesson-1")
    page.click("#start-job")
    # The job is instant with the fake scraper: we end on the result workspace.
    expect(page.locator("[data-workspace]")).to_be_visible(timeout=15000)
    expect(page.locator("#workspace-body")).to_contain_text("Introduction", timeout=10000)
    assert re.search(r"/jobs/\w+", page.url)
    ui.assert_clean()


def test_credentials_input_survives_progress_refresh(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Login Wait", JobStatus.AWAITING_CREDENTIALS, login_url="https://example.com/login")
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}", wait_until="networkidle")
    username = page.locator("#credentials-form input[name='username']")
    username.fill("alice")
    page.fill("#credentials-form input[name='password']", "s3cret")
    # Server events re-render the progress card; typed input must survive that.
    for tick in range(3):
        live.service.runner.emit(job, "stage_progress", message=f"tick {tick}")
        page.wait_for_timeout(700)
    expect(username).to_have_value("alice")
    expect(page.locator("#credentials-form input[name='password']")).to_have_value("s3cret")
    page.check("[data-toggle-password]")
    expect(page.locator("#credentials-form input[name='password']")).to_have_attribute("type", "text")
    ui.assert_clean()


def test_failed_job_opens_saved_pages(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Partial Result", JobStatus.FAILED)
    write_lesson(output_root(job), slug="01-intro")
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}", wait_until="networkidle")
    expect(page.locator("[data-stopped-summary]")).to_contain_text("Готово 1 из 3")
    page.click("[data-open-saved]")
    expect(page.locator("[data-workspace]")).to_contain_text("Показаны сохранённые страницы")
    expect(page.locator("#workspace-body")).to_contain_text("Introduction")
    ui.assert_clean()


def test_workspace_tabs_work_with_arrow_keys(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Tabs", JobStatus.COMPLETED)
    write_lesson(output_root(job), slug="01-intro")
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}", wait_until="networkidle")
    preview = page.locator("[role='tab'][data-tab='preview']")
    expect(preview).to_have_attribute("aria-selected", "true")
    preview.focus()
    page.keyboard.press("ArrowRight")
    markdown = page.locator("[role='tab'][data-tab='markdown']")
    expect(markdown).to_have_attribute("aria-selected", "true")
    expect(markdown).to_be_focused()
    expect(page.locator("#workspace-body pre.code-view").first).to_contain_text("# Introduction")
    ui.assert_clean()


def test_chime_toggle_is_remembered(ui, live) -> None:
    page = ui.page
    page.goto(f"{live.url}/settings", wait_until="networkidle")
    toggle = page.locator("#chime-enabled")
    expect(toggle).to_be_checked()
    toggle.uncheck()
    page.reload(wait_until="networkidle")
    expect(page.locator("#chime-enabled")).not_to_be_checked()
    assert page.evaluate("localStorage.getItem('scraper-chime-enabled')") == "0"
    ui.assert_clean()


def test_clear_cache_asks_for_confirmation(ui, live) -> None:
    page = ui.page
    page.goto(f"{live.url}/settings", wait_until="networkidle")
    messages: list[str] = []

    def answer(accept: bool):
        def handler(dialog):
            messages.append(dialog.message)
            dialog.accept() if accept else dialog.dismiss()

        return handler

    page.once("dialog", answer(False))
    page.click("#clear-cache")
    expect(page.locator("#cache-status")).to_be_hidden()
    page.once("dialog", answer(True))
    page.click("#clear-cache")
    expect(page.locator("#cache-status")).to_contain_text("Кэш очищен")
    assert len(messages) == 2 and "кэш" in messages[0].lower()
    ui.assert_clean()


def test_sidebar_status_is_available_as_text(ui, live, tmp_path) -> None:
    _seed_job(live, tmp_path, "Sidebar Status", JobStatus.COMPLETED)
    page = ui.page
    page.goto(live.url, wait_until="networkidle")
    link = page.locator("[data-sidebar-project='Sidebar Status']")
    expect(link).to_have_attribute("title", "Завершено")
    expect(link.locator(".sr-only")).to_have_text("— Завершено")
    ui.assert_clean()


# --- Phase C: «Состав» screen ------------------------------------------------


def _saved_project(live: LiveServer, name: str) -> dict:
    return live.service.project_pages(name)


def test_link_list_is_saved_automatically(ui, live) -> None:
    page = ui.page
    page.goto(live.url, wait_until="networkidle")
    page.fill("#project-name-input", "Autosave A")
    page.press("#project-name-input", "Enter")
    page.fill("#url-list input[name='urls']", "https://example.com/a")
    page.click("#add-url")
    page.locator("#url-list input[name='urls']").nth(1).fill("https://example.com/b")
    expect(page.locator("#pages-save-status")).to_contain_text("Список сохранён автоматически: 2 ссылки", timeout=5000)
    saved = _saved_project(live, "Autosave A")
    assert saved["locked"] is True
    assert saved["urls"] == ["https://example.com/a", "https://example.com/b"]
    assert page.locator("#lock-project-pages").count() == 0
    ui.assert_clean()


def test_naming_the_project_after_typing_links_keeps_them(ui, live) -> None:
    page = ui.page
    page.goto(live.url, wait_until="networkidle")
    page.fill("#url-list input[name='urls']", "https://example.com/typed-first")
    page.fill("#project-name-input", "Named Later")
    page.press("#project-name-input", "Enter")
    expect(page.locator("#url-list input[name='urls']").first).to_have_value("https://example.com/typed-first")
    expect(page.locator("#pages-save-status")).to_contain_text("сохранён автоматически", timeout=5000)
    assert _saved_project(live, "Named Later")["urls"] == ["https://example.com/typed-first"]
    ui.assert_clean()


def test_links_show_downloaded_or_new_and_start_summary(ui, live, tmp_path) -> None:
    job = live.service.create_job(
        URLS[:2], str(tmp_path / "out"), options=JobOptions(project_name="Coverage")
    )
    job.status = JobStatus.COMPLETED_WITH_WARNINGS
    live.service.store.save(job)
    write_lesson(output_root(job), slug="01-intro")  # its JSON says source_url=lesson-1
    page = ui.page
    page.goto(f"{live.url}/?project=Coverage", wait_until="networkidle")
    rows = page.locator("#url-list .url-row")
    expect(rows).to_have_count(2)
    expect(rows.nth(0).locator("[data-url-status]")).to_have_text("✓ скачана")
    expect(rows.nth(1).locator("[data-url-status]")).to_have_text("новая")
    expect(page.locator("[data-start-summary]")).to_contain_text("Новых: 1, уже скачано: 1 — будет обработано 1")
    expect(page.locator("#start-job")).to_contain_text("Докачать 1 ссылка")
    ui.assert_clean()


def test_invalid_link_blocks_start_with_explanation(ui, live) -> None:
    page = ui.page
    page.goto(live.url, wait_until="networkidle")
    page.fill("#project-name-input", "Bad Link")
    page.press("#project-name-input", "Enter")
    page.fill("#url-list input[name='urls']", "not a link")
    row = page.locator("#url-list .url-row").first
    expect(row.locator("[data-url-status]")).to_contain_text("Некорректная ссылка")
    expect(page.locator("[data-start-summary]")).to_contain_text("Исправьте ссылки")
    page.click("#start-job")
    expect(page.locator("#form-error")).to_be_visible()
    expect(page.locator("#form-error")).to_contain_text("не похожи на адрес")
    assert "/jobs/" not in page.url
    assert _saved_project(live, "Bad Link")["urls"] == []  # nothing invalid is persisted
    ui.assert_clean()


def test_duplicate_link_is_flagged_and_not_saved(ui, live) -> None:
    page = ui.page
    page.goto(live.url, wait_until="networkidle")
    page.fill("#project-name-input", "Dup Link")
    page.press("#project-name-input", "Enter")
    page.fill("#url-list input[name='urls']", "https://example.com/same")
    page.click("#add-url")
    page.locator("#url-list input[name='urls']").nth(1).fill("https://example.com/same")
    expect(page.locator("#url-list [data-dup-hint]").nth(1)).to_be_visible()
    page.wait_for_timeout(1200)
    assert _saved_project(live, "Dup Link")["urls"] == []
    ui.assert_clean()


# --- Phase C: «Обработка» screen ---------------------------------------------


def test_processing_screen_lists_pages_with_statuses(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Page List", JobStatus.RUNNING)
    job.current_url = URLS[1]
    live.service.store.save(job)
    write_lesson(output_root(job), slug="01-intro")  # first page is already on disk
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}?progress=1", wait_until="networkidle")
    rows = page.locator("[data-page-row]")
    expect(rows).to_have_count(len(URLS))
    expect(rows.nth(0)).to_have_attribute("data-state", "done")
    expect(rows.nth(1)).to_have_attribute("data-state", "current")
    expect(rows.nth(2)).to_have_attribute("data-state", "waiting")
    expect(page.locator("[data-page-list] summary")).to_contain_text(f"готово 1 из {len(URLS)}")
    ui.assert_clean()


def test_page_list_stays_collapsed_after_live_refresh(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Collapsed", JobStatus.RUNNING)
    job.current_url = URLS[0]
    live.service.store.save(job)
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}?progress=1", wait_until="networkidle")
    details = page.locator("[data-page-list]")
    expect(details).to_have_attribute("open", "")
    page.click("[data-page-list] summary")  # the user collapses the list
    expect(details).not_to_have_attribute("open", "")
    for tick in range(3):
        live.service.runner.emit(job, "stage_progress", message=f"tick {tick}")
        page.wait_for_timeout(600)
    expect(page.locator("[data-page-list]")).not_to_have_attribute("open", "")
    ui.assert_clean()


def test_finished_job_shows_final_duration_and_goes_quiet(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Finished Clock", JobStatus.COMPLETED)
    job.started_at = datetime.now(UTC) - timedelta(hours=14)
    job.finished_at = job.started_at + timedelta(seconds=102)
    live.service.store.save(job)
    page = ui.page
    background: list[str] = []
    page.on(
        "request",
        lambda r: background.append(r.url) if re.search(r"/events$|/partials/", r.url) else None,
    )
    page.goto(f"{live.url}/jobs/{job.id}?progress=1", wait_until="load")
    page.wait_for_timeout(2500)
    expect(page.locator("[data-elapsed-text]")).to_have_text("1 минута 42 секунды")
    assert background == []
    ui.assert_clean()


def test_finished_job_marks_every_stage_done(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Finished Stages", JobStatus.COMPLETED)
    job.current_stage = "DONE"
    live.service.store.save(job)
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}?progress=1", wait_until="load")
    dots = page.locator(".job-progress-dot")
    expect(dots.first).to_be_visible()
    expect(page.locator(".job-progress-dot.animate-pulseglow")).to_have_count(0)
    expect(dots.locator("use[href='#i-check']")).to_have_count(dots.count())
    ui.assert_clean()


def test_technical_log_stays_open_after_live_refresh(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Open Log", JobStatus.RUNNING)
    job.log = ["[FETCH] started"]
    live.service.store.save(job)
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}?progress=1", wait_until="networkidle")
    details = page.locator("[data-tech-log]")
    page.click("[data-tech-log] summary")
    expect(details).to_have_attribute("open", "")
    for tick in range(3):
        live.service.runner.emit(job, "stage_progress", message=f"tick {tick}")
        page.wait_for_timeout(600)
    expect(details).to_have_attribute("open", "")
    page.click("[data-tech-log] summary")  # closing it is remembered too
    live.service.runner.emit(job, "stage_progress", message="after close")
    page.wait_for_timeout(600)
    expect(details).not_to_have_attribute("open", "")
    ui.assert_clean()


# --- Phase C: «Результат» screen ---------------------------------------------


def test_result_page_filter_survives_page_selection(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Many Pages", JobStatus.COMPLETED)
    root = output_root(job)
    for number in range(1, 7):
        warn = ["Не удалось распознать картинку"] if number in (2, 5) else None
        write_lesson(root, slug=f"{number:02d}-lesson", warnings=warn)
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}", wait_until="networkidle")
    items = page.locator("[data-page-item]:visible")
    expect(items).to_have_count(6)
    page.check("[data-page-warnings]")
    expect(items).to_have_count(2)
    expect(page.locator("[data-page-filter-note]")).to_have_text("Показано 2 из 6")
    # Opening a page re-renders the workspace; the filter must stay applied.
    items.first.locator("[data-document]").click()
    expect(page.locator("[data-page-warnings]")).to_be_checked()
    expect(page.locator("[data-page-item]:visible")).to_have_count(2)
    page.fill("[data-page-search]", "нет такой страницы")
    expect(page.locator("[data-page-item]:visible")).to_have_count(0)
    expect(page.locator("[data-page-filter-note]")).to_have_text("Ничего не найдено")
    ui.assert_clean()


def test_short_page_list_has_no_filter_controls(ui, live, tmp_path) -> None:
    job = _seed_job(live, tmp_path, "Few Pages", JobStatus.COMPLETED)
    write_lesson(output_root(job), slug="01-intro")
    ui.page.goto(f"{live.url}/jobs/{job.id}", wait_until="networkidle")
    assert ui.page.locator("[data-page-search]").count() == 0
    ui.assert_clean()


# --- Phase C: «Журнал» and «Настройки» ----------------------------------------


def test_journal_filters_by_source_and_links_to_job(ui, live) -> None:
    live.service.journal.record("Ошибка из интерфейса", source="ui")
    live.service.journal.record("Ошибка задачи", source="job", job_id="job-123")
    page = ui.page
    page.goto(f"{live.url}/journal", wait_until="networkidle")
    visible = page.locator("[data-journal-entry]:visible")
    total = visible.count()
    assert total >= 2
    page.select_option("[data-journal-source]", "job")
    expect(visible).to_have_count(1)
    expect(visible.first).to_contain_text("Ошибка задачи")
    expect(visible.first.locator("a[href='/jobs/job-123']")).to_be_visible()
    expect(page.locator("[data-journal-count]")).to_have_text("1 запись")
    page.select_option("[data-journal-source]", "")
    expect(visible).to_have_count(total)
    ui.assert_clean()


def test_settings_explain_defaults_scope(ui, live) -> None:
    ui.page.goto(f"{live.url}/settings", wait_until="networkidle")
    expect(ui.page.get_by_text("Значения по умолчанию для новых проектов")).to_be_visible()
    ui.assert_clean()


def test_page_counter_agrees_with_page_list_after_resume(ui, live, tmp_path) -> None:
    # pages_completed restarts at 0 on resume; the counter must still follow the disk.
    job = _seed_job(live, tmp_path, "Resumed Counter", JobStatus.RUNNING, pages_completed=0)
    job.current_url = URLS[1]
    live.service.store.save(job)
    write_lesson(output_root(job), slug="01-intro")
    page = ui.page
    page.goto(f"{live.url}/jobs/{job.id}?progress=1", wait_until="networkidle")
    expect(page.locator("[data-page-counter]")).to_contain_text(f"Страница 2 из {len(URLS)}")
    expect(page.locator("[data-page-list] summary")).to_contain_text(f"готово 1 из {len(URLS)}")
    ui.assert_clean()


def test_no_horizontal_overflow_on_any_screen(ui, live, tmp_path) -> None:
    done = _seed_job(live, tmp_path, "Overflow Check", JobStatus.COMPLETED)
    write_lesson(output_root(done), slug="01-intro")
    live.service.journal.record("Очень длинная ошибка " + "x" * 300, source="ui")
    page = ui.page
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 900})
        for path in ("/", "/settings", "/journal", f"/jobs/{done.id}", f"/jobs/{done.id}?progress=1"):
            page.goto(f"{live.url}{path}", wait_until="networkidle")
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 1, f"{path} overflows by {overflow}px at {width}px"
    ui.assert_clean()
