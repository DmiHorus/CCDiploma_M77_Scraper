from __future__ import annotations

import pytest

from ai_web_scraper.acquisition.auth import (
    AuthenticationFailedError,
    CliCredentialProvider,
    Credentials,
    LoginContext,
    LoginFormInfo,
    _extract_form_error,
    _safe_content,
    cookies_from_storage_state,
    detect_login_form,
    perform_login,
    probe_login_form,
)
from tests.conftest import read_fixture


# --- detect_login_form: based on real page signals, not assumption -------


def test_detects_a_real_login_form() -> None:
    html = read_fixture("login_page.html")
    form = detect_login_form(html, "https://university.zerocoder.ru/cms/system/login")
    assert form is not None
    assert form.username_field == "email"
    assert form.password_field == "password"
    assert form.extra_fields == {"csrf_token": "tok-123"}
    assert form.action.endswith("/cms/system/login")


def test_ordinary_article_page_has_no_login_form() -> None:
    html = read_fixture("static_article.html")
    assert detect_login_form(html, "https://example.com/lesson") is None


def test_nav_link_mentioning_login_is_not_a_login_form() -> None:
    html = """<!doctype html><html><body>
    <nav><a href="/login">Login</a></nav>
    <article><h1>Public lesson</h1><p>Freely readable content.</p></article>
    </body></html>"""
    assert detect_login_form(html, "https://example.com/lesson") is None


def test_password_only_form_is_not_treated_as_login() -> None:
    # A "change password" form has a password field but no username/email
    # field next to it — must not be mistaken for a login gate.
    html = """<!doctype html><html><body>
    <form action="/account/change-password" method="post">
      <input type="hidden" name="token" value="x">
      <input type="password" name="new_password">
      <input type="password" name="confirm_password">
      <button type="submit">Change password</button>
    </form>
    </body></html>"""
    assert detect_login_form(html, "https://example.com/account") is None


def test_empty_html_has_no_login_form() -> None:
    assert detect_login_form("", "https://example.com/") is None


# --- _extract_form_error: surface the site's own reason for a failure -----


def test_extract_form_error_finds_a_named_error_element() -> None:
    html = """<!doctype html><html><body>
    <form><input type="password" name="password"><p class="alert-error">Неверный логин или пароль</p></form>
    </body></html>"""
    assert _extract_form_error(html, "password") == "Неверный логин или пароль"


def test_extract_form_error_finds_the_error_relabeled_onto_the_submit_button() -> None:
    # GetCourse-style behaviour: no separate error element, the site
    # rewrites the submit button's own label instead.
    html = """<!doctype html><html><body>
    <form>
      <input type="password" name="password">
      <button class="btn btn-success btn-error">Неверный пароль</button>
    </form>
    </body></html>"""
    assert _extract_form_error(html, "password") == "Неверный пароль"


def test_extract_form_error_ignores_matches_outside_the_login_form() -> None:
    # A hint-matching element elsewhere on the page (nav badge, cookie
    # banner, unrelated widget) must not be picked up instead of the
    # form's own state.
    html = """<!doctype html><html><body>
    <div class="notice">Unrelated site-wide notice</div>
    <form><input type="password" name="password"></form>
    </body></html>"""
    assert _extract_form_error(html, "password") is None


def test_extract_form_error_returns_none_when_nothing_matches() -> None:
    html = read_fixture("login_page.html")
    assert _extract_form_error(html, "password") is None


def test_extract_form_error_returns_none_without_a_matching_password_field() -> None:
    html = """<!doctype html><html><body><form></form></body></html>"""
    assert _extract_form_error(html, "password") is None


# --- cookies_from_storage_state --------------------------------------------


def test_cookies_from_storage_state_builds_httpx_jar() -> None:
    state = {
        "cookies": [
            {"name": "session", "value": "abc123", "domain": "university.zerocoder.ru", "path": "/"},
        ],
        "origins": [],
    }
    jar = cookies_from_storage_state(state)
    assert jar.get("session", domain="university.zerocoder.ru") == "abc123"


def test_cookies_from_storage_state_handles_missing_cookies_key() -> None:
    jar = cookies_from_storage_state({})
    assert list(jar.items()) == []


# --- _safe_content: page.content() during navigation must not crash -------


