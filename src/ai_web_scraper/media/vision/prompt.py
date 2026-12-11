from __future__ import annotations

import json
import re

from ai_web_scraper.models import (
    CodeBlock,
    ContentBlock,
    Document,
    ImageReference,
    MediaAsset,
    VisionResult,
)

VLM_PROMPT = """You are analyzing an image extracted from educational material.

Your task is to describe only information that is visibly supported by
the image and supplied context.

Inputs:
- image
- OCR text: {ocr_text}
- original alt text: {alt}
- original caption: {caption}
- surrounding document text: {surrounding}

Write JSON field values in the same language as the surrounding document
text. Do not translate labels, identifiers, or numbers copied from the image.
Do not rewrite the lesson text.

For diagrams:
1. Identify the type of diagram.
2. Identify visible components.
3. Describe explicitly visible relationships and direction of connections.
4. Preserve terminology from the image.
5. Preserve numerical values exactly.
6. Do not infer relationships that are not visually supported.
7. If text is unreadable or ambiguous, explicitly mark it as uncertain.
8. Do not replace the image with your description.

For charts:
1. Identify axes and units.
2. Identify series/categories.
3. Report visible trends.
4. Preserve values exactly where readable.
5. Do not extrapolate beyond the displayed data.

Return JSON only:
{{
  "type": "...",
  "description": "...",
  "visible_text": [],
  "relationships": [],
  "uncertainties": []
}}
"""


def build_prompt(document: Document, asset: MediaAsset) -> str:
    ocr_text = asset.ocr.text if asset.ocr and asset.ocr.text else "(none)"
    if asset.svg_text:
        ocr_text = f"{ocr_text}\nSVG text:\n{asset.svg_text}"
    return VLM_PROMPT.format(
        ocr_text=ocr_text,
        alt=asset.original_alt or "(none)",
        caption=asset.original_caption or "(none)",
        surrounding=surrounding_text(document, asset.id) or asset.context_hint or "(none)",
    )


def surrounding_text(document: Document, asset_id: str) -> str:
    parts: list[str] = []
    for index, block in enumerate(document.blocks):
        if not isinstance(block, ImageReference) or block.asset_id != asset_id:
            continue
        for look in range(max(0, index - 2), index):
            text = _block_text(document.blocks[look])
            if text:
                parts.append(text)
        for look in range(index + 1, min(len(document.blocks), index + 3)):
            text = _block_text(document.blocks[look])
            if text:
                parts.append(text)
        break
    return "\n".join(parts)[:1500]


def parse_vision_json(raw: str, model_name: str) -> VisionResult:
    payload = _extract_json(raw)
    if payload is None:
        return VisionResult(
            model=model_name,
            description=(raw or "").strip()[:2000],
            uncertainties=["Model did not return valid JSON."],
        )
    visible = payload.get("visible_text") or []
    relations = payload.get("relationships") or []
    uncertain = payload.get("uncertainties") or []
    if isinstance(visible, str):
        visible = [visible]
    if isinstance(relations, str):
        relations = [relations]
    if isinstance(uncertain, str):
        uncertain = [uncertain]
    description = str(payload.get("description") or "").strip()
    if not description:
        description = (raw or "").strip()[:2000]
        uncertain = list(uncertain) + ["JSON had an empty description."]
    return VisionResult(
        model=model_name,
        type=str(payload["type"]) if payload.get("type") else None,
        description=description,
        visible_text=[str(item) for item in visible if item],
        relationships=[str(item) for item in relations if item],
        uncertainties=[str(item) for item in uncertain if item],
    )


def _extract_json(raw: str) -> dict | None:
    if not raw:
        return None
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _block_text(block: ContentBlock) -> str:
    if isinstance(block, ImageReference):
        return ""
    if hasattr(block, "text"):
        return str(getattr(block, "text") or "")
    if isinstance(block, CodeBlock):
        return block.code
    return ""
