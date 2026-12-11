from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

from ai_web_scraper.config import VisionConfig
from ai_web_scraper.log import stage_warning

_HF_MODELS = {
    "qwen2.5-vl-7b": "Qwen/Qwen2.5-VL-7B-Instruct",
    "qwen2.5-vl-7b-instruct": "Qwen/Qwen2.5-VL-7B-Instruct",
    "qwen2.5-vl-3b": "Qwen/Qwen2.5-VL-3B-Instruct",
    "qwen2.5-vl-3b-instruct": "Qwen/Qwen2.5-VL-3B-Instruct",
}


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
