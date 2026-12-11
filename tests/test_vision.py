from pathlib import Path

import pytest
from PIL import Image

from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import VisionConfig
from ai_web_scraper.document.markdown import document_to_markdown
from ai_web_scraper.media.vision import apply_vision, parse_vision_json, should_run_vision
from ai_web_scraper.models import Document, HeadingBlock, ImageReference, MediaAsset, OcrResult, ParagraphBlock


class _FakeEngine:
    model_name = "Qwen2.5-VL-7B-Instruct"

    def analyze(self, image_path: Path, prompt: str) -> str:
        assert image_path.is_file()
        assert "Architecture" in prompt or "FastAPI" in prompt
        return """```json
{
  "type": "architecture diagram",
  "description": "Компонент FastAPI передаёт запрос в Langflow.",
  "visible_text": ["FastAPI", "Langflow"],
  "relationships": ["FastAPI → Langflow"],
  "uncertainties": ["Направление стрелки читается нечётко."]
}
```"""


class _BoomEngine:
    model_name = "Qwen2.5-VL-7B-Instruct"

    def analyze(self, image_path: Path, prompt: str) -> str:
        raise RuntimeError("cuda OOM")


def _png_file(path: Path) -> None:
    image = Image.new("RGB", (900, 500), (250, 250, 250))
    image.save(path, format="PNG")


def _diagram_asset(**kwargs) -> MediaAsset:
    values = dict(
        id="img-001",
        source_url="https://example.com/diagram.png",
        original_alt="Architecture diagram",
        local_filename="assets/image_001.png",
        sha256="abc123",
        width=900,
        height=500,
        image_class="DIAGRAM",
    )
    values.update(kwargs)
    return MediaAsset(**values)


def test_should_run_vision_auto_selects_diagrams_not_photos() -> None:
    config = VisionConfig(enabled="auto")
    diagram = _diagram_asset()
    photo = _diagram_asset(id="p", image_class="PHOTO", original_alt="Photo of a lab")
    deco = _diagram_asset(id="d", image_class="DECORATIVE", width=32, height=32)
    assert should_run_vision(diagram, config) is True
    assert should_run_vision(photo, config) is False
    assert should_run_vision(deco, config) is False


def test_should_run_vision_auto_complex_screenshot() -> None:
    config = VisionConfig(enabled="auto")
    small = _diagram_asset(image_class="SCREENSHOT", width=400, height=300, ocr=None)
    complex_shot = _diagram_asset(
        image_class="SCREENSHOT",
        width=1200,
        height=800,
        ocr=OcrResult(engine="paddleocr", text="File Edit View " * 10),
    )
    unknown_large = _diagram_asset(image_class="UNKNOWN", original_alt=None, width=960, height=500)
    assert should_run_vision(small, config) is False
    assert should_run_vision(complex_shot, config) is True
    assert should_run_vision(unknown_large, config) is True


def test_should_run_vision_on_unknown_medium() -> None:
    config = VisionConfig(enabled="on")
    unknown = _diagram_asset(image_class="UNKNOWN", original_alt=None, width=400, height=300)
    photo = _diagram_asset(image_class="PHOTO", original_alt="Photo of a lab")
    assert should_run_vision(unknown, config) is True
    assert should_run_vision(photo, config) is False


def test_parse_vision_json_and_invalid_payload() -> None:
    ok = parse_vision_json(
        '{"type": "chart", "description": "Ось X — дни.", "visible_text": ["10"], '
        '"relationships": [], "uncertainties": []}',
        "Qwen2.5-VL-7B-Instruct",
    )
    assert ok.type == "chart"
    assert "дни" in ok.description
    bad = parse_vision_json("not json at all", "Qwen2.5-VL-7B-Instruct")
    assert bad.uncertainties
    assert "not json" in bad.description


