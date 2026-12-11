from __future__ import annotations

from datetime import UTC, datetime

import httpx

from ai_web_scraper.acquisition.html_signals import looks_like_html
from ai_web_scraper.config import FetchConfig
from ai_web_scraper.exceptions import AcquisitionError
from ai_web_scraper.models import FetchResult

DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8,de;q=0.7",
}


async def fetch_http(
    url: str,
    config: FetchConfig,
    client: httpx.AsyncClient | None = None,
) -> FetchResult:
    headers = {**DEFAULT_HEADERS, "User-Agent": config.user_agent}
    timeout = httpx.Timeout(config.timeout)

    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout,
            headers=headers,
        )

    try:
        response = await client.get(url, headers=headers, timeout=timeout)
        response.raise_for_status()
        html = response.text
        content_type = response.headers.get("content-type")
        if not looks_like_html(html, content_type):
            raise AcquisitionError(
                f"HTTP response for {url} is not HTML (content-type={content_type})"
            )
        return FetchResult(
            url=url,
            final_url=str(response.url),
            html=html,
            method="httpx",
            retrieved_at=datetime.now(UTC),
            status_code=response.status_code,
        )
    except httpx.HTTPError as exc:
        raise AcquisitionError(f"HTTP fetch failed for {url}: {exc}") from exc
    finally:
        if owns_client:
            await client.aclose()
