from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from ai_web_scraper.acquisition.auth import (
    AuthenticationFailedError,
    AuthenticationRequiredError,
    Credentials,
    LoginContext,
)
from ai_web_scraper.config import AppConfig
from ai_web_scraper.pipeline import ScrapePipeline, scrape_urls
from tests.conftest import read_fixture


def _mock_client_factory(handler):
    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    return FakeClient


def _html_handler(html: str):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    return handler


def _config(tmp_path: Path) -> AppConfig:
    config = AppConfig()
    config.cache.directory = str(tmp_path / "cache")
    config.fetch.browser = "never"
    return config


class _ExplodingProvider:
    async def request(self, context: LoginContext) -> Credentials | None:
        raise AssertionError("credential provider should not be called when no login form exists")


class _DecliningProvider:
    async def request(self, context: LoginContext) -> Credentials | None:
        return None


class _GrantingProvider:
    def __init__(self) -> None:
        self.seen_context: LoginContext | None = None

    async def request(self, context: LoginContext) -> Credentials | None:
        self.seen_context = context
        return Credentials(username="bob", password="secret")


# --- ensure_authenticated: detection gates the whole flow -------------------


class _PresetProvider:
    preset = Credentials(username="bob", password="secret")

    async def request(self, context: LoginContext) -> Credentials | None:
        raise AssertionError("preset credentials should skip the interactive prompt")


