from __future__ import annotations

import os

from ai_web_scraper.acquisition.playwright_runtime import (
    configure_playwright_browsers_path,
    is_missing_chromium,
    playwright_launch_error,
)
from ai_web_scraper.exceptions import AcquisitionError


def test_sandbox_browsers_path_is_replaced(monkeypatch, tmp_path) -> None:
    sandbox = tmp_path / "cursor-sandbox-cache" / "abc" / "playwright"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(sandbox))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    path = configure_playwright_browsers_path()
    assert path == tmp_path / "cache" / "ms-playwright"
    assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == str(path)
    assert path.is_dir()


def test_custom_browsers_path_is_kept(monkeypatch, tmp_path) -> None:
    custom = tmp_path / "browsers"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(custom))
    path = configure_playwright_browsers_path()
    assert path == custom
    assert custom.is_dir()


def test_missing_chromium_error_asks_to_install() -> None:
    exc = RuntimeError(
        "Executable doesn't exist at /tmp/playwright/chrome-headless-shell. "
        "Please run playwright install"
    )
    assert is_missing_chromium(exc)
    wrapped = playwright_launch_error(exc, url="https://example.com/lesson")
    assert isinstance(wrapped, AcquisitionError)
    assert "uv run playwright install chromium" in str(wrapped)
