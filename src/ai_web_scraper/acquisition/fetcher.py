from __future__ import annotations

from datetime import UTC, datetime

import httpx

from ai_web_scraper.acquisition.browser import fetch_browser
from ai_web_scraper.acquisition.html_signals import requires_browser
from ai_web_scraper.acquisition.http import fetch_http
from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import FetchConfig
from ai_web_scraper.exceptions import AcquisitionError
from ai_web_scraper.log import stage, stage_warning
from ai_web_scraper.models import FetchResult

_LOGIN_MARKERS = ("/login", "/signin", "/sign-in", "/cms/system/login")


def _looks_like_login(url: str) -> bool:
    lowered = url.lower()
    return any(marker in lowered for marker in _LOGIN_MARKERS)


def is_login_wall(requested_url: str, final_url: str | None) -> bool:
    """True when a lesson URL was redirected (or rewritten) onto a login page."""
    if not final_url:
        return False
    return _looks_like_login(final_url) and not _looks_like_login(requested_url)


class PageFetcher:
    def __init__(
        self,
        config: FetchConfig,
        cache: FileCache | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config
        self.cache = cache
        self.client = client

    def _cache_extra(self) -> str:
        state = self.config.storage_state or ""
        return f"browser={self.config.browser};state={state}"

    async def fetch(self, url: str) -> FetchResult:
        cache_extra = self._cache_extra()
        if self.cache:
            cached = self.cache.get_page(url, extra=cache_extra)
            if cached and not is_login_wall(url, cached.get("final_url")):
                stage("FETCH", f"cache hit for {url}", url=url)
                method = cached.get("method") or "httpx"
                if method not in {"httpx", "playwright", "cache"}:
                    method = "httpx"
                result = FetchResult(
                    url=url,
                    final_url=cached.get("final_url", url),
                    html=cached["html"],
                    method=method,
                    retrieved_at=datetime.now(UTC),
                    status_code=cached.get("status_code"),
                    from_cache=True,
                )
                return result

        result = await self._fetch_uncached(url)
        if self.cache and not is_login_wall(url, result.final_url):
            self.cache.put_page(
                url,
                result.html,
                {
                    "final_url": result.final_url,
                    "method": result.method,
                    "status_code": result.status_code,
                    "retrieved_at": result.retrieved_at.isoformat(),
                },
                extra=cache_extra,
            )
        self._warn_login_wall(url, result)
        return result

    async def _fetch_uncached(self, url: str) -> FetchResult:
        if self.config.browser == "always":
            result = await fetch_browser(url, self.config)
            self._log_browser_result(url, result)
            return result

        http_error: Exception | None = None
        http_result: FetchResult | None = None
        try:
            http_result = await fetch_http(url, self.config, client=self.client)
        except AcquisitionError as exc:
            http_error = exc
            stage_warning("FETCH", f"httpx failed for {url}: {exc}", url=url)

        if http_result is not None:
            login_wall = is_login_wall(url, http_result.final_url)
            if login_wall:
                if self.config.browser != "never":
                    stage("FETCH", "httpx returned a login page, falling back to Playwright with session")
                else:
                    stage("FETCH", "httpx succeeded")
                    return http_result
            elif requires_browser(http_result.html):
                if self.config.browser == "never":
                    raise AcquisitionError(
                        f"HTTP HTML for {url} looks incomplete and browser rendering is disabled"
                    )
                stage("FETCH", "httpx HTML insufficient, falling back to Playwright")
            else:
                stage("FETCH", "httpx succeeded")
                return http_result

        if self.config.browser == "never":
            raise AcquisitionError(
                f"Failed to fetch {url} over HTTP and browser rendering is disabled"
                + (f" ({http_error})" if http_error else "")
            )

        try:
            result = await fetch_browser(url, self.config)
            self._log_browser_result(url, result)
            return result
        except AcquisitionError as exc:
            login_wall = http_result is not None and is_login_wall(url, http_result.final_url)
            if (
                http_result is not None
                and not login_wall
                and not requires_browser(http_result.html)
            ):
                stage_warning("FETCH", f"Playwright failed, using httpx result: {exc}")
                return http_result
            stage_warning("FETCH", f"Playwright не открыл страницу: {exc}")
            raise

    def _log_browser_result(self, requested: str, result: FetchResult) -> None:
        if is_login_wall(requested, result.final_url):
            stage("FETCH", f"playwright opened a login page: {result.final_url}")
        else:
            stage("FETCH", "playwright succeeded")

    def _warn_login_wall(self, requested: str, result: FetchResult) -> None:
        if is_login_wall(requested, result.final_url):
            stage_warning(
                "FETCH",
                f"redirected to a login page: {result.final_url} "
                "(lesson content requires an authenticated browser session)",
            )
