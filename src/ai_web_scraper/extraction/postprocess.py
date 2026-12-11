"""Block-level cleanup applied after the DOM walk: drop LMS chrome and tidy lists/paragraphs."""

from __future__ import annotations

from ai_web_scraper.extraction.cleaning import (
    CHROME_PHRASES,
    DROP_SECTION_HEADINGS,
    is_av_href,
    is_student_address,
    is_widget_json,
    normalize_heading,
    squash_whitespace,
)
from ai_web_scraper.models import (
    ContentBlock,
    HeadingBlock,
    ImageReference,
    ListBlock,
    ParagraphBlock,
    TableBlock,
)


def merge_split_lists(blocks: list[ContentBlock]) -> list[ContentBlock]:
    merged: list[ContentBlock] = []
    for block in blocks:
        if (
            merged
            and isinstance(block, ListBlock)
            and isinstance(merged[-1], ListBlock)
            and block.ordered == merged[-1].ordered
            and len(block.items) == 1
        ):
            merged[-1] = ListBlock(
                ordered=block.ordered,
                items=[*merged[-1].items, *block.items],
            )
        else:
            merged.append(block)
    return merged

def filter_chrome_blocks(blocks: list[ContentBlock]) -> list[ContentBlock]:
    kept: list[ContentBlock] = []
    seen_images: set[str] = set()
    for block in blocks:
        if isinstance(block, (ParagraphBlock, HeadingBlock)):
            text = getattr(block, "text", "") or ""
            if is_student_address(text) or is_widget_json(text):
                continue
            if _normalize_phrase(text) in CHROME_PHRASES:
                continue
            if "javascript:void" in text:
                continue
            if _is_punctuation_noise(text):
                continue
            if text.strip().isdigit() and len(text.strip()) <= 3:
                continue
            if _is_av_text(text):
                continue
        if isinstance(block, ListBlock) and _is_chrome_list(block):
            continue
        if isinstance(block, TableBlock) and _is_chrome_table(block):
            continue
        if isinstance(block, ImageReference):
            if block.asset_id in seen_images:
                continue
            seen_images.add(block.asset_id)
        kept.append(block)
    return kept

def drop_non_lesson_sections(blocks: list[ContentBlock]) -> list[ContentBlock]:
    """Drop LMS recap/widget sections without swallowing the rest of the lesson.

    GetCourse often marks «Что мы умеем» as <h1> while the real lesson
    («Результат дня», «Теория на сегодня») uses <h2>/f-header. Skipping
    until a heading of the same or higher level would delete the whole
    lesson body until the next h1 (e.g. «Дополнительные материалы»).
    These blocks are siblings, not nested, so a dropped heading ends at
    the next heading that is not itself on the drop list.
    """
    kept: list[ContentBlock] = []
    skipping = False
    for block in blocks:
        if isinstance(block, HeadingBlock):
            key = normalize_heading(block.text)
            if key in DROP_SECTION_HEADINGS:
                skipping = True
                continue
            skipping = False
        elif skipping:
            continue
        kept.append(block)
    return kept

def merge_adjacent_paragraphs(blocks: list[ContentBlock]) -> list[ContentBlock]:
    merged: list[ContentBlock] = []
    for block in blocks:
        if (
            merged
            and isinstance(block, ParagraphBlock)
            and isinstance(merged[-1], ParagraphBlock)
            and len(block.text) < 40
            and not merged[-1].text.endswith((".", "!", "?", ":", ";"))
        ):
            merged[-1] = ParagraphBlock(text=f"{merged[-1].text} {block.text}")
        elif isinstance(block, ParagraphBlock) and not block.text.strip():
            continue
        else:
            merged.append(block)
    return merged


def _is_av_text(text: str) -> bool:
    lowered = text.lower()
    if "встроенный медиафайл" in lowered:
        return True
    if is_av_href(text):
        return True
    return any(
        marker in lowered
        for marker in (
            "youtube.com/embed",
            "/sign-player/",
            "gceuproxy.com",
            "player.vimeo.com",
        )
    )


def _is_punctuation_noise(text: str) -> bool:
    stripped = "".join(ch for ch in text if ch.isalnum())
    return not stripped and len(text.strip()) <= 12


def _normalize_phrase(text: str) -> str:
    return normalize_heading(text)


def _is_chrome_list(block: ListBlock) -> bool:
    if not block.items:
        return True
    chrome = 0
    for item in block.items:
        text = squash_whitespace(item.text or "")
        if not text or "javascript:void" in text or text.isdigit() or _normalize_phrase(text) in CHROME_PHRASES:
            chrome += 1
    return chrome == len(block.items)


def _is_chrome_table(block: TableBlock) -> bool:
    cells = [_normalize_phrase(cell) for cell in block.headers]
    for row in block.rows:
        cells.extend(_normalize_phrase(cell) for cell in row)
    blob = " ".join(cell for cell in cells if cell)
    if not blob:
        return True
    if "предыдущий урок" in blob and "следующий урок" in blob:
        return True
    return blob in CHROME_PHRASES
