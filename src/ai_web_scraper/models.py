from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class HeadingBlock(BaseModel):
    type: Literal["heading"] = "heading"
    level: int
    text: str


class ParagraphBlock(BaseModel):
    type: Literal["paragraph"] = "paragraph"
    text: str


class ListItem(BaseModel):
    text: str
    children: list[ListBlock] = Field(default_factory=list)


class ListBlock(BaseModel):
    type: Literal["list"] = "list"
    ordered: bool
    items: list[ListItem]


class QuoteBlock(BaseModel):
    type: Literal["quote"] = "quote"
    text: str


class CodeBlock(BaseModel):
    type: Literal["code"] = "code"
    code: str
    language: str | None = None


class TableBlock(BaseModel):
    type: Literal["table"] = "table"
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    caption: str | None = None


class FormulaBlock(BaseModel):
    type: Literal["formula"] = "formula"
    latex: str
    display: bool = False
    source: Literal["latex", "mathml", "text"] = "latex"


class ImageReference(BaseModel):
    type: Literal["image"] = "image"
    asset_id: str
    alt: str | None = None
    caption: str | None = None


ContentBlock = Annotated[
    HeadingBlock
    | ParagraphBlock
    | ListBlock
    | QuoteBlock
    | CodeBlock
    | TableBlock
    | FormulaBlock
    | ImageReference,
    Field(discriminator="type"),
]


class OcrResult(BaseModel):
    engine: str
    text: str
    boxes: list[dict] | None = None


class VisionResult(BaseModel):
    model: str
    type: str | None = None
    description: str
    visible_text: list[str] = Field(default_factory=list)
    relationships: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class MediaAsset(BaseModel):
    id: str
    source_url: str | None = None
    original_filename: str | None = None
    mime_type: str | None = None
    width: int | None = None
    height: int | None = None
    original_alt: str | None = None
    original_caption: str | None = None
    local_filename: str | None = None
    sha256: str | None = None
    svg_original: str | None = None
    skipped: bool = False
    skip_reason: str | None = None
    image_class: str | None = None
    context_hint: str | None = None
    svg_text: str | None = None
    ocr: OcrResult | None = None
    ai: VisionResult | None = None


class FetchResult(BaseModel):
    url: str
    final_url: str
    html: str
    method: Literal["httpx", "playwright", "cache"]
    retrieved_at: datetime
    status_code: int | None = None
    from_cache: bool = False


class Document(BaseModel):
    source_url: str
    title: str | None = None
    language: str | None = None
    blocks: list[ContentBlock] = Field(default_factory=list)
    media: list[MediaAsset] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)


ListItem.model_rebuild()
ListBlock.model_rebuild()
