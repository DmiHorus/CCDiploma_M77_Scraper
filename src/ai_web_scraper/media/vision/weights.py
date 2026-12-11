from __future__ import annotations

import time
from pathlib import Path

from ai_web_scraper.config import VisionConfig
from ai_web_scraper.log import EventKind, stage
from ai_web_scraper.media.vision.engines import _HF_MODELS, _resolve_model_path, display_model_name


def _hf_repo_id(config: VisionConfig) -> str:
    model_path = _resolve_model_path(config)
    if model_path and not str(model_path).lower().endswith(".gguf"):
        return str(model_path)
    return _HF_MODELS.get(config.model.lower(), config.model)


def vision_weights_ready(config: VisionConfig) -> bool:
    """True when weights are already on disk (no Hub download needed)."""
    model_path = _resolve_model_path(config)
    if model_path and str(model_path).lower().endswith(".gguf"):
        return Path(model_path).is_file()
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        return False
    try:
        snapshot_download(repo_id=_hf_repo_id(config), local_files_only=True)
        return True
    except Exception:
        return False


def _download_hf_weights(repo_id: str) -> None:
    from huggingface_hub import snapshot_download

    last_emit = 0.0

    class _StageTqdm:
        def __init__(self, *args, **kwargs) -> None:
            self.n = 0
            self.total = int(kwargs.get("total") or 0)
            self.desc = str(kwargs.get("desc") or "")
            self.disable = bool(kwargs.get("disable"))

        def update(self, n: int = 1):
            self.n += n
            self._emit()

        def close(self) -> None:
            self._emit(force=True)

        def set_description(self, *args, **kwargs) -> None:
            if args:
                self.desc = str(args[0])

        def set_postfix(self, *args, **kwargs) -> None:
            return None

        def refresh(self) -> None:
            return None

        def __enter__(self):
            return self

        def __exit__(self, *exc) -> bool:
            self.close()
            return False

        def _emit(self, force: bool = False) -> None:
            nonlocal last_emit
            now = time.monotonic()
            if not force and now - last_emit < 1.0:
                return
            last_emit = now
            if self.total > 0:
                pct = min(100, int(100 * self.n / self.total))
                stage(
                    "VISION",
                    f"Загрузка модели: {pct}% ({_format_bytes(self.n)} / {_format_bytes(self.total)})",
                    kind=EventKind.VISION_DOWNLOAD,
                    done=self.n,
                    total=self.total,
                )
            else:
                stage("VISION", f"Загрузка модели: {_format_bytes(self.n)}", kind=EventKind.VISION_DOWNLOAD)

    kwargs: dict = {"repo_id": repo_id}
    try:
        snapshot_download(tqdm_class=_StageTqdm, **kwargs)
    except TypeError:
        snapshot_download(**kwargs)


def _format_bytes(value: int) -> str:
    size = float(max(value, 0))
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            if unit == "Б":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} ГБ"


def _ensure_vision_weights(config: VisionConfig) -> None:
    model_path = _resolve_model_path(config)
    if model_path and str(model_path).lower().endswith(".gguf"):
        if Path(model_path).is_file():
            stage("VISION", "Модель GGUF уже на диске — сеть не нужна.", kind=EventKind.VISION_ON_DISK)
        return
    if vision_weights_ready(config):
        stage(
            "VISION",
            "Модель уже на диске — загружаю в память, ожидание сети не требуется.",
            kind=EventKind.VISION_ON_DISK,
        )
        return
    repo = _hf_repo_id(config)
    stage(
        "VISION",
        f"Модель {display_model_name(config.model)} не найдена локально. "
        "Начинается загрузка весов — это может занять много времени.",
        kind=EventKind.VISION_DOWNLOAD,
    )
    _download_hf_weights(repo)
    stage("VISION", "Загрузка весов завершена, загружаю модель в память.", kind=EventKind.VISION_DOWNLOAD)
