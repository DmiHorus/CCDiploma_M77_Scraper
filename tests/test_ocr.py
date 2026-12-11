from pathlib import Path

import pytest
from PIL import Image

from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import OcrConfig
from ai_web_scraper.document.markdown import document_to_markdown
from ai_web_scraper.media.ocr import apply_ocr
from ai_web_scraper.media.svg import extract_svg_text
from ai_web_scraper.models import Document, ImageReference, MediaAsset, OcrResult, ParagraphBlock


class _FakeEngine:
    def recognize(self, image_path: Path, language: str) -> OcrResult | None:
        return OcrResult(engine="paddleocr", text=f"OCR:{image_path.name}:{language}", boxes=[])


class _BoomEngine:
    def recognize(self, image_path: Path, language: str) -> OcrResult | None:
        raise RuntimeError("paddle crashed")


def _png_file(path: Path) -> None:
    image = Image.new("RGB", (640, 400), (240, 240, 240))
    image.save(path, format="PNG")


def test_extract_svg_text_from_fixture() -> None:
    data = Path("tests/fixtures/schema.svg").read_bytes()
    text = extract_svg_text(data)
    assert text is not None
    assert "FastAPI" in text
    assert "Langflow" in text


def test_ocr_auto_writes_metadata_not_markdown(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    png_path = assets_dir / "image_001.png"
    _png_file(png_path)
    asset = MediaAsset(
        id="img-001",
        source_url="https://example.com/diagram.png",
        original_alt="Architecture diagram",
        local_filename="assets/image_001.png",
        sha256="abc",
        width=640,
        height=400,
        image_class="DIAGRAM",
    )
    processed, warnings = apply_ocr(
        [asset],
        tmp_path,
        OcrConfig(enabled="auto"),
        cache=FileCache(tmp_path / "cache"),
        document_language="en",
        engine=_FakeEngine(),
    )
    assert processed == 1
    assert warnings == []
    assert asset.ocr is not None
    assert "OCR:image_001.png:en" in asset.ocr.text

    document = Document(
        source_url="https://example.com/diagram",
        title="Diagram",
        blocks=[
            ParagraphBlock(text="Keep the original lesson wording."),
            ImageReference(asset_id="img-001", alt="Architecture diagram"),
        ],
        media=[asset],
    )
    markdown = document_to_markdown(document)
    assert "![Architecture diagram](assets/image_001.png)" in markdown
    assert "OCR:image_001.png" not in markdown


def test_ocr_off_skips_engine(tmp_path: Path) -> None:
    asset = MediaAsset(
        id="img-001",
        local_filename="assets/image_001.png",
        image_class="DIAGRAM",
        width=640,
        height=400,
    )
    processed, warnings = apply_ocr(
        [asset],
        tmp_path,
        OcrConfig(enabled="off"),
        engine=_BoomEngine(),
    )
    assert processed == 0
    assert asset.ocr is None
    assert warnings == []


def test_ocr_failure_does_not_abort(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    asset = MediaAsset(
        id="img-001",
        source_url="https://example.com/shot.png",
        local_filename="assets/image_001.png",
        image_class="SCREENSHOT",
        width=640,
        height=400,
    )
    processed, warnings = apply_ocr(
        [asset],
        tmp_path,
        OcrConfig(enabled="on"),
        engine=_BoomEngine(),
    )
    assert processed == 0
    assert asset.ocr is None
    assert any("OCR failed" in item for item in warnings)


def test_ocr_uses_cache(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    cache = FileCache(tmp_path / "cache")
    cache.put_ocr("deadbeef", "en", {"engine": "paddleocr", "text": "cached text", "boxes": []})
    asset = MediaAsset(
        id="img-001",
        local_filename="assets/image_001.png",
        sha256="deadbeef",
        image_class="DIAGRAM",
        width=640,
        height=400,
    )
    processed, _ = apply_ocr(
        [asset],
        tmp_path,
        OcrConfig(enabled="on"),
        cache=cache,
        engine=_BoomEngine(),
    )
    assert processed == 1
    assert asset.ocr is not None
    assert asset.ocr.text == "cached text"


def test_ocr_on_without_engine_warns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai_web_scraper.media.ocr.load_engine", lambda: None)
    asset = MediaAsset(
        id="img-001",
        local_filename="assets/image_001.png",
        image_class="DIAGRAM",
        width=640,
        height=400,
    )
    processed, warnings = apply_ocr(
        [asset],
        tmp_path,
        OcrConfig(enabled="on"),
    )
    assert processed == 0
    assert any("PaddleOCR is not installed" in item for item in warnings)