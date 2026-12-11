from __future__ import annotations

from ai_web_scraper.log import stage, stage_warning


def extract_with_trafilatura(html: str, url: str) -> str | None:
    """Return main-content HTML, or None if Trafilatura is missing/empty."""
    try:
        import trafilatura
    except ImportError:
        stage_warning("EXTRACT", "Trafilatura is not installed")
        return None

    try:
        extracted = trafilatura.extract(
            html,
            url=url,
            output_format="html",
            include_links=True,
            include_tables=True,
            include_images=True,
            include_comments=False,
            favor_recall=True,
        )
    except TypeError:
        extracted = trafilatura.extract(
            html,
            url=url,
            include_links=True,
            include_tables=True,
            include_images=True,
        )
        if extracted and not extracted.lstrip().startswith("<"):
            extracted = f"<article>{extracted}</article>"
    except Exception as exc:
        stage_warning("EXTRACT", f"Trafilatura failed for {url}: {exc}")
        return None

    if not extracted or not str(extracted).strip():
        return None
    stage("EXTRACT", f"Trafilatura: {len(extracted):,} chars")
    return str(extracted)