@pytest.mark.asyncio
async def test_no_login_form_never_asks_for_credentials(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("static_article.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    pipeline = ScrapePipeline(_config(tmp_path))
    await pipeline.ensure_authenticated(["https://example.com/lesson"], _ExplodingProvider())

    assert pipeline._auth_cookies is None


@pytest.mark.asyncio
async def test_login_redirect_without_form_still_uses_credentials(monkeypatch, tmp_path: Path) -> None:
    async def fake_probe(self, url: str) -> tuple[str, str]:
        return "<html><body>sign in</body></html>", "https://university.example.com/cms/system/login"

    monkeypatch.setattr(ScrapePipeline, "_probe", fake_probe)
    seen: dict[str, str] = {}

    async def fake_perform_login(url, credentials, **kwargs):
        seen["url"] = url
        seen["user"] = credentials.username
        return {"cookies": [], "origins": []}

    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)
    pipeline = ScrapePipeline(_config(tmp_path))
    await pipeline.ensure_authenticated(["https://university.example.com/lesson"], _GrantingProvider())
    assert "/cms/system/login" in seen["url"]
    assert seen["user"] == "bob"


@pytest.mark.asyncio
async def test_preset_credentials_try_login_even_without_a_detected_form(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("static_article.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))
    seen = {"called": False}

    async def fake_perform_login(url, credentials, **kwargs):
        seen["called"] = True
        raise AuthenticationFailedError("Форма входа не найдена на странице")

    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)
    pipeline = ScrapePipeline(_config(tmp_path))
    await pipeline.ensure_authenticated(["https://example.com/lesson"], _PresetProvider())
    assert seen["called"] is True
    assert pipeline._auth_cookies is None
    assert pipeline._credentials == Credentials(username="bob", password="secret")


@pytest.mark.asyncio
async def test_login_wall_during_fetch_retries_sign_in(monkeypatch, tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from ai_web_scraper.models import FetchResult

    html = read_fixture("static_article.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))
    calls = {"n": 0}
    seen: dict[str, str] = {}

    async def fake_fetch(self, url: str) -> FetchResult:
        calls["n"] += 1
        if calls["n"] == 1:
            return FetchResult(
                url=url,
                final_url="https://university.example.com/cms/system/login?required=true",
                html="<html>login</html>",
                method="playwright",
                retrieved_at=datetime.now(UTC),
            )
        return FetchResult(
            url=url,
            final_url=url,
            html=html,
            method="playwright",
            retrieved_at=datetime.now(UTC),
        )

    async def fake_perform_login(url, credentials, **kwargs):
        seen["url"] = url
        seen["user"] = credentials.username
        return {"cookies": [{"name": "session", "value": "ok", "domain": "example.com", "path": "/"}], "origins": []}

    monkeypatch.setattr("ai_web_scraper.pipeline.PageFetcher.fetch", fake_fetch)
    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)

    config = _config(tmp_path)
    config.ocr.enabled = "off"
    config.vision.enabled = "off"
    config.output.pdf = False
    config.output.css_template = str(Path("templates/default.css").resolve())
    pipeline = ScrapePipeline(config)
    pipeline._credentials = Credentials(username="bob", password="secret")
    slug = await pipeline.scrape_url("https://university.example.com/lesson", tmp_path / "out")
    assert slug
    assert "/cms/system/login" in seen["url"]
    assert seen["user"] == "bob"
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_no_credential_provider_skips_the_check_entirely(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    pipeline = ScrapePipeline(_config(tmp_path))
    await pipeline.ensure_authenticated(["https://example.com/login"], None)

    assert pipeline._auth_cookies is None


@pytest.mark.asyncio
async def test_browser_not_never_uses_the_playwright_probe(monkeypatch, tmp_path: Path) -> None:
    # With browser="never" the httpx-based probe is used (covered above);
    # otherwise detection must go through the real-browser probe, since a
    # JS-rendered login wall has no <input> in the raw HTTP HTML at all.
    from ai_web_scraper.acquisition.auth import LoginFormInfo

    form = LoginFormInfo(action="/login", username_field="email", password_field="password")

    async def fake_probe_login_form(url, **kwargs):
        return form, url

    monkeypatch.setattr("ai_web_scraper.pipeline.probe_login_form", fake_probe_login_form)

    config = _config(tmp_path)
    config.fetch.browser = "auto"
    pipeline = ScrapePipeline(config)
    provider = _GrantingProvider()

    async def fake_perform_login(url, credentials, **kwargs):
        return {"cookies": [], "origins": []}

    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)

    await pipeline.ensure_authenticated(["https://example.com/login"], provider)

    assert provider.seen_context is not None
    assert provider.seen_context.form == form


@pytest.mark.asyncio
async def test_browser_not_never_skips_when_playwright_probe_finds_nothing(monkeypatch, tmp_path: Path) -> None:
    async def fake_probe_login_form(url, **kwargs):
        return None, url

    monkeypatch.setattr("ai_web_scraper.pipeline.probe_login_form", fake_probe_login_form)

    config = _config(tmp_path)
    config.fetch.browser = "always"
    pipeline = ScrapePipeline(config)

    await pipeline.ensure_authenticated(["https://example.com/lesson"], _ExplodingProvider())

    assert pipeline._auth_cookies is None


@pytest.mark.asyncio
async def test_login_check_off_skips_probe_even_with_a_login_page(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    config = _config(tmp_path)
    config.fetch.login_check = "off"
    pipeline = ScrapePipeline(config)
    await pipeline.ensure_authenticated(["https://example.com/login"], _ExplodingProvider())

    assert pipeline._auth_cookies is None


# --- stopping the main process when auth doesn't succeed --------------------


@pytest.mark.asyncio
async def test_declining_credentials_raises_and_leaves_no_cookies(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    pipeline = ScrapePipeline(_config(tmp_path))
    with pytest.raises(AuthenticationRequiredError):
        await pipeline.ensure_authenticated(["https://example.com/login"], _DecliningProvider())

    assert pipeline._auth_cookies is None


@pytest.mark.asyncio
async def test_failed_login_attempt_propagates(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    async def fake_perform_login(url, credentials, **kwargs):
        raise AuthenticationFailedError("bad credentials")

    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)

    pipeline = ScrapePipeline(_config(tmp_path))
    with pytest.raises(AuthenticationFailedError):
        await pipeline.ensure_authenticated(["https://example.com/login"], _GrantingProvider())

    assert pipeline._auth_cookies is None


@pytest.mark.asyncio
async def test_successful_login_stores_cookies_and_persists_session(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    state = {"cookies": [{"name": "session", "value": "ok", "domain": "example.com", "path": "/"}], "origins": []}

    async def fake_perform_login(url, credentials, **kwargs):
        assert credentials == Credentials(username="bob", password="secret")
        return state

    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)

    config = _config(tmp_path)
    pipeline = ScrapePipeline(config)
    provider = _GrantingProvider()
    await pipeline.ensure_authenticated(["https://example.com/login"], provider, job_id="job-1")

    assert provider.seen_context is not None
    assert provider.seen_context.job_id == "job-1"
    assert pipeline._auth_cookies is not None
    assert pipeline._auth_cookies.get("session", domain="example.com") == "ok"
    assert pipeline.config.fetch.storage_state
    assert Path(pipeline.config.fetch.storage_state).is_file()


@pytest.mark.asyncio
async def test_login_required_notice_is_informational_not_a_lingering_warning(
    monkeypatch, tmp_path: Path
) -> None:
    # Regression test: this used to be logged via stage_warning(), which
    # left "Требуется вход: ..." sitting in job.warnings for the rest of
    # the job's lifetime — looking like an unresolved problem even after a
    # successful login and a completed scrape.
    from ai_web_scraper.log import progress_hook

    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    async def fake_perform_login(url, credentials, **kwargs):
        return {"cookies": [], "origins": []}

    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)

    events: list[tuple[str, str, str]] = []
    token = progress_hook.set(lambda stage, level, message: events.append((stage, level, message)))
    try:
        config = _config(tmp_path)
        pipeline = ScrapePipeline(config)
        await pipeline.ensure_authenticated(["https://example.com/login"], _GrantingProvider())
    finally:
        progress_hook.reset(token)

    auth_events = [event for event in events if event[0] == "AUTH"]
    assert any("Требуется вход" in message for _, _, message in auth_events)
    assert all(level != "warning" for _, level, _ in auth_events)


# --- scrape_urls: the main loop must not run a single URL without auth -----


@pytest.mark.asyncio
async def test_scrape_urls_stops_before_processing_any_url(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    called = False

    async def fake_scrape_url(self, url, output_root, **kwargs):
        nonlocal called
        called = True
        return output_root / "should-not-run"

    monkeypatch.setattr("ai_web_scraper.pipeline.ScrapePipeline.scrape_url", fake_scrape_url)

    out = tmp_path / "out"
    with pytest.raises(AuthenticationRequiredError):
        await scrape_urls(
            ["https://example.com/login", "https://example.com/other-lesson"],
            _config(tmp_path),
            out,
            credential_provider=_DecliningProvider(),
        )

    assert called is False
    assert not out.exists() or not any(out.iterdir())


@pytest.mark.asyncio
async def test_scrape_urls_proceeds_after_successful_login(monkeypatch, tmp_path: Path) -> None:
    html = read_fixture("login_page.html")
    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", _mock_client_factory(_html_handler(html)))

    state = {"cookies": [], "origins": []}

    async def fake_perform_login(url, credentials, **kwargs):
        return state

    monkeypatch.setattr("ai_web_scraper.pipeline.perform_login", fake_perform_login)

    processed: list[str] = []

    async def fake_scrape_url(self, url, output_root, **kwargs):
        processed.append(url)
        dest = output_root / "page"
        dest.mkdir(parents=True, exist_ok=True)
        return dest

    monkeypatch.setattr("ai_web_scraper.pipeline.ScrapePipeline.scrape_url", fake_scrape_url)

    results = await scrape_urls(
        ["https://example.com/login"],
        _config(tmp_path),
        tmp_path / "out",
        credential_provider=_GrantingProvider(),
    )

    assert processed == ["https://example.com/login"]
    assert results
