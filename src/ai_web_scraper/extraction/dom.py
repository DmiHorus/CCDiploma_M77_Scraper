from __future__ import annotations

import hashlib
import html as html_lib
import itertools
from collections.abc import Iterable
from urllib.parse import urljoin
from xml.sax.saxutils import unescape

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from ai_web_scraper.extraction.cleaning import (
    CHROME_PHRASES,
    DROP_SECTION_HEADINGS,
    NOISE_HINTS,
    NOISE_ROLES,
    attr_text,
    class_list,
    has_preserve_hint,
    haystack,
    is_av_href,
    is_chrome_container,
    is_chrome_image,
    is_student_address,
    is_void_href,
    is_widget_json,
    looks_like_content,
    normalize_heading,
)
from ai_web_scraper.extraction.math import latex_from_node
from ai_web_scraper.models import (
    CodeBlock,
    ContentBlock,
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

NOISE_TAGS = {"script", "style", "noscript", "template", "svg", "canvas"}
SKIP_EMBED_HOSTS = ("flocktory.com", "doubleclick.net", "googlesyndication.com")


def _is_live_tag(tag: Tag) -> bool:
    return isinstance(tag, Tag) and tag.name is not None and tag.attrs is not None


class DomExtraction:
    def __init__(self, html: str, url: str, conservative_cleaning: bool = True) -> None:
        self.url = url
        self.soup = BeautifulSoup(html, "lxml")
        self.conservative_cleaning = conservative_cleaning
        self.blocks: list[ContentBlock] = []
        self.media: list[MediaAsset] = []
        self._asset_counter = itertools.count(1)
        self.candidate_text = ""
        self.embeds: list[dict] = []

    def extract(self) -> tuple[str | None, list[ContentBlock], list[MediaAsset], int]:
        title = self._title()
        self._strip_noise()
        self._drop_named_lms_blocks()
        self._collect_embeds()
        self._drop_av_nodes()
        root = self._content_root()
        self.candidate_text = root.get_text(" ", strip=True)
        self._walk(root)
        self._filter_chrome_blocks()
        self._drop_non_lesson_sections()
        self._merge_split_lists()
        self._merge_adjacent_paragraphs()
        return title, self.blocks, self.media, len(self.candidate_text)

    def _title(self) -> str | None:
        if self.soup.title and self.soup.title.string:
            return self.soup.title.get_text(" ", strip=True)
        heading = self.soup.find(["h1", "h2"])
        if heading:
            text = heading.get_text(" ", strip=True)
            return text or None
        og = self.soup.find("meta", attrs={"property": "og:title"})
        if og and attr_text(og, "content"):
            return attr_text(og, "content").strip()
        return None

    def _collect_embeds(self) -> None:
        for tag in self.soup.find_all(["iframe", "video", "audio"]):
            src = attr_text(tag, "src") or attr_text(tag, "data-src")
            if not src or is_void_href(src):
                continue
            abs_src = urljoin(self.url, src)
            if any(host in abs_src.lower() for host in SKIP_EMBED_HOSTS):
                continue
            self.embeds.append(
                {
                    "tag": tag.name,
                    "src": abs_src,
                    "title": attr_text(tag, "title") or attr_text(tag, "aria-label") or None,
                }
            )

    def _drop_av_nodes(self) -> None:
        for tag in list(self.soup.find_all(["iframe", "video", "audio"])):
            if _is_live_tag(tag):
                tag.decompose()

    def _strip_noise(self) -> None:
        for tag in list(self.soup.find_all(NOISE_TAGS)):
            if not _is_live_tag(tag):
                continue
            if tag.name == "script" and "math" in attr_text(tag, "type").lower():
                continue
            tag.decompose()

        for tag in list(self.soup.find_all(["nav"])):
            if _is_live_tag(tag) and not has_preserve_hint(tag):
                tag.decompose()

        for tag in list(self.soup.find_all(["form"])):
            if not _is_live_tag(tag):
                continue
            if looks_like_content(tag) or has_preserve_hint(tag):
                continue
            tag.decompose()

        to_drop: list[Tag] = []
        for tag in list(self.soup.find_all(True)):
            if not _is_live_tag(tag):
                continue
            if tag.name in {"html", "body", "head", "main", "article"}:
                continue
            if self._should_drop(tag):
                to_drop.append(tag)
        for tag in to_drop:
            if _is_live_tag(tag):
                tag.decompose()

    def _drop_named_lms_blocks(self) -> None:
        for tag in list(self.soup.find_all("p")):
            if not _is_live_tag(tag):
                continue
            text = tag.get_text(" ", strip=True)
            if not is_student_address(text):
                continue
            wrapper = _nearest_lt_block(tag)
            target = wrapper if wrapper is not None and _is_live_tag(wrapper) else tag
            if _is_live_tag(target):
                target.decompose()

    def _should_drop(self, tag: Tag) -> bool:
        if not _is_live_tag(tag):
            return False
        if is_chrome_container(tag):
            return True
        if has_preserve_hint(tag):
            return False
        role = attr_text(tag, "role").lower()
        if role in NOISE_ROLES:
            if tag.name == "header" and tag.find(["h1", "h2"]):
                return False
            return True

        if tag.name in {"header", "footer", "aside"}:
            if tag.name == "header" and tag.find(["h1", "h2"]):
                return False
            if self.conservative_cleaning and tag.name == "aside" and looks_like_content(tag):
                return False
            return True

        blob = haystack(tag)
        if any(hint in blob for hint in NOISE_HINTS):
            if self.conservative_cleaning and looks_like_content(tag):
                return False
            return True
        return False

    def _content_root(self) -> Tag:
        body = self.soup.body or self.soup
        body_len = len(body.get_text(" ", strip=True))
        for selector in ("article", "main", "[role=main]", "#content", ".post-content", ".entry-content"):
            node = self.soup.select_one(selector)
            if node is None:
                continue
            text_len = len(node.get_text(" ", strip=True))
            if text_len > 80 and (body_len == 0 or text_len >= body_len * 0.4):
                return node
        return body

    def _walk(self, node: Tag) -> None:
        for child in list(node.children):
            if isinstance(child, Comment) or type(child).__name__ in {
                "Doctype",
                "Declaration",
                "ProcessingInstruction",
            }:
                continue
            if isinstance(child, NavigableString):
                text = str(child).strip()
                if text:
                    self.blocks.append(ParagraphBlock(text=text))
                continue
            if not _is_live_tag(child):
                continue
            name = child.name.lower()
            if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                text = self._inline(child)
                if text:
                    self.blocks.append(HeadingBlock(level=int(name[1]), text=text))
                continue
            if name == "p":
                self._emit_paragraph_like(child)
                continue
            if name == "details":
                self._details(child)
                continue
            if name in {"iframe", "video", "audio", "source"}:
                continue
            classes = " ".join(class_list(child)).lower()
            if "f-header" in classes:
                text = self._inline(child)
                if text:
                    self.blocks.append(HeadingBlock(level=2, text=text))
                continue
            if name in {"ul", "ol"}:
                self._emit_list(child)
                continue
            if name == "blockquote":
                text = self._inline(child)
                if text:
                    self.blocks.append(QuoteBlock(text=text))
                continue
            if name == "pre":
                self.blocks.append(self._code(child))
                continue
            if name == "table":
                self.blocks.append(self._table(child))
                continue
            if name == "figure":
                self._figure(child)
                continue
            if name == "img":
                self._image(child)
                continue
            if name in {"math", "mjx-container"} or "math" in attr_text(child, "type").lower():
                formula = latex_from_node(child)
                if formula:
                    latex, display = formula
                    self.blocks.append(
                        FormulaBlock(latex=latex, display=display, source="latex")
                    )
                    continue
            if name == "script" and "math" in attr_text(child, "type").lower():
                formula = latex_from_node(child)
                if formula:
                    latex, display = formula
                    self.blocks.append(
                        FormulaBlock(latex=latex, display=display, source="latex")
                    )
                continue
            if name in {"br", "hr"}:
                continue
            classes = " ".join(class_list(child)).lower()
            if "katex" in classes or "mathjax" in classes or "mjx-" in classes:
                formula = latex_from_node(child)
                if formula:
                    latex, display = formula
                    self.blocks.append(
                        FormulaBlock(latex=latex, display=display, source="latex")
                    )
                    continue
            if name in {"section", "div", "article", "main", "span", "td", "th", "li"}:
                self._walk(child)
                continue
            if child.find(["p", "h1", "h2", "h3", "ul", "ol", "pre", "table", "img", "figure"]):
                self._walk(child)
            else:
                text = self._inline(child)
                if text:
                    self.blocks.append(ParagraphBlock(text=text))

    def _details(self, node: Tag) -> None:
        summary = node.find("summary")
        if summary:
            text = self._inline(summary)
            if text:
                self.blocks.append(HeadingBlock(level=3, text=text))
            summary.extract()
        self._walk(node)

    def _emit_paragraph_like(self, node: Tag) -> None:
        if node.find(["img", "figure", "table", "pre", "ul", "ol"]):
            self._walk(node)
            return
        formula_child = node.find(["math", "script"])
        if formula_child and (
            formula_child.name == "math"
            or "math" in attr_text(formula_child, "type").lower()
        ):
            formula = latex_from_node(formula_child)
            if formula:
                latex, display = formula
                self.blocks.append(FormulaBlock(latex=latex, display=display, source="latex"))
                remaining = self._inline(node)
                if remaining and remaining not in latex:
                    self.blocks.append(ParagraphBlock(text=remaining))
                return
        text = self._inline(node)
        if text:
            self.blocks.append(ParagraphBlock(text=text))

    def _emit_list(self, node: Tag) -> None:
        items = [li for li in node.find_all("li", recursive=False) if _is_live_tag(li)]
        if any(li.find(["pre", "table", "img", "figure", "details"]) for li in items):
            ordered = node.name == "ol"
            for index, li in enumerate(items, start=1):
                prefix = f"{index}." if ordered else "-"
                before = len(self.blocks)
                self._walk(li)
                added = self.blocks[before:]
                if not added:
                    text = self._inline(li)
                    if text:
                        self.blocks.append(ParagraphBlock(text=f"{prefix} {text}"))
                    continue
                first = added[0]
                if isinstance(first, ParagraphBlock) and first.text:
                    self.blocks[before] = ParagraphBlock(text=f"{prefix} {first.text}")
                elif isinstance(first, HeadingBlock):
                    continue
                else:
                    self.blocks.insert(before, ParagraphBlock(text=prefix))
            return
        self.blocks.append(self._list(node))

    def _list(self, node: Tag) -> ListBlock:
        items: list[ListItem] = []
        for li in node.find_all("li", recursive=False):
            nested: list[ListBlock] = []
            for nested_list in list(li.find_all(["ul", "ol"], recursive=False)):
                nested.append(self._list(nested_list))
                nested_list.extract()
            items.append(ListItem(text=self._inline(li), children=nested))
        return ListBlock(ordered=node.name == "ol", items=items)

    def _code(self, node: Tag) -> CodeBlock:
        code_tag = node.find("code") or node
        language = _language_from_classes(class_list(code_tag) + class_list(node))
        raw = html_lib.unescape(code_tag.get_text())
        stripped = raw.strip()
        if stripped.lower().startswith("<code") and "</code>" in stripped.lower():
            inner = BeautifulSoup(stripped, "lxml")
            nested = inner.find("code")
            if nested is not None:
                language = _language_from_classes(class_list(nested)) or language
                raw = nested.get_text()
        return CodeBlock(code=raw.strip("\n"), language=language)

    def _table(self, node: Tag) -> TableBlock:
        caption_tag = node.find("caption")
        caption = caption_tag.get_text(" ", strip=True) if caption_tag else None
        headers: list[str] = []
        rows: list[list[str]] = []
        thead = node.find("thead")
        if thead:
            header_row = thead.find("tr")
            if header_row:
                headers = [self._inline(cell) for cell in header_row.find_all(["th", "td"], recursive=False)]
        for tr in node.find_all("tr"):
            if thead and tr.parent and tr.parent.name == "thead":
                continue
            cells = [self._inline(cell) for cell in tr.find_all(["td", "th"], recursive=False)]
            if not cells:
                continue
            if not headers and tr.find("th"):
                headers = cells
                continue
            rows.append(cells)
        return TableBlock(headers=headers, rows=rows, caption=caption)

    def _figure(self, node: Tag) -> None:
        caption_tag = node.find("figcaption")
        caption = caption_tag.get_text(" ", strip=True) if caption_tag else None
        img = node.find("img")
        if img:
            self._image(img, caption=caption)
            return
        # Not a standard image+caption figure. Block-based page builders
        # (e.g. GetCourse's editor) also use <figure class="callout"> as a
        # generic "callout"/aside container for arbitrary rich content —
        # walk it like any other container instead of flattening
        # everything inside to a single paragraph, or nested code blocks,
        # lists and tables inside it get silently lost.
        self._walk(node)

    def _image(self, node: Tag, caption: str | None = None) -> None:
        src = attr_text(node, "src") or attr_text(node, "data-src") or attr_text(node, "data-original")
        srcset = attr_text(node, "srcset")
        if not src and srcset:
            src = srcset.split(",")[0].strip().split(" ")[0]
        if not src:
            return
        width = _int_attr(attr_text(node, "width") or None)
        height = _int_attr(attr_text(node, "height") or None)
        if width is not None and height is not None and width <= 2 and height <= 2:
            return
        abs_url = src if src.startswith("data:") else urljoin(self.url, src)
        alt = attr_text(node, "alt") or None
        if is_chrome_image(node, abs_url, alt, width, height):
            return
        context_hint = _image_context(node)
        asset_id = f"img-{next(self._asset_counter):03d}"
        original_name = abs_url.split("?")[0].rstrip("/").split("/")[-1] or None
        if src.startswith("data:"):
            original_name = None
        self.media.append(
            MediaAsset(
                id=asset_id,
                source_url=abs_url,
                original_filename=original_name,
                original_alt=alt,
                original_caption=caption,
                width=width,
                height=height,
                context_hint=context_hint,
            )
        )
        self.blocks.append(
            ImageReference(asset_id=asset_id, alt=alt, caption=caption)
        )

    def _inline(self, node: Tag) -> str:
        parts: list[str] = []
        for child in node.children:
            if isinstance(child, NavigableString):
                parts.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name.lower()
            if name == "br":
                parts.append("\n")
            elif name in {"strong", "b"}:
                parts.append(f"**{self._inline(child)}**")
            elif name in {"em", "i"}:
                parts.append(f"*{self._inline(child)}*")
            elif name == "code":
                parts.append(f"`{child.get_text()}`")
            elif name == "a":
                href = attr_text(child, "href")
                if is_chrome_container(child) or is_void_href(href) or is_av_href(href):
                    continue
                text = self._inline(child)
                if href:
                    abs_href = urljoin(self.url, href)
                    if is_av_href(abs_href):
                        continue
                    parts.append(f"[{text or abs_href}]({abs_href})")
                else:
                    parts.append(text)
            elif name in {"iframe", "video", "audio", "source"}:
                continue
            elif name == "img":
                continue
            elif name in {"ul", "ol", "table", "pre", "figure"}:
                continue
            else:
                formula = latex_from_node(child) if name in {"math", "script", "span"} else None
                if formula:
                    latex, display = formula
                    if display:
                        parts.append(f"\n$$\n{latex}\n$$\n")
                    else:
                        parts.append(f"${latex}$")
                else:
                    parts.append(self._inline(child))
        text = unescape("".join(parts))
        text = " ".join(line.strip() for line in text.splitlines() if line.strip() or "\n" in parts)
        return _squash_whitespace(text)

    def _merge_split_lists(self) -> None:
        merged: list[ContentBlock] = []
        for block in self.blocks:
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
        self.blocks = merged

    def _filter_chrome_blocks(self) -> None:
        kept: list[ContentBlock] = []
        seen_images: set[str] = set()
        for block in self.blocks:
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
        self.blocks = kept

    def _drop_non_lesson_sections(self) -> None:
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
        for block in self.blocks:
            if isinstance(block, HeadingBlock):
                key = normalize_heading(block.text)
                if key in DROP_SECTION_HEADINGS:
                    skipping = True
                    continue
                skipping = False
            elif skipping:
                continue
            kept.append(block)
        self.blocks = kept

    def _merge_adjacent_paragraphs(self) -> None:
        merged: list[ContentBlock] = []
        for block in self.blocks:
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
        self.blocks = merged


def _nearest_lt_block(tag: Tag) -> Tag | None:
    parent = tag.parent
    hops = 0
    while isinstance(parent, Tag) and hops < 12:
        blob = haystack(parent)
        if "lt-view" in blob and "lt-block-wrapper" not in blob and "lt-block" in blob.split():
            return parent
        parent = parent.parent
        hops += 1
    return None


def visible_text_length(html: str) -> int:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style", "noscript"]):
        tag.decompose()
    return len(soup.get_text(" ", strip=True))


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
        text = _squash_whitespace(item.text or "")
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


def _image_context(node: Tag) -> str | None:
    parts: list[str] = []
    parent = node.parent
    hops = 0
    while isinstance(parent, Tag) and hops < 3:
        blob = haystack(parent)
        if blob:
            parts.append(blob)
        parent = parent.parent
        hops += 1
    joined = " ".join(parts).strip()
    return joined[:400] or None


def _language_from_classes(classes: list[str]) -> str | None:
    for cls in classes:
        if cls.startswith("language-"):
            return cls.split("language-", 1)[1]
        if cls.startswith("lang-"):
            return cls.split("lang-", 1)[1]
    return None


def _squash_whitespace(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def _int_attr(value: str | None) -> int | None:
    if not value:
        return None
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits else None


def content_fingerprint(blocks: Iterable[ContentBlock]) -> str:
    digest = hashlib.sha256()
    for block in blocks:
        digest.update(block.model_dump_json().encode("utf-8"))
    return digest.hexdigest()
