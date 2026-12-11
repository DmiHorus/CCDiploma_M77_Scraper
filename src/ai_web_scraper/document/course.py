from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ai_web_scraper.log import stage, stage_warning
from ai_web_scraper.rendering import render_pdf


@dataclass
class CourseEntry:
    order: int
    url: str
    slug: str | None = None
    title: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.slug is not None and self.error is None


def prefixed_slug(slug: str, order: int, total: int) -> str:
    width = max(2, len(str(max(total, 1))))
    return f"{order:0{width}d}-{slug}"


def course_title(output_root: Path) -> str:
    name = output_root.name.replace("-", " ").replace("_", " ").strip()
    if not name or name.lower() in {"output", "out", "course", "."}:
        return "Index"
    return name


def write_course_index(
    output_root: Path,
    entries: list[CourseEntry],
    *,
    pdf: bool = True,
    css_path: Path | None = None,
    title: str | None = None,
) -> Path | None:
    successful = [item for item in entries if item.ok]
    if len(entries) < 2 or not successful:
        return None

    heading = title or course_title(output_root)
    toc: list[str] = [f"# {heading}", ""]
    body: list[str] = []
    for entry in sorted(entries, key=lambda item: item.order):
        if entry.ok and entry.slug is not None:
            label = entry.title or entry.slug
            toc.append(f"{entry.order}. [{label}](#{entry.slug})")
            lesson_md = output_root / "MD" / f"{entry.slug}.md"
            if not lesson_md.is_file():
                continue
            body.append(f'<div class="course-lesson" id="{entry.slug}"></div>')
            body.append("")
            body.append(lesson_md.read_text(encoding="utf-8").rstrip())
            body.append("")
        else:
            reason = entry.error or "failed"
            toc.append(f"{entry.order}. *Failed:* `{entry.url}` — {reason}")

    toc.append("")
    markdown = "\n".join(toc + body).strip() + "\n"
    md_dir = output_root / "MD"
    md_dir.mkdir(parents=True, exist_ok=True)
    index_md = md_dir / "index.md"
    index_md.write_text(markdown, encoding="utf-8")
    stage("BUILD", f"Course index created ({len(successful)} pages)")

    if pdf:
        pdf_dir = output_root / "PDF"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        rendered = render_pdf(
            markdown,
            pdf_dir / "index.pdf",
            base_url=output_root,
            css_path=css_path,
        )
        if rendered is None:
            stage_warning("PDF", "Combined course PDF failed; index.md was saved.")
    _write_index_meta(output_root, entries, heading)
    return index_md


def title_from_lesson(output_root: Path, slug: str) -> str | None:
    meta = output_root / "JSON" / f"{slug}.json"
    if meta.is_file():
        try:
            payload = json.loads(meta.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            payload = {}
        title = payload.get("title")
        if isinstance(title, str) and title.strip():
            return title.strip()
    markdown = output_root / "MD" / f"{slug}.md"
    if markdown.is_file():
        first = markdown.read_text(encoding="utf-8").strip().splitlines()[:1]
        if first and first[0].startswith("# "):
            return first[0][2:].strip()
    return slug


def _write_index_meta(output_root: Path, entries: list[CourseEntry], title: str) -> None:
    payload = {
        "title": title,
        "pages": [
            {
                "order": entry.order,
                "url": entry.url,
                "title": entry.title,
                "slug": entry.slug,
                "error": entry.error,
            }
            for entry in sorted(entries, key=lambda item: item.order)
        ],
    }
    json_dir = output_root / "JSON"
    json_dir.mkdir(parents=True, exist_ok=True)
    (json_dir / "index.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
