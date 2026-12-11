from __future__ import annotations

from ai_web_scraper.exceptions import ExtractionError
from ai_web_scraper.extraction.crawl4ai import extract_with_crawl4ai, is_crawl4ai_available
from ai_web_scraper.extraction.dom import DomExtraction, visible_text_length
from ai_web_scraper.extraction.trafilatura import extract_with_trafilatura
from ai_web_scraper.log import stage, stage_warning
from ai_web_scraper.models import CodeBlock, Document


def extract_document(
    html: str,
    url: str,
    *,
    language: str | None = None,
    primary: str = "crawl4ai",
    fallback: str = "trafilatura",
    conservative_cleaning: bool = True,
) -> Document:
    raw_chars = visible_text_length(html)
    source_html = html
    extractor_name = "dom"
    used_trafilatura = False
    crawl_result = None

    if primary == "crawl4ai":
        crawl_result = extract_with_crawl4ai(html, url)
        if crawl_result and crawl_result.cleaned_html:
            source_html = crawl_result.cleaned_html
            extractor_name = "crawl4ai"
        elif crawl_result:
            extractor_name = "crawl4ai+dom"
        elif is_crawl4ai_available():
            # Installed but produced nothing for this specific page — a real
            # per-page issue, unlike the "not installed" case below.
            stage_warning("EXTRACT", "Crawl4AI produced no content for this page; using DOM extractor")
        else:
            stage("EXTRACT", "Crawl4AI is not installed; using DOM extractor")
    elif primary == "trafilatura":
        traf = extract_with_trafilatura(html, url)
        if traf:
            source_html = traf
            extractor_name = "trafilatura"
            used_trafilatura = True
        else:
            stage_warning("EXTRACT", "Trafilatura unavailable or empty; using DOM extractor")

    parsed = DomExtraction(source_html, url, conservative_cleaning=conservative_cleaning)
    title, blocks, media, candidate_chars = parsed.extract()
    embeds = parsed.embeds

    if extractor_name in {"dom", "crawl4ai+dom"}:
        stage("EXTRACT", f"DOM: {candidate_chars:,} chars")

    if not blocks and source_html != html:
        parsed = DomExtraction(html, url, conservative_cleaning=False)
        title, blocks, media, candidate_chars = parsed.extract()
        embeds = parsed.embeds
        extractor_name = "dom"
        stage_warning("EXTRACT", "Primary extractor produced no blocks; used original HTML")

    if not blocks and fallback == "trafilatura" and not used_trafilatura:
        traf = extract_with_trafilatura(html, url)
        if traf:
            parsed = DomExtraction(traf, url, conservative_cleaning=conservative_cleaning)
            title, blocks, media, candidate_chars = parsed.extract()
            embeds = parsed.embeds
            extractor_name = "trafilatura"
            stage("EXTRACT", "Trafilatura fallback produced content")

    if not blocks:
        raise ExtractionError(f"No extractable content found for {url}")

    metadata = {
        "extractor": extractor_name,
        "raw_text_chars": raw_chars,
        "candidate_text_chars": candidate_chars,
        "block_count": len(blocks),
        "media_count": len(media),
        "embeds": embeds,
        "raw_link_count": html.lower().count(" href="),
        "extracted_link_count": sum(1 for block in blocks if "http" in getattr(block, "text", "")),
        "source_pre_count": len(parsed.soup.find_all("pre")) if parsed.soup else html.lower().count("<pre"),
        "extracted_code_blocks": sum(1 for block in blocks if isinstance(block, CodeBlock)),
    }
    if crawl_result is not None:
        metadata["crawl4ai_chars"] = crawl_result.char_count

    return Document(
        source_url=url,
        title=title,
        language=language,
        blocks=blocks,
        media=media,
        metadata=metadata,
    )
