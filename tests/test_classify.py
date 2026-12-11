from ai_web_scraper.media.classify import classify_image, should_run_ocr
from ai_web_scraper.models import MediaAsset, OcrResult


def test_classifies_diagram_from_alt() -> None:
    asset = MediaAsset(
        id="img-001",
        source_url="https://example.com/media/diagram.png",
        original_filename="diagram.png",
        original_alt="Architecture diagram",
        original_caption="System overview",
        width=800,
        height=500,
        local_filename="assets/image_001.png",
    )
    assert classify_image(asset) == "DIAGRAM"
    asset.image_class = "DIAGRAM"
    assert should_run_ocr(asset, "auto") is True


def test_classifies_photo_from_jpeg_name() -> None:
    asset = MediaAsset(
        id="img-002",
        source_url="https://example.com/media/lab.jpg",
        original_filename="lab.jpg",
        original_alt="Photo of a lab",
        width=1200,
        height=800,
        local_filename="assets/image_002.png",
    )
    assert classify_image(asset) == "PHOTO"


def test_classifies_decorative_icon() -> None:
    asset = MediaAsset(
        id="img-003",
        source_url="https://example.com/icon.png",
        original_filename="icon.png",
        original_alt="logo",
        width=32,
        height=32,
        local_filename="assets/image_003.png",
    )
    assert classify_image(asset) == "DECORATIVE"
    asset.image_class = "DECORATIVE"
    assert should_run_ocr(asset, "auto") is False
    assert should_run_ocr(asset, "on") is True


def test_classifies_chart_and_equation() -> None:
    chart = MediaAsset(id="c", original_alt="Sales chart", width=900, height=400)
    equation = MediaAsset(id="e", original_filename="formula.png", width=400, height=120)
    assert classify_image(chart) == "CHART"
    assert classify_image(equation) == "EQUATION"


def test_ocr_text_can_promote_screenshot() -> None:
    asset = MediaAsset(
        id="img-004",
        width=900,
        height=600,
        local_filename="assets/image_004.png",
        ocr=OcrResult(
            engine="paddleocr",
            text="File Edit View Settings\nOK Cancel Submit the form please",
        ),
    )
    assert classify_image(asset) == "SCREENSHOT"


def test_svg_text_marks_diagram() -> None:
    asset = MediaAsset(
        id="img-005",
        svg_original="assets/image_001.original.svg",
        svg_text="FastAPI\nLangflow",
        width=240,
        height=80,
        local_filename="assets/image_001.png",
    )
    assert classify_image(asset) == "DIAGRAM"
