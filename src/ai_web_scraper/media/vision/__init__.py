"""Local VLM analysis of diagrams and charts (engines, weights, prompt, orchestration)."""

from __future__ import annotations

from pathlib import Path

from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import VisionConfig
from ai_web_scraper.log import EventKind, stage, stage_warning
from ai_web_scraper.media.vision.engines import (
    VisionEngine,
    display_model_name,
    load_engine,
)
from ai_web_scraper.media.vision.prompt import build_prompt, parse_vision_json, surrounding_text
from ai_web_scraper.media.vision.weights import _ensure_vision_weights, vision_weights_ready
from ai_web_scraper.models import Document, MediaAsset, VisionResult

__all__ = [
    "VisionEngine",
    "apply_vision",
    "build_prompt",
    "display_model_name",
    "load_engine",
    "parse_vision_json",
    "should_run_vision",
    "surrounding_text",
    "vision_weights_ready",
]

_ANALYZE_CLASSES = {
    "diagram": {"DIAGRAM"},
    "chart": {"CHART"},
    "complex_screenshot": {"SCREENSHOT"},
    "screenshot": {"SCREENSHOT"},
}


def should_run_vision(asset: MediaAsset, config: VisionConfig) -> bool:
    if config.enabled == "off":
        return False
    if asset.skipped or not asset.local_filename:
        return False
    if not str(asset.local_filename).lower().endswith(".png"):
        return False
    if asset.image_class == "DECORATIVE":
        return False
    longest = max(asset.width or 0, asset.height or 0)
    analyze = {item.lower() for item in config.analyze}
    if config.enabled == "on":
        if asset.image_class in {"DIAGRAM", "CHART", "SCREENSHOT"}:
            return True
        return asset.image_class in {None, "UNKNOWN"} and longest >= 400

    wanted: set[str] = set()
    for item in analyze:
        wanted |= _ANALYZE_CLASSES.get(item, set())
    if asset.image_class in wanted:
        if asset.image_class == "SCREENSHOT" and "complex_screenshot" in analyze:
            ocr_len = len(asset.ocr.text) if asset.ocr and asset.ocr.text else 0
            return longest >= 800 or ocr_len >= 80
        return True
    if asset.image_class in {None, "UNKNOWN"} and longest >= 800:
        return True
    return False


def apply_vision(
    document: Document,
    output_dir: Path,
    config: VisionConfig,
    *,
    cache: FileCache | None = None,
    engine: VisionEngine | None = None,
) -> tuple[int, list[str]]:
    warnings: list[str] = []
    if config.enabled == "off":
        return 0, warnings

    pending: list[tuple[MediaAsset, Path]] = []
    for asset in document.media:
        if not should_run_vision(asset, config):
            continue
        if not asset.local_filename:
            continue
        local = output_dir / asset.local_filename
        if not local.is_file():
            continue
        pending.append((asset, local))

    if not pending:
        stage("VISION", "Диаграмм для анализа нет — модель не загружается.", kind=EventKind.VISION_SKIPPED)
        return 0, warnings

    stage("VISION", f"Найдено изображений для ИИ: {len(pending)}.")

    processed = 0
    remaining: list[tuple[MediaAsset, Path]] = []
    probe_key = display_model_name(config.model)
    if engine is not None:
        probe_key = getattr(engine, "model_name", probe_key)
    for asset, local in pending:
        cache_key = asset.sha256 or local.name
        cached = cache.get_vision(cache_key, probe_key) if cache else None
        if cached:
            try:
                asset.ai = VisionResult.model_validate(cached)
                processed += 1
                continue
            except Exception:
                pass
        remaining.append((asset, local))

    if not remaining:
        stage(
            "VISION",
            f"{processed} схем из кэша — загрузка модели не нужна.",
            kind=EventKind.VISION_SKIPPED,
        )
        return processed, warnings

    active = engine if engine is not None else load_engine(config)
    if active is None:
        message = (
            "Local Qwen2.5-VL is not available; vision skipped. "
            "Install with: uv sync --extra vision   # or --extra vision-gguf "
            "and set vision.model_path / AI_SCRAPER_VLM_MODEL"
        )
        if config.enabled == "on":
            stage_warning("VISION", message)
            warnings.append(message)
        else:
            stage("VISION", message)
        return processed, warnings

    if engine is None:
        _ensure_vision_weights(config)

    model_key = getattr(active, "model_name", config.model)
    total = len(remaining)
    for index, (asset, local) in enumerate(remaining, start=1):
        stage("VISION", f"Анализ схем {index}/{total}", kind=EventKind.VISION_ANALYZE, done=index, total=total)
        prompt = build_prompt(document, asset)
        try:
            raw = active.analyze(local, prompt)
            result = parse_vision_json(raw, model_key)
        except Exception as exc:
            message = f"VLM failed for {asset.source_url or asset.id}: {exc}"
            stage_warning("VISION", message)
            warnings.append(message)
            continue
        asset.ai = result
        processed += 1
        if cache and asset.sha256:
            cache.put_vision(asset.sha256, model_key, result.model_dump())

    if processed:
        stage("VISION", f"{processed} diagrams analyzed")
    else:
        stage("VISION", "no images selected")
    return processed, warnings
