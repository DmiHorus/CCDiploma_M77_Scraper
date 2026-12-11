from pathlib import Path

from PIL import Image

from ai_web_scraper.models import Document, HeadingBlock, MediaAsset, ParagraphBlock
from ai_web_scraper.quality import check_document, check_outputs, check_pdf


def test_quality_warns_when_extracted_text_is_far_below_candidate() -> None:
    document = Document(
        source_url="https://example.com/loss",
        title="Tiny leftover",
        blocks=[ParagraphBlock(text="kept")],
        metadata={"candidate_text_chars": 800, "raw_text_chars": 900},
    )
    warnings = check_document(document, loss_threshold=0.5)
    assert any("отсеяно" in item and "меньше текста" in item for item in warnings)


def test_quality_does_not_warn_when_lms_chrome_is_stripped() -> None:
    lesson = "FastAPI " * 80
    document = Document(
        source_url="https://example.com/lesson",
        title="FastAPI",
        blocks=[ParagraphBlock(text=lesson)],
        metadata={
            "candidate_text_chars": len(lesson),
            "raw_text_chars": 20000,
            "raw_link_count": 40,
            "extracted_link_count": 3,
        },
    )
    warnings = check_document(document, loss_threshold=0.5)
    assert not any("removed" in item for item in warnings)


def test_quality_warns_on_heading_jump_and_lost_code() -> None:
    document = Document(
        source_url="https://example.com/jump",
        title="Lesson",
        blocks=[
            HeadingBlock(level=1, text="Intro"),
            HeadingBlock(level=3, text="Details"),
            ParagraphBlock(text="Body text for the lesson."),
        ],
        metadata={"source_pre_count": 2, "extracted_code_blocks": 0},
    )
    warnings = check_document(document)
    assert any("Heading order jumps" in item for item in warnings)
    assert any("Блоки кода" in item for item in warnings)


def test_check_outputs_and_pdf(tmp_path: Path) -> None:
    (tmp_path / "MD").mkdir()
    (tmp_path / "MD" / "lesson.md").write_text("# Lesson\n", encoding="utf-8")
    assets = tmp_path / "assets" / "lesson"
    assets.mkdir(parents=True)
    image_path = assets / "image_001.png"
    Image.new("RGB", (12, 8), (10, 20, 30)).save(image_path)
    document = Document(
        source_url="https://example.com",
        title="Lesson",
        blocks=[],
        media=[
            MediaAsset(id="img-001", local_filename="assets/lesson/image_001.png", skipped=False),
        ],
    )
    assert check_outputs(tmp_path, "lesson", document) == []
    pdf_path = tmp_path / "document.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")
    assert check_pdf(pdf_path) == []
    assert check_pdf(tmp_path / "missing.pdf") == ["PDF file is missing or empty."]
