from datetime import UTC, datetime
from pathlib import Path

from ai_web_scraper.document.builder import write_canonical
from ai_web_scraper.document.markdown import document_to_markdown
from ai_web_scraper.extraction.extractor import extract_document
from ai_web_scraper.models import Document, FetchResult, HeadingBlock, ParagraphBlock
from ai_web_scraper.rendering.pdf import markdown_for_pdf, render_pdf
from tests.conftest import read_fixture


def test_markdown_from_internal_model() -> None:
    document = Document(
        source_url="https://example.com",
        title="Lesson",
        blocks=[
            HeadingBlock(level=2, text="Intro"),
            ParagraphBlock(text="Keep this sentence intact."),
        ],
    )
    markdown = document_to_markdown(document)
    assert markdown.startswith("# Lesson")
    assert "## Intro" in markdown
    assert "Keep this sentence intact." in markdown


def test_pdf_generated_from_markdown(tmp_path: Path) -> None:
    html = read_fixture("static_article.html")
    document = extract_document(html, "https://example.com/lesson-1", primary="dom")
    fetch = FetchResult(
        url="https://example.com/lesson-1",
        final_url="https://example.com/lesson-1",
        html=html,
        method="httpx",
        retrieved_at=datetime.now(UTC),
        status_code=200,
    )
    output_root_dir = tmp_path / "lesson"
    slug = "intro"
    markdown_path = write_canonical(document, fetch, output_root_dir, slug, save_html=True, save_metadata=True)
    pdf_dir = output_root_dir / "PDF"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = pdf_dir / f"{slug}.pdf"
    rendered = render_pdf(
        markdown_path.read_text(encoding="utf-8"),
        pdf_path,
        base_url=pdf_dir,
        css_path=Path("src/ai_web_scraper/templates/default.css"),
    )
    assert rendered is not None
    assert pdf_path.is_file()
    assert pdf_path.stat().st_size > 0
    assert (output_root_dir / "HTML" / f"{slug}.html").is_file()
    assert (output_root_dir / "JSON" / f"{slug}.json").is_file()
    assert "HTTP caching" in markdown_path.read_text(encoding="utf-8")


def test_pdf_embeds_local_image_from_subdirectory(tmp_path: Path, caplog) -> None:
    import logging

    dest = tmp_path / "страница-входа"
    assets = dest / "assets"
    assets.mkdir(parents=True)
    from PIL import Image

    Image.new("RGB", (12, 8), (20, 80, 180)).save(assets / "image_001.png")
    markdown = "# Title\n\n![logo](assets/image_001.png)\n"
    (dest / "document.md").write_text(markdown, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="weasyprint"):
        rendered = render_pdf(
            markdown,
            dest / "document.pdf",
            base_url=dest,
            css_path=Path("src/ai_web_scraper/templates/default.css"),
        )
    assert rendered is not None
    assert "No such file" not in caplog.text


def test_pdf_resolves_markdown_folder_relative_assets(tmp_path: Path, caplog) -> None:
    import logging

    from PIL import Image

    dest = tmp_path / "lesson"
    (dest / "PDF").mkdir(parents=True)
    (dest / "assets" / "intro").mkdir(parents=True)
    Image.new("RGB", (12, 8), (20, 80, 180)).save(dest / "assets" / "intro" / "diagram.png")
    markdown = "# Title\n\n![diagram](../assets/intro/diagram.png)\n"
    assert "../assets/" in markdown
    assert "](assets/" in markdown_for_pdf(markdown)
    with caplog.at_level(logging.WARNING, logger="weasyprint"):
        rendered = render_pdf(
            markdown,
            dest / "PDF" / "intro.pdf",
            base_url=dest,
            css_path=Path("src/ai_web_scraper/templates/default.css"),
        )
    assert rendered is not None
    assert "No such file" not in caplog.text
    assert (dest / "PDF" / "intro.pdf").stat().st_size > 0
