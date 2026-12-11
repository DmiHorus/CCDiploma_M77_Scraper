"""Keep Playwright browsers in a stable user cache, not Cursor's sandbox TMP."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ai_web_scraper.exceptions import AcquisitionError

_SANDBOX_MARKER = "cursor-sandbox-cache"
_INSTALL_HINT = (
    "Chromium для Playwright не установлен. "
    "В корне проекта выполните: uv run playwright install chromium"
)


def default_browsers_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def configure_playwright_browsers_path() -> Path:
    """Point Playwright at a durable cache if the env path is a sandbox or empty."""
    preferred = default_browsers_dir()
    current = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if current == "0":
        return Path(current)
    if current and _SANDBOX_MARKER not in current.replace("\\", "/"):
        path = Path(current)
        path.mkdir(parents=True, exist_ok=True)
        return path
    preferred.mkdir(parents=True, exist_ok=True)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(preferred)
    return preferred


def chromium_is_installed() -> bool:
    root = configure_playwright_browsers_path()
    if current := os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip():
        if current != "0":
            root = Path(current)
    if not root.is_dir():
        return False
    return any(root.glob("chromium*"))


def is_missing_chromium(exc: BaseException) -> bool:
    text = str(exc).lower()
    return (
        "executable doesn't exist" in text
        or "playwright install" in text
        or "browser has not been installed" in text
    )


def playwright_launch_error(exc: BaseException, *, url: str | None = None) -> AcquisitionError:
    prefix = f"Playwright не смог открыть {url}: " if url else "Playwright не смог запустить браузер: "
    if is_missing_chromium(exc):
        return AcquisitionError(f"{prefix}{_INSTALL_HINT}")
    return AcquisitionError(f"{prefix}{exc}")
