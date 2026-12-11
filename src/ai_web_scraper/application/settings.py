from __future__ import annotations

import json
import os
from pathlib import Path

from ai_web_scraper.application.dto import JobOptions
from ai_web_scraper.config import AppConfig


class SettingsService:
    """UI settings, per-job config overrides, dependency checks and cache housekeeping."""

    def __init__(self, config: AppConfig, settings_path: Path) -> None:
        self.config = config
        self._settings_path = settings_path

    def apply_options(self, options: JobOptions) -> AppConfig:
        config = self.config.model_copy(deep=True)
        config.fetch.browser = options.browser
        config.ocr.enabled = options.ocr
        config.vision.enabled = options.vision
        config.ocr.language = options.language
        if options.storage_state:
            config.fetch.storage_state = options.storage_state
        config.output.save_source_html = options.save_html
        config.output.save_metadata = options.save_json
        config.output.markdown = options.save_markdown
        config.output.pdf = options.save_pdf
        return config

    def dependency_status(self) -> list[dict[str, str]]:
        from ai_web_scraper.acquisition.playwright_runtime import chromium_is_installed

        playwright_ready = _try_import("playwright") and chromium_is_installed()
        items = [
            _dep(
                "Playwright",
                playwright_ready,
                "Установите Chromium: uv run playwright install chromium",
            ),
            _dep("PaddleOCR", _try_import("paddleocr"), "Диаграммы останутся изображениями; текст OCR не будет распознан."),
            _dep("Qwen2.5-VL", _vision_ready(self.config), "Диаграммы останутся изображениями; описания от ИИ не будут созданы."),
            _dep("WeasyPrint", _try_import("weasyprint"), "Markdown будет сохранён; PDF не будет создан."),
        ]
        return items

    def save_ui_settings(self, payload: dict) -> None:
        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        current = self.load_ui_settings()
        current.update(payload)
        self._settings_path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def load_ui_settings(self) -> dict:
        if not self._settings_path.is_file():
            return {
                "output_directory": self.config.output.directory,
                "browser": self.config.fetch.browser,
                "ocr": self.config.ocr.enabled,
                "vision": self.config.vision.enabled,
                "language": self.config.ocr.language,
                "storage_state": self.config.fetch.storage_state,
                "save_html": self.config.output.save_source_html,
                "save_json": self.config.output.save_metadata,
                "save_markdown": self.config.output.markdown,
                "save_pdf": self.config.output.pdf,
            }
        data = json.loads(self._settings_path.read_text(encoding="utf-8"))
        data.setdefault("save_html", True)
        data.setdefault("save_json", True)
        data.setdefault("save_markdown", True)
        data.setdefault("save_pdf", True)
        return data

    def cache_stats(self) -> dict[str, str | int]:
        root = Path(self.config.cache.directory).expanduser()
        total = 0
        if root.is_dir():
            for path in root.rglob("*"):
                if path.is_file() and path.name not in {"jobs.sqlite", "ui-settings.json"}:
                    total += path.stat().st_size
        return {"directory": str(root), "bytes": total}

    def clear_cache(self) -> dict[str, str | int]:
        root = Path(self.config.cache.directory).expanduser()
        for name in ("pages", "images", "ocr", "vision"):
            folder = root / name
            if not folder.is_dir():
                continue
            for path in folder.rglob("*"):
                if path.is_file():
                    path.unlink()
        return self.cache_stats()


def _try_import(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def _vision_ready(config: AppConfig) -> bool:
    if config.vision.model_path and Path(config.vision.model_path).expanduser().is_file():
        return True
    if os.environ.get("AI_SCRAPER_VLM_MODEL"):
        return True
    return _try_import("transformers")


def _dep(name: str, ready: bool, missing: str) -> dict[str, str]:
    if ready:
        return {"name": name, "status": "ready", "detail": "Готово"}
    return {"name": name, "status": "missing", "detail": missing}
