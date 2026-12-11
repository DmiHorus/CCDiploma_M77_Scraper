from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import OcrConfig
from ai_web_scraper.log import stage, stage_warning
from ai_web_scraper.media.classify import should_run_ocr
from ai_web_scraper.models import MediaAsset, OcrResult

_LANG_MAP = {
    "ru": "ru",
    "en": "en",
    "zh": "ch",
    "cn": "ch",
    "de": "german",
    "fr": "french",
    "ko": "korean",
    "ja": "japan",
    "it": "it",
    "es": "es",
    "pt": "pt",
    "uk": "cyrillic",
    "be": "cyrillic",
}


class OcrEngine(Protocol):
    def recognize(self, image_path: Path, language: str) -> OcrResult | None: ...


class PaddleOcrEngine:
    """PaddleOCR adapter. Supports 2.x `ocr()` and 3.x `predict()`."""

    def __init__(self) -> None:
        import paddleocr  # noqa: F401  — fail fast if the extra is missing

        self._clients: dict[str, object] = {}

    def recognize(self, image_path: Path, language: str) -> OcrResult | None:
        client = self._client(language)
        raw = _invoke(client, image_path)
        parsed = _parse_paddle_result(raw)
        if parsed is None:
            return None
        text, boxes = parsed
        if not text.strip():
            return None
        return OcrResult(engine="paddleocr", text=text, boxes=boxes or None)

    def _client(self, language: str) -> object:
        if language not in self._clients:
            from paddleocr import PaddleOCR

            try:
                self._clients[language] = PaddleOCR(
                    lang=language,
                    use_angle_cls=True,
                    show_log=False,
                )
            except TypeError:
                try:
                    self._clients[language] = PaddleOCR(lang=language)
                except TypeError:
                    self._clients[language] = PaddleOCR()
        return self._clients[language]


_ENGINE: PaddleOcrEngine | None | bool = None


def load_engine() -> OcrEngine | None:
    global _ENGINE
    if _ENGINE is False:
        return None
    if _ENGINE is None:
        try:
            _ENGINE = PaddleOcrEngine()
        except ImportError:
            _ENGINE = False
            return None
        except Exception as exc:
            stage_warning("OCR", f"PaddleOCR failed to initialize: {exc}")
            _ENGINE = False
            return None
    return None if _ENGINE is False else _ENGINE


def paddle_language(code: str | None) -> str:
    if not code or code == "auto":
        return "en"
    return _LANG_MAP.get(code.lower()[:2], "en")


def apply_ocr(
    assets: list[MediaAsset],
    output_dir: Path,
    config: OcrConfig,
    *,
    cache: FileCache | None = None,
    document_language: str | None = None,
    engine: OcrEngine | None = None,
) -> tuple[int, list[str]]:
    warnings: list[str] = []
    if config.enabled == "off":
        return 0, warnings

    resolved_lang = config.language if config.language != "auto" else (document_language or "auto")
    paddle_lang = paddle_language(resolved_lang)

    active = engine if engine is not None else load_engine()
    if active is None:
        message = "PaddleOCR is not installed; OCR skipped. Install with: uv sync --extra ocr"
        if config.enabled == "on":
            # Only a real problem when OCR was explicitly requested — in
            # "auto" mode this is expected on machines without the optional
            # extra installed, and already surfaced in Settings > Dependencies.
            stage_warning("OCR", message)
            warnings.append(message)
        else:
            stage("OCR", message)
        return 0, warnings

    processed = 0
    for asset in assets:
        if not should_run_ocr(asset, config.enabled):
            continue
        local = output_dir / asset.local_filename if asset.local_filename else None
        if local is None or not local.is_file():
            continue
        cache_key = asset.sha256 or local.name
        cached = cache.get_ocr(cache_key, paddle_lang) if cache else None
        if cached:
            asset.ocr = OcrResult.model_validate(cached)
            processed += 1
            continue
        try:
            result = active.recognize(local, paddle_lang)
        except Exception as exc:
            message = f"OCR failed for {asset.source_url or asset.id}: {exc}"
            stage_warning("OCR", message)
            warnings.append(message)
            continue
        if result is None:
            continue
        asset.ocr = result
        processed += 1
        if cache and asset.sha256:
            cache.put_ocr(asset.sha256, paddle_lang, result.model_dump())

    if processed:
        stage("OCR", f"{processed} images processed")
    else:
        stage("OCR", "no images selected")
    return processed, warnings


def _invoke(client: object, image_path: Path) -> object:
    path = str(image_path)
    ocr = getattr(client, "ocr", None)
    if callable(ocr):
        try:
            return ocr(path, cls=True)
        except TypeError:
            try:
                return ocr(path)
            except Exception:
                pass
        except Exception:
            pass
    predict = getattr(client, "predict", None)
    if callable(predict):
        return predict(path)
    raise RuntimeError("PaddleOCR client has neither ocr() nor predict()")


def _parse_paddle_result(raw: object) -> tuple[str, list[dict]] | None:
    if raw is None:
        return None
    if isinstance(raw, list) and raw and hasattr(raw[0], "rec_texts"):
        raw = raw[0]
    if hasattr(raw, "rec_texts"):
        texts = [str(item) for item in (getattr(raw, "rec_texts", None) or []) if item]
        polys = list(getattr(raw, "rec_polys", None) or [])
        scores = list(getattr(raw, "rec_scores", None) or [])
        boxes = []
        for index, text in enumerate(texts):
            box = {"text": text}
            if index < len(scores):
                box["confidence"] = float(scores[index])
            if index < len(polys):
                box["poly"] = _as_points(polys[index])
            boxes.append(box)
        return "\n".join(texts), boxes

    lines: list[str] = []
    boxes: list[dict] = []
    pages = raw if isinstance(raw, list) else [raw]
    for page in pages:
        if page is None:
            continue
        if isinstance(page, dict) and "rec_texts" in page:
            for text in page.get("rec_texts") or []:
                if text:
                    lines.append(str(text))
            continue
        rows = page if isinstance(page, list) else [page]
        for item in rows:
            parsed = _parse_line(item)
            if parsed is None:
                continue
            text, box = parsed
            lines.append(text)
            boxes.append(box)
    if not lines:
        return None
    return "\n".join(lines), boxes


def _parse_line(item: object) -> tuple[str, dict] | None:
    if item is None:
        return None
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        poly, payload = item[0], item[1]
        text = payload[0] if isinstance(payload, (list, tuple)) else payload
        conf = payload[1] if isinstance(payload, (list, tuple)) and len(payload) > 1 else None
        if not text:
            return None
        box: dict = {"text": str(text), "poly": _as_points(poly)}
        if conf is not None:
            try:
                box["confidence"] = float(conf)
            except (TypeError, ValueError):
                pass
        return str(text), box
    return None


def _as_points(value: object) -> list:
    if value is None:
        return []
    try:
        return [[float(p[0]), float(p[1])] for p in value]  # type: ignore[index]
    except Exception:
        return []
