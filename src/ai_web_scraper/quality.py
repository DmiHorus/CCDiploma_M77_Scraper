from __future__ import annotations

from pathlib import Path

from PIL import Image, UnidentifiedImageError

from ai_web_scraper.log import stage_warning
from ai_web_scraper.models import (
    CodeBlock,
    Document,
    FormulaBlock,
    HeadingBlock,
    ImageReference,
    TableBlock,
)

DEFAULT_LOSS_THRESHOLD = 0.5


def extracted_text(document: Document) -> str:
    parts: list[str] = []
    if document.title:
        parts.append(document.title)
    for block in document.blocks:
        if isinstance(block, ImageReference):
            continue
        if isinstance(block, CodeBlock):
            parts.append(block.code)
        elif isinstance(block, TableBlock):
            parts.extend(block.headers)
            for row in block.rows:
                parts.extend(row)
        elif isinstance(block, FormulaBlock):
            parts.append(block.latex)
        elif hasattr(block, "text"):
            parts.append(getattr(block, "text") or "")
        elif hasattr(block, "items"):
            for item in block.items:
                parts.append(getattr(item, "text", "") or "")
    return "\n".join(parts)


def check_document(document: Document, *, loss_threshold: float = DEFAULT_LOSS_THRESHOLD) -> list[str]:
    warnings: list[str] = []
    text = extracted_text(document).strip()
    if not document.blocks or not text:
        warnings.append("Document is empty after extraction.")

    candidate = int(document.metadata.get("candidate_text_chars") or 0)
    extracted = len(text)
    if candidate > 200 and extracted < candidate * (1 - loss_threshold):
        removed = int(round(100 * (1 - extracted / candidate)))
        message = (
            f"В конспект попало меньше текста, чем на странице (отсеяно {removed}%). "
            "Проверьте Markdown — часть урока могла не сохраниться."
        )
        stage_warning("EXTRACT", message)
        warnings.append(message)

    headings = [b.level for b in document.blocks if isinstance(b, HeadingBlock)]
    previous = 0
    for level in headings:
        if previous and level > previous + 1:
            warnings.append(f"Heading order jumps from h{previous} to h{level}.")
            break
        previous = level

    if document.metadata.get("raw_link_count") and not document.metadata.get("extracted_link_count"):
        warnings.append("Links from the source page were not preserved.")
    if int(document.metadata.get("source_pre_count") or 0) > 0 and int(
        document.metadata.get("extracted_code_blocks") or 0
    ) == 0:
        warnings.append("Блоки кода со страницы не попали в конспект.")
    return warnings


def check_outputs(output_root: Path, slug: str, document: Document) -> list[str]:
    warnings: list[str] = []
    markdown = output_root / "MD" / f"{slug}.md"
    if not markdown.is_file() or markdown.stat().st_size == 0:
        warnings.append("Markdown output is missing or empty.")
        return warnings
    for asset in document.media:
        path = asset.local_filename or asset.svg_original
        if not path or asset.skipped:
            continue
        file_path = output_root / path
        if "assets/" not in path.replace("\\", "/"):
            warnings.append(f"Broken Markdown image path: {path}")
            continue
        if not file_path.is_file():
            warnings.append(f"Referenced media file is missing: {path}")
            continue
        if file_path.suffix.lower() == ".png":
            try:
                with Image.open(file_path) as image:
                    if image.size[0] < 1 or image.size[1] < 1:
                        warnings.append(f"Invalid image dimensions: {path}")
            except (UnidentifiedImageError, OSError) as exc:
                warnings.append(f"Image cannot be decoded ({path}): {exc}")
    return warnings


def check_pdf(pdf_path: Path) -> list[str]:
    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        return ["PDF file is missing or empty."]
    return []
