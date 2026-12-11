from __future__ import annotations

import asyncio
import base64
import re
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ai_web_scraper.cache import FileCache
from ai_web_scraper.log import EventKind, stage, stage_warning
from ai_web_scraper.media.dedup import ContentDeduper, sha256_bytes
from ai_web_scraper.media.normalizer import is_svg, normalize_to_png
from ai_web_scraper.media.svg import extract_svg_text
from ai_web_scraper.models import MediaAsset

_DATA_URI = re.compile(r"^data:([^;,]+)?(;base64)?,(.*)$", re.DOTALL)
_MAX_IMAGE_BYTES = 12 * 1024 * 1024
_NORMALIZE_TIMEOUT = 15.0
_DOWNLOAD_CONCURRENCY = 4
_CONNECT_TIMEOUT = 8.0


class MediaPipeline:
    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        cache: FileCache | None,
        max_dimension: int = 3000,
        preserve_svg: bool = True,
        deduplicate: bool = True,
        timeout: float = 12.0,
        user_agent: str,
        referer: str | None = None,
    ) -> None:
        self.client = client
        self.cache = cache
        self.max_dimension = max_dimension
        self.preserve_svg = preserve_svg
        self.deduplicate = deduplicate
        self.timeout = timeout
        self.user_agent = user_agent
        self.referer = referer
        self.deduper = ContentDeduper()
        self._lock = asyncio.Lock()

    async def materialize(self, assets: list[MediaAsset], assets_dir: Path, *, slug: str) -> list[MediaAsset]:
        assets_dir.mkdir(parents=True, exist_ok=True)
        total = len(assets)
        stage("MEDIA", f"0/{total} images", kind=EventKind.MEDIA_COUNT, done=0, total=total)
        if total == 0:
            return []
        output: list[MediaAsset | None] = [None] * total
        duplicates = 0
        completed = 0
        sem = asyncio.Semaphore(_DOWNLOAD_CONCURRENCY)

        async def run(index: int, asset: MediaAsset) -> None:
            nonlocal completed, duplicates
            async with sem:
                updated, was_duplicate = await self._process_one(asset, assets_dir, index, slug)
            async with self._lock:
                output[index] = updated
                if was_duplicate:
                    duplicates += 1
                completed += 1
                stage("MEDIA", f"{completed}/{total} images", kind=EventKind.MEDIA_COUNT, done=completed, total=total)

        await asyncio.gather(*(run(i, asset) for i, asset in enumerate(assets)))
        if duplicates:
            stage("MEDIA", f"{duplicates} duplicate images skipped")
        return [item if item is not None else assets[i] for i, item in enumerate(output)]

    async def _process_one(
        self,
        asset: MediaAsset,
        assets_dir: Path,
        image_index: int,
        slug: str,
    ) -> tuple[MediaAsset, bool]:
        try:
            raw, mime = await self._load_bytes(asset)
        except Exception as exc:
            stage_warning(
                "MEDIA",
                f"failed to download {asset.source_url}: {exc}",
            )
            asset.skipped = True
            asset.skip_reason = str(exc)
            return asset, False

        digest = sha256_bytes(raw)
        asset.sha256 = digest
        asset.mime_type = mime or asset.mime_type

        async with self._lock:
            existing = self.deduper.seen(digest) if self.deduplicate else None
            if existing:
                asset.local_filename = existing
                return asset, True

        svg = is_svg(raw, mime, asset.original_filename)
        if svg:
            asset.svg_text = extract_svg_text(raw)
        stem = f"image_{image_index + 1:03d}"
        try:
            png_bytes, width, height = await asyncio.wait_for(
                asyncio.to_thread(
                    normalize_to_png,
                    raw,
                    max_dimension=self.max_dimension,
                    mime_type=mime,
                    filename=asset.original_filename,
                ),
                timeout=_NORMALIZE_TIMEOUT,
            )
        except asyncio.TimeoutError:
            asset.skipped = True
            asset.skip_reason = "таймаут преобразования изображения"
            stage_warning("MEDIA", f"{asset.source_url}: {asset.skip_reason}")
            return asset, False
        except Exception as exc:
            if svg and self.preserve_svg:
                svg_name = f"{stem}.original.svg"
                (assets_dir / svg_name).write_bytes(raw)
                asset.svg_original = f"assets/{slug}/{svg_name}"
                asset.skipped = True
                asset.skip_reason = f"SVG could not be rasterized: {exc}"
                stage_warning("MEDIA", f"{asset.source_url}: {asset.skip_reason}")
                return asset, False
            asset.skipped = True
            asset.skip_reason = str(exc)
            stage_warning("MEDIA", f"failed to normalize {asset.source_url}: {exc}")
            return asset, False

        local_name = f"{stem}.png"
        (assets_dir / local_name).write_bytes(png_bytes)
        asset.local_filename = f"assets/{slug}/{local_name}"
        asset.width = width
        asset.height = height
        if svg and self.preserve_svg:
            svg_name = f"{stem}.original.svg"
            (assets_dir / svg_name).write_bytes(raw)
            asset.svg_original = f"assets/{slug}/{svg_name}"
        async with self._lock:
            already = self.deduper.seen(digest) if self.deduplicate else None
            if already:
                asset.local_filename = already
                return asset, True
            self.deduper.remember(digest, asset.local_filename)
        if self.cache:
            self.cache.put_image(asset.source_url, digest, raw, {"mime_type": mime})
        return asset, False

    async def _load_bytes(self, asset: MediaAsset) -> tuple[bytes, str | None]:
        source = asset.source_url or ""
        if source.startswith("data:"):
            return _decode_data_uri(source)

        if self.cache:
            cached = self.cache.get_image_by_url(source)
            if cached:
                return cached["data"], cached.get("mime_type")

        parsed = urlparse(source)
        if parsed.scheme in {"javascript", "blob", "about"}:
            raise ValueError(f"неподдерживаемый источник изображения: {parsed.scheme}")
        if parsed.scheme == "file":
            data = Path(parsed.path).read_bytes()
            return data, None
        if parsed.scheme in {"", "file"} and Path(source).is_file():
            return Path(source).read_bytes(), None

        return await self._download_http(source)

    async def _download_http(self, source: str) -> tuple[bytes, str | None]:
        headers = {"User-Agent": self.user_agent, "Accept": "image/*,*/*;q=0.8"}
        if self.referer:
            headers["Referer"] = self.referer
        timeout = httpx.Timeout(
            connect=min(_CONNECT_TIMEOUT, self.timeout),
            read=self.timeout,
            write=min(8.0, self.timeout),
            pool=min(8.0, self.timeout),
        )
        try:
            async with self.client.stream(
                "GET", source, headers=headers, timeout=timeout, follow_redirects=True
            ) as response:
                response.raise_for_status()
                mime = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                if mime.startswith("text/html") or mime == "text/plain":
                    raise ValueError(f"вместо изображения получена страница ({mime or 'unknown'})")
                length = response.headers.get("content-length")
                if length and length.isdigit() and int(length) > _MAX_IMAGE_BYTES:
                    raise ValueError("файл изображения слишком большой")

                async def consume() -> bytes:
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > _MAX_IMAGE_BYTES:
                            raise ValueError("файл изображения слишком большой")
                        chunks.append(chunk)
                    return b"".join(chunks)

                data = await asyncio.wait_for(consume(), timeout=self.timeout)
        except httpx.TimeoutException as exc:
            raise TimeoutError(f"таймаут загрузки изображения ({self.timeout:.0f} с)") from exc
        except TimeoutError as exc:
            raise TimeoutError(f"таймаут загрузки изображения ({self.timeout:.0f} с)") from exc
        if self.cache:
            self.cache.put_image(source, sha256_bytes(data), data, {"mime_type": mime})
        return data, mime


def _decode_data_uri(uri: str) -> tuple[bytes, str | None]:
    match = _DATA_URI.match(uri)
    if not match:
        raise ValueError("Invalid data URI")
    mime = match.group(1) or "application/octet-stream"
    is_base64 = bool(match.group(2))
    payload = match.group(3)
    data = base64.b64decode(payload) if is_base64 else payload.encode("utf-8")
    return data, mime