class _FlakyContentPage:
    def __init__(self, fail_times: int, html: str) -> None:
        self._fail_times = fail_times
        self._html = html
        self.calls = 0

    async def content(self) -> str:
        self.calls += 1
        if self.calls <= self._fail_times:
            raise Exception("Unable to retrieve content because the page is navigating and changing the content.")
        return self._html

    async def wait_for_timeout(self, timeout: float) -> None:
        return None


@pytest.mark.asyncio
async def test_safe_content_retries_through_a_mid_navigation_error() -> None:
    page = _FlakyContentPage(fail_times=2, html="<html>settled</html>")
    assert await _safe_content(page) == "<html>settled</html>"
    assert page.calls == 3


@pytest.mark.asyncio
async def test_safe_content_gives_up_and_returns_empty_after_persistent_failures() -> None:
    page = _FlakyContentPage(fail_times=99, html="<html>never seen</html>")
    assert await _safe_content(page) == ""


# --- perform_login (fake Playwright, no real browser) ----------------------


class _FakeLocator:
    def __init__(self, page: "_FakePage", selector: str) -> None:
        self._page = page
        self._selector = selector

    async def count(self) -> int:
        return 1

    @property
    def first(self) -> "_FakeLocator":
        return self

    async def click(self, **kwargs) -> None:
        self._page.last_clicked_selector = self._selector
        self._page.submit()


class _FakePage:
    """Simulates a page with two independent transitions:

    - "settle" (wait_for_load_state / wait_for_selector): the page finishes
      its own JS render pass — a lazily-mounted login form would now exist.
    - "submit" (a click or Enter key on the password field): the form was
      sent to the server.
    """

    def __init__(self, initial: str, settled: str, after_submit: str, start_url: str) -> None:
        self._initial = initial
        self._settled_html = settled
        self._after_submit_html = after_submit
        self._settled = False
        self._submitted = False
        self.url = start_url
        self.filled: dict[str, str] = {}
        self.last_clicked_selector: str | None = None

    def submit(self) -> None:
        self._submitted = True

    async def goto(self, url: str, **kwargs) -> None:
        self.url = url

    async def content(self) -> str:
        if self._submitted:
            return self._after_submit_html
        if self._settled:
            return self._settled_html
        return self._initial

    async def fill(self, selector: str, value: str) -> None:
        self.filled[selector] = value

    async def press(self, selector: str, key: str) -> None:
        self.submit()

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector)

    async def wait_for_load_state(self, *args, **kwargs) -> None:
        return None

    async def wait_for_selector(self, selector: str, timeout: float | None = None) -> None:
        self._settled = True

    async def wait_for_function(self, expression: str, timeout: float | None = None) -> None:
        self._settled = True

    async def wait_for_timeout(self, timeout: float) -> None:
        return None


class _FakeContext:
    def __init__(self, page: _FakePage, state: dict) -> None:
        self._page = page
        self._state = state
        self.closed = False

    async def new_page(self) -> _FakePage:
        return self._page

    async def storage_state(self) -> dict:
        return self._state

    async def close(self) -> None:
        self.closed = True


class _FakeBrowser:
    def __init__(self, context: _FakeContext) -> None:
        self._context = context
        self.closed = False

    async def new_context(self, **kwargs) -> _FakeContext:
        return self._context

    async def close(self) -> None:
        self.closed = True


class _FakeChromium:
    def __init__(self, browser: _FakeBrowser) -> None:
        self._browser = browser

    async def launch(self, **kwargs) -> _FakeBrowser:
        return self._browser


class _FakePlaywright:
    def __init__(self, chromium: _FakeChromium) -> None:
        self.chromium = chromium

    async def __aenter__(self) -> "_FakePlaywright":
        return self

    async def __aexit__(self, *exc_info) -> bool:
        return False


def _install_fake_playwright(
    monkeypatch,
    initial: str,
    state: dict,
    start_url: str,
    *,
    settled: str | None = None,
    after_submit: str | None = None,
):
    page = _FakePage(
        initial,
        settled if settled is not None else initial,
        after_submit if after_submit is not None else initial,
        start_url,
    )
    context = _FakeContext(page, state)
    browser = _FakeBrowser(context)
    chromium = _FakeChromium(browser)

    def factory():
        return _FakePlaywright(chromium)

    monkeypatch.setattr("ai_web_scraper.acquisition.auth.async_playwright", factory)
    return page, context


