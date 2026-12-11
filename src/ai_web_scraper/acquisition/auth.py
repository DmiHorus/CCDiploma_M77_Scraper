from __future__ import annotations

import getpass
from typing import Protocol
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright
from pydantic import BaseModel, Field

from ai_web_scraper.acquisition.browser import safe_goto
from ai_web_scraper.acquisition.playwright_runtime import (
    configure_playwright_browsers_path,
    is_missing_chromium,
    playwright_launch_error,
)
from ai_web_scraper.exceptions import AcquisitionError, ScraperError

_USERNAME_HINTS = ("user", "login", "email", "phone", "identifier", "account")
_LOGIN_FIELD_SELECTOR = (
    'input[type="password"], input[type="email"], '
    "input.form-field-password, input.form-field-email, "
    'input[name="password"], input[name="email"]'
)
_SUBMIT_SELECTORS = (
    "button.btn-success",
    'input[type="submit"]',
    'button[type="submit"]:not(.close-btn):not(.btn-remind):not(.btn-register)'
    ":not(.btn-logout):not(.btn-login-header)",
    "button",
)
_ERROR_HINTS = ("error", "invalid", "danger", "notice", "warn")
_LOGIN_WIDGET_WAIT_MS = 20_000


class AuthenticationError(ScraperError):
    """Base error for the login pre-flight step."""


class AuthenticationRequiredError(AuthenticationError):
    """A login form was detected but no credentials were supplied."""


class AuthenticationFailedError(AuthenticationError):
    """Credentials were submitted but the site still shows a login form."""


class Credentials(BaseModel):
    username: str
    password: str


class LoginFormInfo(BaseModel):
    action: str
    method: str = "post"
    username_field: str
    password_field: str
    extra_fields: dict[str, str] = Field(default_factory=dict)


class LoginContext(BaseModel):
    url: str
    form: LoginFormInfo | None = None
    job_id: str | None = None


class CredentialProvider(Protocol):
    async def request(self, context: LoginContext) -> Credentials | None: ...


def detect_login_form(html: str, page_url: str) -> LoginFormInfo | None:
    """Return the login form found in `html`, or None if the page doesn't need one.

    A page only counts as requiring login when a <form> contains BOTH a
    password input and a plausible username/email input next to it — a bare
    password field (e.g. a "change password" form) or a nav link that merely
    mentions "login" does not trigger this.
    """
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    for form in soup.find_all("form"):
        password_input = form.find("input", attrs={"type": "password"})
        if password_input is None or not password_input.get("name"):
            continue
        username_input = _find_username_field(form, password_input)
        if username_input is None:
            continue
        action = form.get("action") or page_url
        extra_fields = {
            hidden.get("name"): hidden.get("value", "")
            for hidden in form.find_all("input", attrs={"type": "hidden"})
            if hidden.get("name")
        }
        return LoginFormInfo(
            action=urljoin(page_url, action),
            method=(form.get("method") or "post").lower(),
            username_field=username_input.get("name"),
            password_field=password_input.get("name"),
            extra_fields=extra_fields,
        )
    return None


def _find_username_field(form, password_input):
    for candidate in form.find_all("input"):
        if candidate is password_input or not candidate.get("name"):
            continue
        input_type = (candidate.get("type") or "text").lower()
        if input_type not in {"text", "email", "tel", ""}:
            continue
        if input_type == "email":
            return candidate
        haystack = f"{candidate.get('name', '')} {candidate.get('id', '')}".lower()
        if any(hint in haystack for hint in _USERNAME_HINTS):
            return candidate
    return None


def _extract_form_error(html: str, password_field: str) -> str | None:
    """Best-effort scrape of the site's own error message (e.g. "wrong
    password", "phone confirmation required") so a failed login reports
    the real reason instead of a generic guess.

    Scoped to the login form itself (found via its password field) rather
    than the whole page: a real page this size has plenty of unrelated
    "warning"/"notice"/"alert" elements elsewhere (nav badges, cookie
    banners, unrelated widgets) that would otherwise be matched first.
    Some sites (e.g. GetCourse widgets) report the error by rewriting the
    submit button's own label instead of adding a separate message
    element, which this also picks up since it scans every element in
    the form's subtree, submit button included.
    """
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    password_input = soup.find("input", attrs={"name": password_field, "type": "password"})
    scope = password_input.find_parent("form") if password_input else None
    if scope is None:
        return None
    for element in scope.find_all(True):
        classes = " ".join(element.get("class") or []).lower()
        element_id = (element.get("id") or "").lower()
        if not any(hint in classes or hint in element_id for hint in _ERROR_HINTS):
            continue
        text = element.get_text(" ", strip=True)
        if text and len(text) < 300:
            return text
    return None


def cookies_from_storage_state(state: dict) -> httpx.Cookies:
    jar = httpx.Cookies()
    for cookie in state.get("cookies", []) or []:
        jar.set(
            cookie["name"],
            cookie["value"],
            domain=cookie.get("domain") or "",
            path=cookie.get("path") or "/",
        )
    return jar


async def _safe_content(page) -> str:
    """page.content() raises if called while the page is mid-navigation
    (e.g. a successful login redirecting away from the login page) — a
    handful of short retries rides that out instead of crashing the whole
    login attempt over what is otherwise good news.
    """
    for _ in range(4):
        try:
            return await page.content()
        except Exception:
            await page.wait_for_timeout(300)
    return ""


def _login_field_wait_ms(timeout_ms: int) -> int:
    return max(timeout_ms, _LOGIN_WIDGET_WAIT_MS)


