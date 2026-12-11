from __future__ import annotations

import sys
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


def default_downloads_dir() -> str:
    """The current user's Downloads folder, used as the default output
    location so a fresh install doesn't write into the app's own working
    directory. Falls back to `~/Downloads` if it can't be determined more
    precisely (e.g. a non-standard Linux desktop setup).
    """
    home = Path.home()
    if sys.platform.startswith("linux"):
        config_file = home / ".config" / "user-dirs.dirs"
        if config_file.is_file():
            try:
                for line in config_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line.startswith("XDG_DOWNLOAD_DIR="):
                        continue
                    value = line.split("=", 1)[1].strip().strip('"')
                    value = value.replace("$HOME", str(home))
                    candidate = Path(value)
                    if candidate.is_dir():
                        return str(candidate)
            except OSError:
                pass
    return str(home / "Downloads")


class FetchConfig(BaseModel):
    browser: Literal["auto", "always", "never"] = "auto"
    timeout: float = 30.0
    save_html: bool = True
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    )
    storage_state: str | None = None
    # "auto": probe the first URL and ask for credentials only if a real login
    # form is found there; "off": never probe, never prompt.
    login_check: Literal["auto", "off"] = "auto"


class ExtractionConfig(BaseModel):
    primary: Literal["crawl4ai", "dom", "trafilatura"] = "crawl4ai"
    fallback: Literal["trafilatura", "dom"] = "trafilatura"
    conservative_cleaning: bool = True
    content_loss_threshold: float = 0.5


class MediaConfig(BaseModel):
    format: Literal["png"] = "png"
    max_dimension: int = 3000
    preserve_svg: bool = True
    deduplicate: bool = True
    download_timeout: float = 12.0


class OcrConfig(BaseModel):
    enabled: Literal["auto", "on", "off"] = "auto"
    engine: str = "paddleocr"
    language: str = "auto"


class VisionConfig(BaseModel):
    enabled: Literal["auto", "on", "off"] = "auto"
    backend: str = "local"
    model: str = "qwen2.5-vl-7b"
    model_path: str | None = None
    mmproj_path: str | None = None
    analyze: list[str] = Field(
        default_factory=lambda: ["diagram", "chart", "complex_screenshot"]
    )


def default_css_template() -> str:
    """Bundled PDF stylesheet, resolved independently of the working directory."""
    return str(Path(__file__).parent / "templates" / "default.css")


class OutputConfig(BaseModel):
    markdown: bool = True
    pdf: bool = True
    save_metadata: bool = True
    save_source_html: bool = True
    css_template: str = Field(default_factory=default_css_template)
    directory: str = Field(default_factory=default_downloads_dir)


class CacheConfig(BaseModel):
    enabled: bool = True
    directory: str = ".cache"


class AppConfig(BaseModel):
    fetch: FetchConfig = Field(default_factory=FetchConfig)
    extraction: ExtractionConfig = Field(default_factory=ExtractionConfig)
    media: MediaConfig = Field(default_factory=MediaConfig)
    ocr: OcrConfig = Field(default_factory=OcrConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        if path is None:
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls.model_validate(data)