@pytest.mark.asyncio
async def test_perform_login_success_fills_form_and_returns_storage_state(monkeypatch) -> None:
    login_html = read_fixture("login_page.html")
    success_html = "<!doctype html><html><body><p>Welcome back</p></body></html>"
    state = {"cookies": [{"name": "session", "value": "ok", "domain": "example.com", "path": "/"}], "origins": []}
    page, context = _install_fake_playwright(
        monkeypatch, login_html, state, "https://example.com/login", after_submit=success_html
    )

    result = await perform_login(
        "https://example.com/login",
        Credentials(username="bob", password="secret"),
        user_agent="test-agent",
        timeout=5,
    )

    assert result == state
    assert page.filled['form:has([name="password"]) [name="email"]'] == "bob"
    assert page.filled['form:has([name="password"]) [name="password"]'] == "secret"
    assert context.closed is False  # only the browser is closed, not the context directly


@pytest.mark.asyncio
async def test_perform_login_scopes_the_submit_click_to_the_login_form(monkeypatch) -> None:
    # Regression test: an earlier version clicked an unscoped `page.locator
    # ("button")`, which on the real site matched an unrelated, hidden
    # element (a modal's close button) elsewhere on the page and hung for
    # the full timeout instead of ever clicking the actual submit button.
    login_html = read_fixture("login_page.html")
    success_html = "<!doctype html><html><body><p>Welcome back</p></body></html>"
    page, _ = _install_fake_playwright(
        monkeypatch, login_html, {"cookies": [], "origins": []}, "https://example.com/login", after_submit=success_html
    )

    await perform_login(
        "https://example.com/login",
        Credentials(username="bob", password="secret"),
        user_agent="test-agent",
        timeout=5,
    )

    assert page.last_clicked_selector is not None
    assert page.last_clicked_selector.startswith('form:has([name="password"])')
    assert ":visible" in page.last_clicked_selector


@pytest.mark.asyncio
async def test_perform_login_raises_when_login_form_still_present(monkeypatch) -> None:
    login_html = read_fixture("login_page.html")
    # Wrong credentials: the site re-renders the same login page.
    _install_fake_playwright(monkeypatch, login_html, {}, "https://example.com/login")

    with pytest.raises(AuthenticationFailedError):
        await perform_login(
            "https://example.com/login",
            Credentials(username="bob", password="wrong"),
            user_agent="test-agent",
            timeout=5,
        )


@pytest.mark.asyncio
async def test_perform_login_surfaces_the_sites_own_error_message(monkeypatch) -> None:
    login_html = read_fixture("login_page.html")
    rejected_html = login_html.replace(
        "<button type=\"submit\">Log in</button>",
        '<button type="submit">Log in</button>'
        '<p class="form-error">Неверный логин или пароль</p>',
    )
    _install_fake_playwright(monkeypatch, login_html, {}, "https://example.com/login", after_submit=rejected_html)

    with pytest.raises(AuthenticationFailedError) as excinfo:
        await perform_login(
            "https://example.com/login",
            Credentials(username="bob", password="wrong"),
            user_agent="test-agent",
            timeout=5,
        )
    assert "Неверный логин или пароль" in str(excinfo.value)


@pytest.mark.asyncio
async def test_perform_login_raises_when_no_form_found_at_all(monkeypatch) -> None:
    blank_html = "<!doctype html><html><body>Nothing here</body></html>"
    _install_fake_playwright(monkeypatch, blank_html, {}, "https://example.com/login")

    with pytest.raises(AuthenticationFailedError):
        await perform_login(
            "https://example.com/login",
            Credentials(username="bob", password="secret"),
            user_agent="test-agent",
            timeout=5,
        )