async def _wait_for_login_surface(page, timeout_ms: int) -> None:
    """Wait until login fields exist in the DOM.

    GetCourse mounts email/password inputs via a widget ~8–12s after the
    shell HTML (which already has /login in the URL and an empty <form>).
    Treating the URL as "ready" skipped the wait and missed the fields.
    """
    try:
        await page.wait_for_selector(
            _LOGIN_FIELD_SELECTOR,
            timeout=_login_field_wait_ms(timeout_ms),
        )
    except PlaywrightTimeoutError:
        pass


async def _settle_and_read(page, timeout_ms: int) -> str:
    """Give the page a chance to finish its own JS rendering before reading
    the DOM. Many course platforms (this one included) mount the actual
    login inputs via JavaScript after the initial page load, so a snapshot
    taken right after "domcontentloaded"/"networkidle" can still be missing
    the <input> elements entirely — waiting for a password/email field to
    appear (best-effort; a timeout here is not an error) catches that.
    """
    try:
        await page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
    except PlaywrightTimeoutError:
        pass
    await _wait_for_login_surface(page, timeout_ms)
    return await _safe_content(page)


async def probe_login_form(
    page_url: str,
    *,
    user_agent: str,
    timeout: float,
) -> tuple[LoginFormInfo | None, str]:
    """Load `page_url` in a real headless browser and look for a login form.

    Used instead of a plain HTTP fetch for detection because a login wall
    that is rendered by JavaScript (no <input> in the raw HTML at all) would
    otherwise look identical to a page that simply needs no login. Returns
    (form_or_None, final_url). A missing Chromium install is raised so the
    job stops; other fetch failures are treated as "can't tell".
    """
    configure_playwright_browsers_path()
    timeout_ms = int(timeout * 1000)
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                context = await browser.new_context(user_agent=user_agent)
                page = await context.new_page()
                await safe_goto(page, page_url, timeout_ms)
                html = await _settle_and_read(page, timeout_ms)
                return detect_login_form(html, page.url), page.url
            finally:
                await browser.close()
    except Exception as exc:
        if is_missing_chromium(exc):
            raise playwright_launch_error(exc, url=page_url) from exc
        return None, page_url


async def perform_login(
    page_url: str,
    credentials: Credentials,
    *,
    user_agent: str,
    timeout: float,
) -> dict:
    """Fill and submit the login form at `page_url` with a real headless browser.

    Returns the resulting Playwright storage_state (cookies + origins) on
    success. Raises AuthenticationFailedError if a login form is still
    present afterwards — the only generic, site-agnostic signal available
    that the credentials were rejected.
    """
    configure_playwright_browsers_path()
    timeout_ms = int(timeout * 1000)
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                context = await browser.new_context(user_agent=user_agent)
                page = await context.new_page()
                await safe_goto(page, page_url, timeout_ms)
                html = await _settle_and_read(page, timeout_ms)
                form = detect_login_form(html, page.url)
                if form is None:
                    raise AuthenticationFailedError(
                        f"Форма входа не найдена на странице {page_url}."
                    )
                form_scope = f'form:has([name="{form.password_field}"])'
                await page.fill(f'{form_scope} [name="{form.username_field}"]', credentials.username)
                await page.fill(f'{form_scope} [name="{form.password_field}"]', credentials.password)
                if not await _click_submit(page, form_scope):
                    await page.press(f'{form_scope} [name="{form.password_field}"]', "Enter")
                # Some platforms show the rejection reason as a transient
                # state (e.g. GetCourse briefly relabels the submit button
                # itself, then reverts it a couple of seconds later) — grab
                # it now, before the longer settle-and-check wait below
                # would let it disappear again.
                await page.wait_for_timeout(1500)
                site_message = _extract_form_error(await _safe_content(page), form.password_field)
                try:
                    await page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
                except PlaywrightTimeoutError:
                    pass
                html_after = await _safe_content(page)
                if detect_login_form(html_after, page.url) is not None:
                    if site_message is None:
                        site_message = _extract_form_error(html_after, form.password_field)
                    detail = f" Сообщение сайта: «{site_message}»." if site_message else ""
                    raise AuthenticationFailedError(
                        "Форма входа всё ещё отображается после отправки данных — "
                        f"логин или пароль, скорее всего, неверны.{detail}"
                    )
                return await context.storage_state()
            finally:
                await browser.close()
    except AuthenticationError:
        raise
    except AcquisitionError:
        raise
    except Exception as exc:
        if is_missing_chromium(exc):
            raise playwright_launch_error(exc, url=page_url) from exc
        raise AuthenticationFailedError(f"Попытка входа не удалась для {page_url}: {exc}") from exc


async def _click_submit(page, scope: str, timeout_ms: int = 5000) -> bool:
    for selector in _SUBMIT_SELECTORS:
        # Scoped to the login form itself, and only visible candidates —
        # an unscoped "button" can match an unrelated, hidden element
        # elsewhere on the page (e.g. a modal's close button), which then
        # hangs waiting to become clickable instead of ever succeeding.
        locator = page.locator(f"{scope} {selector}:visible")
        if await locator.count() > 0:
            await locator.first.click(timeout=timeout_ms)
            return True
    return False


class CliCredentialProvider:
    """Prompts for a login/password pair on the terminal."""

    async def request(self, context: LoginContext) -> Credentials | None:
        import asyncio

        print(f"\nТребуется вход: {context.url}")
        print("Нажмите Enter с пустым логином, чтобы пропустить и остановить задачу.")
        username = (await asyncio.to_thread(input, "Логин / email: ")).strip()
        if not username:
            return None
        password = await asyncio.to_thread(getpass.getpass, "Пароль: ")
        if not password:
            return None
        return Credentials(username=username, password=password)
