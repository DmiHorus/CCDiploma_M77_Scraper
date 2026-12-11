from __future__ import annotations

from dataclasses import dataclass

from ai_web_scraper.log import stage, stage_warning


@dataclass
class Crawl4AIResult:
    cleaned_html: str | None
    markdown: str | None
    char_count: int


_AVAILABLE: bool | None = None


def is_crawl4ai_available() -> bool:
    """Whether the optional crawl4ai package is importable at all.

    Cached: this only reflects the environment, not per-page outcomes, and
    is used to tell "not installed" (expected, already shown in Settings >
    Dependencies) apart from "installed but produced nothing for this page"
    (a real per-page problem worth a warning).
    """
    global _AVAILABLE
    if _AVAILABLE is None:
        try:
            import crawl4ai  # noqa: F401

            _AVAILABLE = True
        except Exception:
            _AVAILABLE = False
    return _AVAILABLE


def extract_with_crawl4ai(html: str, url: str) -> Crawl4AIResult | None:
    """Run Crawl4AI on already-fetched HTML. Never launches a new crawl of the URL."""
    try:
        result = _try_scraping_strategy(html, url)
        if result is not None:
            return result
        return _try_markdown_generator(html, url)
    except Exception as exc:
        stage_warning("EXTRACT", f"Crawl4AI failed for {url}: {exc}")
        return None


def _try_scraping_strategy(html: str, url: str) -> Crawl4AIResult | None:
    strategy = None
    for module_name, attr in (
        ("crawl4ai.content_scraping_strategy", "LXMLWebScrapingStrategy"),
        ("crawl4ai.scraping_strategy", "LXMLWebScrapingStrategy"),
    ):
        try:
            module = __import__(module_name, fromlist=[attr])
            strategy = getattr(module, attr)()
            break
        except Exception:
            continue
    if strategy is None:
        return None

    scraped = None
    for method_name in ("scrap", "scrape"):
        method = getattr(strategy, method_name, None)
        if method is None:
            continue
        try:
            scraped = method(url, html)
            break
        except TypeError:
            try:
                scraped = method(html)
                break
            except Exception:
                continue
        except Exception:
            continue
    if scraped is None:
        return None

    cleaned = getattr(scraped, "cleaned_html", None) or getattr(scraped, "fit_html", None)
    markdown = getattr(scraped, "fit_html", None)
    text = cleaned or ""
    if not text.strip():
        return None
    stage("EXTRACT", f"Crawl4AI: {len(text):,} chars")
    return Crawl4AIResult(cleaned_html=cleaned, markdown=markdown, char_count=len(text))


def _try_markdown_generator(html: str, url: str) -> Crawl4AIResult | None:
    try:
        from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator
    except Exception:
        return None

    generator = DefaultMarkdownGenerator()
    generate = getattr(generator, "generate_markdown", None)
    if generate is None:
        return None
    try:
        md_result = generate(input_html=html, base_url=url)
    except TypeError:
        try:
            md_result = generate(html)
        except Exception:
            return None
    except Exception:
        return None

    raw_md = getattr(md_result, "raw_markdown", None)
    if raw_md is None and isinstance(md_result, str):
        raw_md = md_result
    if not raw_md:
        return None
    stage("EXTRACT", f"Crawl4AI: {len(raw_md):,} chars")
    return Crawl4AIResult(cleaned_html=None, markdown=raw_md, char_count=len(raw_md))
