from __future__ import annotations

import io

from PIL import Image


def is_svg(data: bytes, mime_type: str | None = None, filename: str | None = None) -> bool:
    if mime_type and "svg" in mime_type.lower():
        return True
    if filename and filename.lower().endswith(".svg"):
        return True
    head = data.lstrip()[:200].lower()
    return head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:800].lower())


def normalize_to_png(
    data: bytes,
    *,
    max_dimension: int = 3000,
    mime_type: str | None = None,
    filename: str | None = None,
) -> tuple[bytes, int, int]:
    if is_svg(data, mime_type, filename):
        data = _rasterize_svg(data)
    image = Image.open(io.BytesIO(data))
    image.load()
    if getattr(image, "n_frames", 1) > 1:
        image.seek(0)
    image = _to_safe_mode(image)
    width, height = image.size
    longest = max(width, height)
    if longest > max_dimension:
        scale = max_dimension / longest
        image = image.resize(
            (max(1, int(width * scale)), max(1, int(height * scale))),
            Image.Resampling.LANCZOS,
        )
        width, height = image.size
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue(), width, height


def _to_safe_mode(image: Image.Image) -> Image.Image:
    if image.mode in {"RGB", "RGBA"}:
        return image
    if image.mode in {"P", "LA", "PA"}:
        return image.convert("RGBA")
    if image.mode == "CMYK":
        return image.convert("RGB")
    if image.mode == "L":
        return image.convert("RGB")
    return image.convert("RGBA" if "A" in image.mode else "RGB")


def _rasterize_svg(data: bytes) -> bytes:
    try:
        import cairosvg
    except ImportError as exc:
        raise RuntimeError(
            "SVG rasterization requires cairosvg. Install with: uv sync --extra svg"
        ) from exc
    return cairosvg.svg2png(bytestring=data)