@pytest.mark.asyncio
async def test_perform_login_waits_for_a_lazily_rendered_form(monkeypatch) -> None:
    # Regression test for the real-world bug: the page's <form> exists in
    # the initial DOM but with zero <input> elements — the platform mounts
    # the actual fields via JavaScript only once the page "settles".
    bare_shell = "<!doctype html><html><body><form action=\"/cms/system/login\"></form></body></html>"
    login_html = read_fixture("login_page.html")
    success_html = "<!doctype html><html><body><p>Welcome back</p></body></html>"
    page, _ = _install_fake_playwright(
        monkeypatch,
        bare_shell,
        {"cookies": [], "origins": []},
        "https://example.com/login",
        settled=login_html,
        after_submit=success_html,
    )

    result = await perform_login(
        "https://example.com/login",
        Credentials(username="bob", password="secret"),
        user_agent="test-agent",
        timeout=5,
    )

    assert result == {"cookies": [], "origins": []}
    assert page.filled['form:has([name="password"]) [name="email"]'] == "bob"


@pytest.mark.asyncio
async def test_login_wait_looks_for_fields_not_the_login_url(monkeypatch) -> None:
    """GetCourse already has /login in the URL while the widget is empty.

    Waiting on the URL used to return immediately and miss the fields.
    """
    bare_shell = '<!doctype html><html><body><form action="/cms/system/login"></form></body></html>'
    login_html = read_fixture("login_page.html")
    success_html = "<!doctype html><html><body><p>Welcome back</p></body></html>"
    page, _ = _install_fake_playwright(
        monkeypatch,
        bare_shell,
        {"cookies": [], "origins": []},
        "https://university.zerocoder.ru/cms/system/login?required=true",
        settled=login_html,
        after_submit=success_html,
    )

    await perform_login(
        "https://university.zerocoder.ru/cms/system/login?required=true",
        Credentials(username="bob", password="secret"),
        user_agent="test-agent",
        timeout=5,
    )

    assert page.filled['form:has([name="password"]) [name="email"]'] == "bob"


@pytest.mark.asyncio
async def test_probe_login_form_detects_a_lazily_rendered_form(monkeypatch) -> None:
    bare_shell = "<!doctype html><html><body>Loading…</body></html>"
    login_html = read_fixture("login_page.html")
    _install_fake_playwright(
        monkeypatch,
        bare_shell,
        {},
        "https://example.com/login",
        settled=login_html,
    )

    form, final_url = await probe_login_form(
        "https://example.com/login", user_agent="test-agent", timeout=5
    )

    assert form is not None
    assert form.username_field == "email"
    assert final_url == "https://example.com/login"


@pytest.mark.asyncio
async def test_probe_login_form_returns_none_for_a_public_page(monkeypatch) -> None:
    article_html = read_fixture("static_article.html")
    _install_fake_playwright(monkeypatch, article_html, {}, "https://example.com/lesson")

    form, _ = await probe_login_form(
        "https://example.com/lesson", user_agent="test-agent", timeout=5
    )

    assert form is None


@pytest.mark.asyncio
async def test_probe_login_form_swallows_errors(monkeypatch) -> None:
    def factory():
        raise RuntimeError("playwright is not installed")

    monkeypatch.setattr("ai_web_scraper.acquisition.auth.async_playwright", factory)

    form, final_url = await probe_login_form(
        "https://example.com/lesson", user_agent="test-agent", timeout=5
    )

    assert form is None
    assert final_url == "https://example.com/lesson"


# --- CliCredentialProvider --------------------------------------------------


def _dummy_context() -> LoginContext:
    return LoginContext(
        url="https://example.com/login",
        form=LoginFormInfo(action="/login", username_field="email", password_field="password"),
    )


@pytest.mark.asyncio
async def test_cli_provider_returns_none_when_username_left_empty(monkeypatch) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    provider = CliCredentialProvider()
    assert await provider.request(_dummy_context()) is None


@pytest.mark.asyncio
async def test_cli_provider_returns_none_when_password_left_empty(monkeypatch) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": "bob")
    monkeypatch.setattr("ai_web_scraper.acquisition.auth.getpass.getpass", lambda prompt="": "")
    provider = CliCredentialProvider()
    assert await provider.request(_dummy_context()) is None


@pytest.mark.asyncio
async def test_cli_provider_collects_credentials(monkeypatch) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": "bob")
    monkeypatch.setattr("ai_web_scraper.acquisition.auth.getpass.getpass", lambda prompt="": "secret")
    provider = CliCredentialProvider()
    result = await provider.request(_dummy_context())
    assert result == Credentials(username="bob", password="secret")