def test_vision_writes_marked_description_not_replacing_image(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    asset = _diagram_asset()
    document = Document(
        source_url="https://example.com/diagram",
        title="Diagram",
        language="ru",
        blocks=[
            HeadingBlock(level=2, text="Архитектура"),
            ParagraphBlock(text="FastAPI нужен как обертка вокруг агента."),
            ImageReference(asset_id="img-001", alt="Architecture diagram"),
            ParagraphBlock(text="Сохраняем исходную формулировку урока."),
        ],
        media=[asset],
    )
    processed, warnings = apply_vision(
        document,
        tmp_path,
        VisionConfig(enabled="auto"),
        cache=FileCache(tmp_path / "cache"),
        engine=_FakeEngine(),
    )
    assert processed == 1
    assert warnings == []
    assert asset.ai is not None
    assert "Langflow" in asset.ai.description
    markdown = document_to_markdown(document)
    assert "![Architecture diagram](assets/image_001.png)" in markdown
    assert "Описание схемы" in markdown
    assert "автоматически сформировано" in markdown
    assert "Неопределённости" in markdown
    assert "FastAPI нужен как обертка" in markdown
    assert "Сохраняем исходную формулировку урока." in markdown


def test_vision_off_skips_engine(tmp_path: Path) -> None:
    document = Document(
        source_url="https://example.com",
        title="T",
        blocks=[ImageReference(asset_id="img-001")],
        media=[_diagram_asset()],
    )
    processed, warnings = apply_vision(
        document,
        tmp_path,
        VisionConfig(enabled="off"),
        engine=_BoomEngine(),
    )
    assert processed == 0
    assert document.media[0].ai is None
    assert warnings == []


def test_vision_failure_does_not_abort(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    asset = _diagram_asset()
    document = Document(
        source_url="https://example.com",
        title="T",
        blocks=[ImageReference(asset_id="img-001")],
        media=[asset],
    )
    processed, warnings = apply_vision(
        document,
        tmp_path,
        VisionConfig(enabled="on"),
        engine=_BoomEngine(),
    )
    assert processed == 0
    assert asset.ai is None
    assert any("VLM failed" in item for item in warnings)


def test_vision_uses_cache(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    cache = FileCache(tmp_path / "cache")
    cache.put_vision(
        "abc123",
        "Qwen2.5-VL-7B-Instruct",
        {
            "model": "Qwen2.5-VL-7B-Instruct",
            "type": "diagram",
            "description": "cached description",
            "visible_text": [],
            "relationships": [],
            "uncertainties": [],
        },
    )
    asset = _diagram_asset()
    document = Document(
        source_url="https://example.com",
        title="T",
        blocks=[ImageReference(asset_id="img-001")],
        media=[asset],
    )
    processed, _ = apply_vision(
        document,
        tmp_path,
        VisionConfig(enabled="on"),
        cache=cache,
        engine=_BoomEngine(),
    )
    assert processed == 1
    assert asset.ai is not None
    assert asset.ai.description == "cached description"


def test_vision_on_without_engine_warns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ai_web_scraper.media.vision.load_engine", lambda config: None)
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    document = Document(
        source_url="https://example.com",
        title="T",
        blocks=[],
        media=[_diagram_asset()],
    )
    processed, warnings = apply_vision(document, tmp_path, VisionConfig(enabled="on"))
    assert processed == 0
    assert any("Qwen2.5-VL" in item for item in warnings)


def test_vision_does_not_load_model_when_no_diagrams(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"engine": False, "weights": False}

    def boom_engine(config):
        called["engine"] = True
        raise AssertionError("engine should not load")

    def boom_weights(config):
        called["weights"] = True
        raise AssertionError("weights should not download")

    monkeypatch.setattr("ai_web_scraper.media.vision.load_engine", boom_engine)
    monkeypatch.setattr("ai_web_scraper.media.vision._ensure_vision_weights", boom_weights)
    document = Document(
        source_url="https://example.com",
        title="T",
        blocks=[],
        media=[_diagram_asset(image_class="DECORATIVE", width=32, height=32)],
    )
    processed, warnings = apply_vision(document, tmp_path, VisionConfig(enabled="auto"))
    assert processed == 0
    assert warnings == []
    assert called == {"engine": False, "weights": False}


def test_vision_announces_cached_weights_before_analyze(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    monkeypatch.setattr("ai_web_scraper.media.vision.vision_weights_ready", lambda config: True)
    messages: list[str] = []

    def capture(stage, level, message, info):
        messages.append(message)

    from ai_web_scraper.log import progress_hook

    token = progress_hook.set(capture)
    try:
        apply_vision(
            Document(
                source_url="https://example.com",
                title="T",
                blocks=[ImageReference(asset_id="img-001")],
                media=[_diagram_asset()],
            ),
            tmp_path,
            VisionConfig(enabled="on"),
            engine=_FakeEngine(),
        )
    finally:
        progress_hook.reset(token)
    assert any("Найдено изображений для ИИ: 1" in item for item in messages)
    # Fake engine is injected, so disk check is skipped; real path is covered below.


def test_vision_downloads_only_after_diagrams_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    _png_file(assets_dir / "image_001.png")
    order: list[str] = []

    def ready(config) -> bool:
        order.append("ready")
        return False

    def download(config) -> None:
        order.append("download")

    def engine(config):
        order.append("engine")
        return _FakeEngine()

    monkeypatch.setattr("ai_web_scraper.media.vision.vision_weights_ready", ready)
    monkeypatch.setattr("ai_web_scraper.media.vision._ensure_vision_weights", download)
    monkeypatch.setattr("ai_web_scraper.media.vision.load_engine", engine)
    apply_vision(
        Document(
            source_url="https://example.com",
            title="T",
            blocks=[ImageReference(asset_id="img-001")],
            media=[_diagram_asset()],
        ),
        tmp_path,
        VisionConfig(enabled="on"),
    )
    assert order == ["engine", "download"]
