from __future__ import annotations

from datetime import datetime
from typing import Any

from ai_web_scraper.models import Document, FetchResult


def build_metadata(
    document: Document,
    fetch: FetchResult,
    *,
    output_dir: str,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    images = []
    for asset in document.media:
        entry: dict[str, Any] = {
            "id": asset.id,
            "file": asset.local_filename,
            "source_url": asset.source_url,
            "sha256": asset.sha256,
            "original_filename": asset.original_filename,
            "mime_type": asset.mime_type,
            "width": asset.width,
            "height": asset.height,
            "original_alt": asset.original_alt,
            "original_caption": asset.original_caption,
            "svg_original": asset.svg_original,
            "image_class": asset.image_class,
            "skipped": asset.skipped,
            "skip_reason": asset.skip_reason,
        }
        if asset.svg_text:
            entry["svg_text"] = asset.svg_text
        if asset.ocr:
            entry["ocr"] = asset.ocr.model_dump()
        if asset.ai:
            entry["ai"] = asset.ai.model_dump()
        images.append(entry)

    return {
        "source_url": document.source_url,
        "final_url": fetch.final_url,
        "title": document.title,
        "language": document.language,
        "retrieved_at": fetch.retrieved_at.isoformat(),
        "fetch_method": fetch.method,
        "from_cache": fetch.from_cache,
        "extractor": document.metadata.get("extractor"),
        "output_dir": output_dir,
        "generated_at": datetime.now(fetch.retrieved_at.tzinfo).isoformat()
        if fetch.retrieved_at.tzinfo
        else datetime.now().isoformat(),
        "warnings": warnings or [],
        "images": images,
        "document": document.metadata,
    }
