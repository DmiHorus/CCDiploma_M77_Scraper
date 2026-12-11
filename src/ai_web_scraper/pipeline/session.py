from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ai_web_scraper.acquisition.auth import (
    AuthenticationFailedError,
    AuthenticationRequiredError,
    CredentialProvider,
    Credentials,
    LoginContext,
    cookies_from_storage_state,
    detect_login_form,
    perform_login,
    probe_login_form,
)
from ai_web_scraper.acquisition.fetcher import PageFetcher, _looks_like_login
from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import AppConfig, FetchConfig
from ai_web_scraper.exceptions import AcquisitionError
from ai_web_scraper.log import stage


class AuthSession:
    """Site login state for one scraping run: credentials, cookies and the
    saved browser storage state. Never mutates the shared ``AppConfig`` —
    callers get the effective fetch settings from :attr:`fetch_config`.
    """

    def __init__(self, config: AppConfig, cache: FileCache) -> None:
        self.config = config
        self.cache = cache
        self.cookies: httpx.Cookies | None = None
        self.credentials: Credentials | None = None
        self.storage_state: str | None = config.fetch.storage_state
        self._provider: CredentialProvider | None = None
        self._job_id: str | None = None

    @property
    def fetch_config(self) -> FetchConfig:
        """Fetch settings including the session file created by a login."""
        if self.storage_state == self.config.fetch.storage_state:
            return self.config.fetch
        return self.config.fetch.model_copy(update={"storage_state": self.storage_state})

    async def ensure_authenticated(
        self,
        urls: list[str],
        credential_provider: CredentialProvider | None,
        *,
        job_id: str | None = None,
    ) -> None:
        """Probe the first URL for a real login form and, only if one is
        found, ask for credentials and sign in before anything else runs.

        Raises AuthenticationRequiredError / AuthenticationFailedError
        (both ScraperError subclasses) when login is required but cannot be
        completed, which the caller lets propagate to stop the job before
        any page is scraped.
        """
        self._provider = credential_provider
        self._job_id = job_id
        if credential_provider is not None:
            preset = getattr(credential_provider, "preset", None)
            if preset is not None:
                self.credentials = preset
        if not urls or self.config.fetch.login_check == "off" or credential_provider is None:
            return
        probe_url = urls[0]
        if self.config.fetch.browser == "never":
            # Browser rendering is explicitly disallowed: fall back to a
            # plain HTTP probe. This will miss a JS-rendered login wall
            # (no <input> in the raw HTML at all), but that follows from
            # the user's own choice to disable the browser everywhere.
            try:
                html, final_url = await self._probe(probe_url)
            except AcquisitionError:
                return
            form = detect_login_form(html, final_url)
        else:
            form, final_url = await probe_login_form(
                probe_url,
                user_agent=self.config.fetch.user_agent,
                timeout=self.config.fetch.timeout,
            )
        login_needed = form is not None or _looks_like_login(final_url)
        preset = getattr(credential_provider, "preset", None)
        if not login_needed and preset is None:
            return
        login_url = final_url if _looks_like_login(final_url) else (final_url or urls[0])
        if login_needed:
            stage("AUTH", f"Требуется вход: {login_url}")
            credentials = await credential_provider.request(
                LoginContext(url=login_url, form=form, job_id=job_id)
            )
            if credentials is None:
                raise AuthenticationRequiredError(
                    f"Требуется вход на {login_url}, но данные для входа не были предоставлены."
                )
        else:
            credentials = preset
            stage("AUTH", f"Вход по сохранённым данным: {login_url}")
        self.credentials = credentials
        try:
            await self._sign_in(login_url, credentials)
        except AuthenticationFailedError:
            if login_needed:
                raise
            stage(
                "AUTH",
                "Предварительный вход не удался; если сайт потребует авторизацию, попытка будет повторена.",
            )
            return

    async def recover_login_wall(self, login_url: str) -> bool:
        """Sign in again after a page redirected to a login wall.

        Returns False when no credentials are available.
        """
        credentials = self.credentials
        if credentials is None and self._provider is not None:
            credentials = await self._provider.request(
                LoginContext(url=login_url, form=None, job_id=self._job_id)
            )
            self.credentials = credentials
        if credentials is None:
            return False
        stage("AUTH", f"Повторный вход по адресу страницы авторизации: {login_url}")
        await self._sign_in(login_url, credentials)
        return True

    def _persist_session(self, state: dict, page_url: str) -> None:
        self.cookies = cookies_from_storage_state(state)
        if self.storage_state:
            state_path = Path(self.storage_state)
        else:
            domain = urlparse(page_url).netloc.replace(":", "_") or "session"
            state_path = self.cache.root / "auth" / f"{domain}.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.storage_state = str(state_path)

    async def _sign_in(self, login_url: str, credentials: Credentials) -> None:
        state = await perform_login(
            login_url,
            credentials,
            user_agent=self.config.fetch.user_agent,
            timeout=self.config.fetch.timeout,
        )
        self._persist_session(state, login_url)
        stage("AUTH", "Вход выполнен успешно; сессия будет использована до конца этой задачи.")

    async def _probe(self, url: str) -> tuple[str, str]:
        headers = {"User-Agent": self.config.fetch.user_agent}
        timeout = httpx.Timeout(self.config.fetch.timeout)
        # A dedicated, disabled cache: an unauthenticated probe fetch must
        # never populate (or be served from) the real page cache, or the
        # first URL would keep returning the pre-login HTML after sign-in.
        probe_cache = FileCache(self.cache.root, enabled=False)
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout,
            headers=headers,
        ) as client:
            fetcher = PageFetcher(self.fetch_config, cache=probe_cache, client=client)
            result = await fetcher.fetch(url)
            return result.html, result.final_url or url
