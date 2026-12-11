from pathlib import Path

from ai_web_scraper.acquisition.html_signals import requires_browser
from ai_web_scraper.acquisition.http import fetch_http
from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import FetchConfig
from ai_web_scraper.acquisition.fetcher import PageFetcher, is_login_wall
from ai_web_scraper.exceptions import AcquisitionError
from tests.conftest import read_fixture

import httpx
import pytest


def test_static_article_does_not_require_browser() -> None:
    html = read_fixture("static_article.html")
    assert requires_browser(html) is False


def test_js_shell_requires_browser() -> None:
    html = read_fixture("js_shell.html")
    assert requires_browser(html) is True


def test_empty_html_requires_browser() -> None:
    assert requires_browser("") is True
    assert requires_browser("<html><body></body></html>") is True


def test_short_but_real_article_does_not_require_browser() -> None:
    html = """<!doctype html><html><body>
    <h1>Example Domain</h1>
    <p>This domain is for use in documentation examples without needing permission.</p>
    </body></html>"""
    assert requires_browser(html) is False


@pytest.mark.asyncio
async def test_http_fetch_success() -> None:
    html = read_fixture("static_article.html")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        result = await fetch_http("https://example.com/lesson", FetchConfig(), client=client)
    assert "HTTP caching" in result.html
    assert result.method == "httpx"


@pytest.mark.asyncio
async def test_page_cache_roundtrip(tmp_path: Path) -> None:
    html = read_fixture("static_article.html")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    cache = FileCache(tmp_path / "cache", enabled=True)
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        fetcher = PageFetcher(FetchConfig(browser="never"), cache=cache, client=client)
        first = await fetcher.fetch("https://example.com/lesson")
        second = await fetcher.fetch("https://example.com/lesson")
    assert first.from_cache is False
    assert second.from_cache is True
    assert second.html == first.html
    assert second.method == "httpx"


def test_login_redirect_is_a_login_wall() -> None:
    assert is_login_wall(
        "https://university.example.com/pl/teach/control/lesson/view?id=1",
        "https://university.example.com/cms/system/login?required=true",
    )
    assert not is_login_wall(
        "https://university.example.com/cms/system/login",
        "https://university.example.com/cms/system/login",
    )


@pytest.mark.asyncio
async def test_login_pages_are_not_served_from_cache(tmp_path: Path) -> None:
    login_html = "<html><body>login</body></html>"
    lesson_html = read_fixture("static_article.html")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(
                302,
                headers={"location": "https://example.com/cms/system/login?required=true"},
            )
        if "/login" in str(request.url):
            return httpx.Response(200, text=login_html, headers={"content-type": "text/html"})
        return httpx.Response(200, text=lesson_html, headers={"content-type": "text/html"})

    cache = FileCache(tmp_path / "cache", enabled=True)
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        fetcher = PageFetcher(FetchConfig(browser="never"), cache=cache, client=client)
        first = await fetcher.fetch("https://example.com/lesson")
        fetcher.config.storage_state = str(tmp_path / "session.json")
        second = await fetcher.fetch("https://example.com/lesson")
    assert is_login_wall("https://example.com/lesson", first.final_url)
    assert second.from_cache is False
    assert "HTTP caching" in second.html


@pytest.mark.asyncio
async def test_http_login_wall_falls_back_to_playwright(tmp_path: Path, monkeypatch) -> None:
    login_html = "<html><body>login</body></html>"
    lesson_html = read_fixture("static_article.html")

    def handler(request: httpx.Request) -> httpx.Response:
        if "/login" in str(request.url):
            return httpx.Response(200, text=login_html, headers={"content-type": "text/html"})
        return httpx.Response(302, headers={"location": "https://example.com/cms/system/login"})

    async def fake_browser(url, config):
        from datetime import UTC, datetime

        from ai_web_scraper.models import FetchResult

        return FetchResult(
            url=url,
            final_url=url,
            html=lesson_html,
            method="playwright",
            retrieved_at=datetime.now(UTC),
            status_code=200,
        )

    monkeypatch.setattr("ai_web_scraper.acquisition.fetcher.fetch_browser", fake_browser)
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        fetcher = PageFetcher(FetchConfig(browser="auto"), cache=None, client=client)
        result = await fetcher.fetch("https://example.com/lesson")
    assert result.method == "playwright"
    assert "HTTP caching" in result.html


@pytest.mark.asyncio
async def test_playwright_failure_does_not_keep_a_login_wall(monkeypatch) -> None:
    login_html = "<html><body><form><input name='email'><input type='password' name='password'></form></body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        if "/login" in str(request.url):
            return httpx.Response(200, text=login_html, headers={"content-type": "text/html"})
        return httpx.Response(302, headers={"location": "https://example.com/cms/system/login"})

    async def failing_browser(url, config):
        raise AcquisitionError("Chromium для Playwright не установлен")

    monkeypatch.setattr("ai_web_scraper.acquisition.fetcher.fetch_browser", failing_browser)
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        fetcher = PageFetcher(FetchConfig(browser="auto"), cache=None, client=client)
        with pytest.raises(AcquisitionError, match="не установлен"):
            await fetcher.fetch("https://example.com/lesson")
