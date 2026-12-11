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
    page.click("#edit-project-name")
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
