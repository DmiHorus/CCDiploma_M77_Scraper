from __future__ import annotations

from ai_web_scraper.models import MediaAsset

IMAGE_CLASSES = (
    "PHOTO",
    "ILLUSTRATION",
    "SCREENSHOT",
    "DIAGRAM",
    "CHART",
    "EQUATION",
    "DECORATIVE",
    "UNKNOWN",
)

_EQUATION = ("equation", "formula", "latex", "mathjax", "katex", "формул", "уравнен")
_CHART = ("chart", "graph", "plot", "histogram", "axis", "график", "гистограмм")
_DIAGRAM = (
    "diagram",
    "schema",
    "flowchart",
    "architecture",
    "uml",
    "wireframe",
    "схема",
    "архитектур",
    "блок-схем",
)
_SCREENSHOT = (
    "screenshot",
    "screen shot",
    "capture",
    "скрин",
    "интерфейс",
    "окно",
    "ui ",
    "gui",
)
_PHOTO = ("photo", "photograph", "camera", "фото")
_ILLUSTRATION = ("illustration", "clipart", "drawing", "иллюстрац", "рисунок")
_DECORATIVE = ("logo", "icon", "emoji", "spacer", "pixel", "badge", "avatar", "favicon")


def classify_image(asset: MediaAsset) -> str:
    blob = _blob(asset)
    width = asset.width or 0
    height = asset.height or 0

    if _is_decorative(asset, blob, width, height):
        return "DECORATIVE"
    if any(token in blob for token in _EQUATION):
        return "EQUATION"
    if any(token in blob for token in _CHART) or _ocr_looks_like_chart(asset):
        return "CHART"
    if any(token in blob for token in _DIAGRAM) or (asset.svg_text and len(asset.svg_text) >= 8):
        return "DIAGRAM"
    if any(token in blob for token in _SCREENSHOT) or _ocr_looks_like_ui(asset):
        return "SCREENSHOT"
    if asset.svg_original:
        return "ILLUSTRATION"
    if any(token in blob for token in _PHOTO) or _filename_is_jpeg(asset):
        return "PHOTO"
    if any(token in blob for token in _ILLUSTRATION):
        return "ILLUSTRATION"
    if asset.ocr and len((asset.ocr.text or "").strip()) >= 40 and max(width, height) >= 400:
        return "SCREENSHOT"
    return "UNKNOWN"


def should_run_ocr(asset: MediaAsset, enabled: str) -> bool:
    if enabled == "off":
        return False
    if asset.skipped or not asset.local_filename:
        return False
    if not str(asset.local_filename).lower().endswith(".png"):
        return False
    if enabled == "on":
        return True
    if asset.image_class == "DECORATIVE":
        return False
    if asset.image_class in {"SCREENSHOT", "DIAGRAM", "CHART", "EQUATION"}:
        return True
    longest = max(asset.width or 0, asset.height or 0)
    return longest >= 400


def _blob(asset: MediaAsset) -> str:
    parts = [
        asset.original_alt,
        asset.original_caption,
        asset.original_filename,
        asset.source_url,
        asset.context_hint,
        asset.svg_text,
        asset.ocr.text if asset.ocr else None,
    ]
    return " ".join(part for part in parts if part).lower()


def _is_decorative(asset: MediaAsset, blob: str, width: int, height: int) -> bool:
    if any(token in blob for token in _DECORATIVE):
        return True
    if width and height and width <= 80 and height <= 80:
        return True
    return False


def _filename_is_jpeg(asset: MediaAsset) -> bool:
    name = (asset.original_filename or asset.source_url or "").lower().split("?", 1)[0]
    return name.endswith(".jpg") or name.endswith(".jpeg")


def _ocr_looks_like_ui(asset: MediaAsset) -> bool:
    text = (asset.ocr.text if asset.ocr else "") or ""
    lowered = text.lower()
    ui_tokens = ("file", "edit", "view", "settings", "ok", "cancel", "submit", "меню", "файл")
    return len(text) > 60 and sum(1 for token in ui_tokens if token in lowered) >= 2


def _ocr_looks_like_chart(asset: MediaAsset) -> bool:
    text = (asset.ocr.text if asset.ocr else "") or ""
    lowered = text.lower()
    return any(token in lowered for token in ("% ", "axis", "ось", "legend", "серия"))
