from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Protocol

from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import VisionConfig
from ai_web_scraper.log import EventKind, stage, stage_warning
from ai_web_scraper.models import (
    CodeBlock,
    ContentBlock,
    Document,
    ImageReference,
    MediaAsset,
    VisionResult,
)

_HF_MODELS = {
    "qwen2.5-vl-7b": "Qwen/Qwen2.5-VL-7B-Instruct",
    "qwen2.5-vl-7b-instruct": "Qwen/Qwen2.5-VL-7B-Instruct",
    "qwen2.5-vl-3b": "Qwen/Qwen2.5-VL-3B-Instruct",
    "qwen2.5-vl-3b-instruct": "Qwen/Qwen2.5-VL-3B-Instruct",
}

_ANALYZE_CLASSES = {
    "diagram": {"DIAGRAM"},
    "chart": {"CHART"},
    "complex_screenshot": {"SCREENSHOT"},
    "screenshot": {"SCREENSHOT"},
}

VLM_PROMPT = """You are analyzing an image extracted from educational material.

Your task is to describe only information that is visibly supported by
the image and supplied context.

Inputs:
- image
- OCR text: {ocr_text}
- original alt text: {alt}
- original caption: {caption}
- surrounding document text: {surrounding}

Write JSON field values in the same language as the surrounding document
text. Do not translate labels, identifiers, or numbers copied from the image.
Do not rewrite the lesson text.

For diagrams:
1. Identify the type of diagram.
2. Identify visible components.
3. Describe explicitly visible relationships and direction of connections.
4. Preserve terminology from the image.
5. Preserve numerical values exactly.
6. Do not infer relationships that are not visually supported.
7. If text is unreadable or ambiguous, explicitly mark it as uncertain.
8. Do not replace the image with your description.

For charts:
1. Identify axes and units.
2. Identify series/categories.
3. Report visible trends.
4. Preserve values exactly where readable.
5. Do not extrapolate beyond the displayed data.

Return JSON only:
{{
  "type": "...",
  "description": "...",
  "visible_text": [],
  "relationships": [],
  "uncertainties": []
}}
"""


class VisionEngine(Protocol):
    model_name: str

    def analyze(self, image_path: Path, prompt: str) -> str: ...


class LlamaCppVisionEngine:
    def __init__(self, model_path: str, mmproj_path: str | None, model_name: str) -> None:
        from llama_cpp import Llama

        handler = _llamacpp_chat_handler(mmproj_path)
        kwargs: dict = {
            "model_path": model_path,
            "n_ctx": int(os.environ.get("AI_SCRAPER_VLM_CTX", "4096")),
            "n_gpu_layers": int(os.environ.get("AI_SCRAPER_VLM_GPU_LAYERS", "0")),
            "verbose": False,
        }
        if handler is not None:
            kwargs["chat_handler"] = handler
            kwargs["clip_model_path"] = mmproj_path
        try:
            self._llm = Llama(**kwargs)
        except TypeError:
            kwargs.pop("clip_model_path", None)
            self._llm = Llama(**kwargs)
        self.model_name = model_name

    def analyze(self, image_path: Path, prompt: str) -> str:
        uri = image_path.resolve().as_uri()
        completion = self._llm.create_chat_completion(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": uri}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            max_tokens=768,
            temperature=0.1,
        )
        return _completion_text(completion)


class TransformersVisionEngine:
    def __init__(self, model_id: str, model_name: str) -> None:
        self.model_name = model_name
        self._model_id = model_id
        self._model = None
        self._processor = None

    def analyze(self, image_path: Path, prompt: str) -> str:
        processor, model = self._load()
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": str(image_path)},
                    {"type": "text", "text": prompt},
                ],
            }
        ]
        text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        images = _vision_images(messages, image_path)
        inputs = processor(text=[text], images=images, padding=True, return_tensors="pt")
        inputs = {key: value.to(model.device) if hasattr(value, "to") else value for key, value in inputs.items()}
        generated = model.generate(**inputs, max_new_tokens=768)
        trimmed = generated[:, inputs["input_ids"].shape[1] :]
        decoded = processor.batch_decode(trimmed, skip_special_tokens=True)
        return decoded[0] if decoded else ""

    def _load(self):
        if self._model is not None:
            return self._processor, self._model
        from transformers import AutoProcessor

        processor = AutoProcessor.from_pretrained(self._model_id)
        model = None
        errors: list[str] = []
        for loader_name in (
            "AutoModelForImageTextToText",
            "AutoModelForVision2Seq",
            "Qwen2_5_VLForConditionalGeneration",
            "Qwen2VLForConditionalGeneration",
        ):
            try:
                module = __import__("transformers", fromlist=[loader_name])
                cls = getattr(module, loader_name)
                try:
                    model = cls.from_pretrained(self._model_id, torch_dtype="auto", device_map="auto")
                except TypeError:
                    model = cls.from_pretrained(self._model_id)
                break
            except Exception as exc:
                errors.append(f"{loader_name}: {exc}")
                continue
        if model is None:
            raise RuntimeError("Could not load Qwen2.5-VL: " + " | ".join(errors))
        self._processor = processor
        self._model = model
        return processor, model


