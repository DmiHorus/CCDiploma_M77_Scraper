from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ai_web_scraper.acquisition.playwright_runtime import (
    configure_playwright_browsers_path,
    playwright_launch_error,
)
from ai_web_scraper.config import FetchConfig
from ai_web_scraper.exceptions import AcquisitionError
from ai_web_scraper.models import FetchResult

SCROLL_JS = """
async () => {
    const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    const height = () => document.body ? document.body.scrollHeight : 0;
    let previous = 0;
    for (let i = 0; i < 12; i++) {
        window.scrollBy(0, window.innerHeight || 800);
        await delay(250);
        const current = height();
        if (current <= previous && i > 2) {
            break;
        }
        previous = current;
    }
    window.scrollTo(0, 0);
    await delay(200);
}
"""


async def safe_goto(page, url: str, timeout_ms: int):
    """Navigate without blocking forever on a page that never reaches 'load'.

    LMS shells often keep connections open, so wait_until=domcontentloaded
    hits the full timeout even after the HTML is already there.
    """
    from playwright.async_api import TimeoutError as PlaywrightTimeout

    response = await page.goto(url, wait_until="commit", timeout=timeout_ms)
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 15000))
    except PlaywrightTimeout:
        pass
    return response


async def fetch_browser(url: str, config: FetchConfig) -> FetchResult:
    try:
        from playwright.async_api import TimeoutError as PlaywrightTimeout
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise AcquisitionError(
            "Playwright is not installed. Run: uv sync && uv run playwright install chromium"
        ) from exc

    configure_playwright_browsers_path()
    timeout_ms = int(config.timeout * 1000)
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context_kwargs: dict = {"user_agent": config.user_agent}
            if config.storage_state:
                state_path = Path(config.storage_state)
                if state_path.is_file():
                    context_kwargs["storage_state"] = str(state_path)
            context = await browser.new_context(**context_kwargs)
            page = await context.new_page()
            try:
                response = await safe_goto(page, url, timeout_ms)
                try:
                    await page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
                except PlaywrightTimeout:
                    pass
                try:
                    await page.evaluate(SCROLL_JS)
                except Exception:
                    pass
                html = await page.content()
                status = response.status if response is not None else None
                final_url = page.url
            finally:
                await context.close()
                await browser.close()
    except AcquisitionError:
        raise
    except Exception as exc:
        raise playwright_launch_error(exc, url=url) from exc

    if not html.strip():
        raise AcquisitionError(f"Playwright returned empty HTML for {url}")

    return FetchResult(
        url=url,
        final_url=final_url,
        html=html,
        method="playwright",
        retrieved_at=datetime.now(UTC),
        status_code=status,
    )
