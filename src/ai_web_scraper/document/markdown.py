from __future__ import annotations

from ai_web_scraper.models import (
    CodeBlock,
    ContentBlock,
    Document,
    FormulaBlock,
    HeadingBlock,
    ImageReference,
    ListBlock,
    ListItem,
    MediaAsset,
    ParagraphBlock,
    QuoteBlock,
    TableBlock,
)


def document_to_markdown(document: Document, *, asset_prefix: str = "") -> str:
    assets = {asset.id: asset for asset in document.media}
    lines: list[str] = []
    if document.title:
        lines.append(f"# {document.title}")
        lines.append("")
        if document.blocks and isinstance(document.blocks[0], HeadingBlock):
            first = document.blocks[0]
            if first.text.strip() == document.title.strip():
                blocks = document.blocks[1:]
            else:
                blocks = document.blocks
        else:
            blocks = document.blocks
    else:
        blocks = document.blocks

    for block in blocks:
        chunk = _render_block(block, assets, asset_prefix)
        if chunk:
            lines.append(chunk)
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def _render_block(block: ContentBlock, assets: dict[str, MediaAsset], asset_prefix: str) -> str:
    if isinstance(block, HeadingBlock):
        return f"{'#' * block.level} {block.text}".strip()
    if isinstance(block, ParagraphBlock):
        return block.text
    if isinstance(block, QuoteBlock):
        quoted = "\n".join(f"> {line}" if line else ">" for line in block.text.splitlines())
        return quoted or ">"
    if isinstance(block, CodeBlock):
        fence = "```"
        if "```" in block.code:
            fence = "````"
        lang = block.language or ""
        code = block.code.rstrip("\n")
        return f"{fence}{lang}\n{code}\n{fence}"
    if isinstance(block, TableBlock):
        return _render_table(block)
    if isinstance(block, FormulaBlock):
        if block.display:
            return f"$$\n{block.latex.strip()}\n$$"
        return f"${block.latex.strip()}$"
    if isinstance(block, ListBlock):
        return _render_list(block, indent=0)
    if isinstance(block, ImageReference):
        return _render_image(block, assets, asset_prefix)
    return ""


def _render_image(block: ImageReference, assets: dict[str, MediaAsset], asset_prefix: str) -> str:
    asset = assets.get(block.asset_id)
    if asset is None or asset.skipped or not asset.local_filename:
        alt = block.alt or block.caption or ""
        if asset and asset.svg_original:
            return f"![{alt}]({asset_prefix}{asset.svg_original})"
        return ""
    alt = block.alt or block.caption or asset.original_alt or ""
    image_md = f"![{alt}]({asset_prefix}{asset.local_filename})"
    caption = block.caption or asset.original_caption
    if caption and caption.strip() and caption.strip() != alt.strip():
        image_md += f"\n\n*{caption}*"
    if asset.ai and asset.ai.description:
        image_md += (
            "\n\n> **Описание схемы:** "
            f"{asset.ai.description}\n>\n"
            "> *Описание автоматически сформировано по изображению.*"
        )
        if asset.ai.uncertainties:
            joined = "; ".join(asset.ai.uncertainties)
            image_md += f"\n>\n> *Неопределённости:* {joined}"
    return image_md


def _render_list(block: ListBlock, indent: int) -> str:
    lines: list[str] = []
    prefix_space = "  " * indent
    for index, item in enumerate(block.items, start=1):
        marker = f"{index}." if block.ordered else "-"
        lines.append(f"{prefix_space}{marker} {item.text}".rstrip())
        for child in item.children:
            nested = _render_list(child, indent + 1)
            if nested:
                lines.append(nested)
    return "\n".join(lines)


def _render_table(block: TableBlock) -> str:
    headers = block.headers or (block.rows[0] if block.rows else [])
    rows = block.rows
    if not block.headers and rows:
        rows = rows[1:]
    if not headers:
        return ""
    def esc(cell: str) -> str:
        return cell.replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(esc(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        padded = row + [""] * (len(headers) - len(row))
        lines.append("| " + " | ".join(esc(c) for c in padded[: len(headers)]) + " |")
    if block.caption:
        lines.append("")
        lines.append(f"*{block.caption}*")
    return "\n".join(lines)
