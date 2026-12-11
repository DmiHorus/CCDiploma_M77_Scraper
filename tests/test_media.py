import asyncio
import io
from pathlib import Path

import httpx
import pytest
from PIL import Image

from ai_web_scraper.cache import FileCache
from ai_web_scraper.extraction.extractor import extract_document
from ai_web_scraper.media.downloader import MediaPipeline
from ai_web_scraper.media.normalizer import normalize_to_png
from tests.conftest import read_fixture


def _png_bytes(color: tuple[int, int, int] = (10, 20, 200), size: tuple[int, int] = (12, 8)) -> bytes:
    image = Image.new("RGB", size, color)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _jpeg_bytes() -> bytes:
    image = Image.new("RGB", (16, 10), (200, 30, 30))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def test_jpeg_normalizes_to_png_without_upscaling() -> None:
    png, width, height = normalize_to_png(_jpeg_bytes(), max_dimension=3000)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert (width, height) == (16, 10)


@pytest.mark.asyncio
async def test_duplicate_and_missing_images(tmp_path: Path) -> None:
    html = read_fixture("images.html")
    doc = extract_document(html, "https://example.com/images", primary="dom")
    diagram = _png_bytes()
    photo = _jpeg_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("diagram.png"):
            return httpx.Response(200, content=diagram, headers={"content-type": "image/png"})
        if path.endswith("photo.jpg"):
            return httpx.Response(200, content=photo, headers={"content-type": "image/jpeg"})
        return httpx.Response(404, text="missing")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        pipeline = MediaPipeline(
            client=client,
            cache=FileCache(tmp_path / "cache"),
            user_agent="test",
            referer="https://example.com/images",
        )
        assets = await pipeline.materialize(doc.media, tmp_path / "assets" / "page", slug="page")

    ok = [a for a in assets if not a.skipped]
    skipped = [a for a in assets if a.skipped]
    assert len(ok) == 3
    assert len(skipped) == 1
    files = {a.local_filename for a in ok}
    assert len(files) == 2
    for asset in ok:
        path = tmp_path / asset.local_filename
        assert path.is_file()
        Image.open(path).verify()


@pytest.mark.asyncio
async def test_svg_keeps_original_and_extracts_text(tmp_path: Path) -> None:
    svg = Path("tests/fixtures/schema.svg").read_bytes()
    html = """
    <html><body><article>
      <h1>SVG lesson</h1>
      <p>A diagram with labeled components stays in the lesson body.</p>
      <img src="/media/schema.svg" alt="Architecture diagram">
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/svg", primary="dom")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=svg, headers={"content-type": "image/svg+xml"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        pipeline = MediaPipeline(
            client=client,
            cache=FileCache(tmp_path / "cache"),
            user_agent="test",
            referer="https://example.com/svg",
        )
        assets = await pipeline.materialize(doc.media, tmp_path / "assets" / "page", slug="page")

    assert len(assets) == 1
    asset = assets[0]
    assert asset.svg_text is not None
    assert "FastAPI" in asset.svg_text
    assert asset.svg_original is not None
    assert (tmp_path / asset.svg_original).is_file()


@pytest.mark.asyncio
async def test_slow_image_is_skipped_without_blocking_others(tmp_path: Path) -> None:
    html = """
    <html><body><article>
      <h1>Mixed media</h1>
      <p>Lesson text stays in the body so extraction does not fail.</p>
      <img src="/ok.png" alt="ok">
      <img src="/slow.png" alt="slow">
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/mixed", primary="dom")
    png = _png_bytes()

    class SlowStream(httpx.AsyncByteStream):
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        async def __aiter__(self):
            yield self._payload[:4]
            await asyncio.sleep(2)
            yield self._payload[4:]

    class MixedTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("slow.png"):
                return httpx.Response(
                    200,
                    stream=SlowStream(png),
                    headers={"content-type": "image/png"},
                )
            return httpx.Response(200, content=png, headers={"content-type": "image/png"})

    async with httpx.AsyncClient(transport=MixedTransport()) as client:
        pipeline = MediaPipeline(
            client=client,
            cache=None,
            timeout=0.3,
            user_agent="test",
            referer="https://example.com/mixed",
        )
        assets = await pipeline.materialize(doc.media, tmp_path / "assets" / "page", slug="page")

    skipped = [item for item in assets if item.skipped]
    kept = [item for item in assets if not item.skipped]
    assert len(kept) == 1
    assert len(skipped) == 1
    assert "таймаут" in (skipped[0].skip_reason or "")


@pytest.mark.asyncio
async def test_oversized_image_is_skipped_while_streaming(tmp_path: Path) -> None:
    html = """
    <html><body><article>
      <h1>Huge image</h1>
      <p>Lesson text stays in the body so extraction does not fail.</p>
      <img src="/huge.png" alt="huge">
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/huge", primary="dom")
    blob = b"\x00" * (12 * 1024 * 1024 + 2048)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=blob, headers={"content-type": "image/png"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        pipeline = MediaPipeline(
            client=client,
            cache=None,
            user_agent="test",
            referer="https://example.com/huge",
        )
        assets = await pipeline.materialize(doc.media, tmp_path / "assets" / "page", slug="page")

    assert assets[0].skipped
    assert "большой" in (assets[0].skip_reason or "")