_ENGINE: VisionEngine | None | bool = None
_ENGINE_KEY: str | None = None


def load_engine(config: VisionConfig) -> VisionEngine | None:
    global _ENGINE, _ENGINE_KEY
    model_path = _resolve_model_path(config)
    mmproj = config.mmproj_path or os.environ.get("AI_SCRAPER_VLM_MMPROJ")
    key = f"{config.model}|{model_path}|{mmproj}"
    if _ENGINE is False and _ENGINE_KEY == key:
        return None
    if _ENGINE is not None and _ENGINE is not False and _ENGINE_KEY == key:
        return _ENGINE

    name = display_model_name(config.model)
    try:
        if model_path and str(model_path).lower().endswith(".gguf"):
            if not Path(model_path).is_file():
                raise FileNotFoundError(f"GGUF not found: {model_path}")
            _ENGINE = LlamaCppVisionEngine(model_path, mmproj, name)
        else:
            hf_id = model_path or _HF_MODELS.get(config.model.lower(), config.model)
            _ENGINE = TransformersVisionEngine(hf_id, name)
            # Fail fast if transformers is missing; delay weight download until analyze().
            import transformers  # noqa: F401
    except ImportError:
        _ENGINE = False
        _ENGINE_KEY = key
        return None
    except Exception as exc:
        stage_warning("VISION", f"VLM failed to initialize: {exc}")
        _ENGINE = False
        _ENGINE_KEY = key
        return None
    _ENGINE_KEY = key
    return _ENGINE


def display_model_name(model: str) -> str:
    mapped = _HF_MODELS.get(model.lower())
    if mapped:
        return mapped.split("/")[-1]
    if model.lower().endswith(".gguf"):
        return Path(model).stem
    return model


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


def build_prompt(document: Document, asset: MediaAsset) -> str:
    ocr_text = asset.ocr.text if asset.ocr and asset.ocr.text else "(none)"
    if asset.svg_text:
        ocr_text = f"{ocr_text}\nSVG text:\n{asset.svg_text}"
    return VLM_PROMPT.format(
        ocr_text=ocr_text,
        alt=asset.original_alt or "(none)",
        caption=asset.original_caption or "(none)",
        surrounding=surrounding_text(document, asset.id) or asset.context_hint or "(none)",
    )


def surrounding_text(document: Document, asset_id: str) -> str:
    parts: list[str] = []
    for index, block in enumerate(document.blocks):
        if not isinstance(block, ImageReference) or block.asset_id != asset_id:
            continue
        for look in range(max(0, index - 2), index):
            text = _block_text(document.blocks[look])
            if text:
                parts.append(text)
        for look in range(index + 1, min(len(document.blocks), index + 3)):
            text = _block_text(document.blocks[look])
            if text:
                parts.append(text)
        break
    return "\n".join(parts)[:1500]


def parse_vision_json(raw: str, model_name: str) -> VisionResult:
    payload = _extract_json(raw)
    if payload is None:
        return VisionResult(
            model=model_name,
            description=(raw or "").strip()[:2000],
            uncertainties=["Model did not return valid JSON."],
        )
    visible = payload.get("visible_text") or []
    relations = payload.get("relationships") or []
    uncertain = payload.get("uncertainties") or []
    if isinstance(visible, str):
        visible = [visible]
    if isinstance(relations, str):
        relations = [relations]
    if isinstance(uncertain, str):
        uncertain = [uncertain]
    description = str(payload.get("description") or "").strip()
    if not description:
        description = (raw or "").strip()[:2000]
        uncertain = list(uncertain) + ["JSON had an empty description."]
    return VisionResult(
        model=model_name,
        type=str(payload["type"]) if payload.get("type") else None,
        description=description,
        visible_text=[str(item) for item in visible if item],
        relationships=[str(item) for item in relations if item],
        uncertainties=[str(item) for item in uncertain if item],
    )


def _extract_json(raw: str) -> dict | None:
    if not raw:
        return None
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _block_text(block: ContentBlock) -> str:
    if isinstance(block, ImageReference):
        return ""
    if hasattr(block, "text"):
        return str(getattr(block, "text") or "")
    if isinstance(block, CodeBlock):
        return block.code
    return ""


def _resolve_model_path(config: VisionConfig) -> str | None:
    return config.model_path or os.environ.get("AI_SCRAPER_VLM_MODEL")


def _llamacpp_chat_handler(mmproj_path: str | None):
    if not mmproj_path:
        return None
    try:
        from llama_cpp.llama_chat_format import Qwen25VLChatHandler as Handler
    except Exception:
        try:
            from llama_cpp.llama_chat_format import Qwen2VLChatHandler as Handler
        except Exception:
            return None
    try:
        return Handler(clip_model_path=mmproj_path)
    except Exception:
        return None


def _completion_text(completion: object) -> str:
    if isinstance(completion, dict):
        choices = completion.get("choices") or []
        if choices:
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part) for part in content
                )
    return str(completion)


def _vision_images(messages: list, image_path: Path):
    try:
        from qwen_vl_utils import process_vision_info

        images, _videos = process_vision_info(messages)
        if images:
            return images
    except Exception:
        pass
    from PIL import Image

    return [Image.open(image_path).convert("RGB")]
