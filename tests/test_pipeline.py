import io
from pathlib import Path

import httpx
import pytest
from PIL import Image

from ai_web_scraper.config import AppConfig
from ai_web_scraper.exceptions import ScraperError
from ai_web_scraper.pipeline import scrape_urls
from tests.conftest import read_fixture


def _png() -> bytes:
    image = Image.new("RGB", (20, 12), (12, 80, 180))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_pipeline_writes_canonical_outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    html = read_fixture("static_article.html")
    image_html = read_fixture("images.html")
    diagram = _png()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("diagram.png"):
            return httpx.Response(200, content=diagram, headers={"content-type": "image/png"})
        if path.endswith("photo.jpg"):
            return httpx.Response(200, content=diagram, headers={"content-type": "image/jpeg"})
        if path.endswith("missing.png"):
            return httpx.Response(404, text="nope")
        if "images" in path:
            return httpx.Response(200, text=image_html, headers={"content-type": "text/html"})
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
                kwargs["transport"] = httpx.MockTransport(handler)
                super().__init__(*args, **kwargs)

    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", FakeClient)

    config = AppConfig()
    config.extraction.primary = "dom"
    config.fetch.browser = "never"
    config.ocr.enabled = "off"
    config.vision.enabled = "off"
    config.cache.directory = str(tmp_path / "cache")
    config.output.css_template = str(Path("templates/default.css").resolve())
    output = tmp_path / "output"
    results = await scrape_urls(
        ["https://example.com/lesson-1", "https://example.com/images"],
        config,
        output,
        language="en",
    )
    assert len(results) == 2
    lesson_slug = results[0]
    images_slug = results[1]
    assert lesson_slug.startswith("01-")
    assert images_slug.startswith("02-")
    lesson_md = output / "MD" / f"{lesson_slug}.md"
    assert lesson_md.is_file()
    assert (output / "PDF" / f"{lesson_slug}.pdf").is_file()
    assert (output / "HTML" / f"{lesson_slug}.html").is_file()
    assert (output / "JSON" / f"{lesson_slug}.json").is_file()
    markdown = lesson_md.read_text(encoding="utf-8")
    assert "HTTP caching" in markdown
    assert (output / "PDF" / f"{lesson_slug}.pdf").stat().st_size > 0
    index = output / "MD" / "index.md"
    assert index.is_file()
    combined = index.read_text(encoding="utf-8")
    assert combined.index("HTTP caching") < combined.index("Images lesson")
    assert f"](../assets/{images_slug}/" in combined
    assert (output / "PDF" / "index.pdf").is_file()
    assert (output / "PDF" / "index.pdf").stat().st_size > 0
    assert (output / "JSON" / "index.json").is_file()


def _html_pipeline_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hits: list[str]) -> tuple[AppConfig, Path]:
    html = read_fixture("static_article.html")
    image_html = read_fixture("images.html")
    diagram = _png()

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        path = request.url.path
        if path.endswith("diagram.png") or path.endswith("photo.jpg"):
            return httpx.Response(200, content=diagram, headers={"content-type": "image/png"})
        if path.endswith("missing.png"):
            return httpx.Response(404, text="nope")
        if "images" in path:
            return httpx.Response(200, text=image_html, headers={"content-type": "text/html"})
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", FakeClient)
    config = AppConfig()
    config.extraction.primary = "dom"
    config.fetch.browser = "never"
    config.ocr.enabled = "off"
    config.vision.enabled = "off"
    config.cache.directory = str(tmp_path / "cache")
    config.cache.enabled = False
    config.output.css_template = str(Path("templates/default.css").resolve())
    return config, tmp_path / "output"


@pytest.mark.asyncio
async def test_scrape_skips_pages_that_already_have_outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hits: list[str] = []
    config, output = _html_pipeline_config(tmp_path, monkeypatch, hits)
    urls = ["https://example.com/lesson-1", "https://example.com/images"]
    first = await scrape_urls(urls, config, output, language="en")
    second_slug = first[1]
    for folder, suffix in (("MD", ".md"), ("PDF", ".pdf"), ("HTML", ".html"), ("JSON", ".json")):
        path = output / folder / f"{second_slug}{suffix}"
        path.unlink(missing_ok=True)
    hits.clear()
    again = await scrape_urls(urls, config, output, language="en")
    assert again[0] == first[0]
    assert not any("/lesson-1" in item for item in hits)
    assert any("/images" in item for item in hits)
    assert (output / "MD" / f"{second_slug}.md").is_file()


@pytest.mark.asyncio
async def test_incomplete_page_is_fetched_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hits: list[str] = []
    config, output = _html_pipeline_config(tmp_path, monkeypatch, hits)
    url = "https://example.com/lesson-1"
    results = await scrape_urls([url], config, output, language="en")
    slug = results[0]
    pdf_path = output / "PDF" / f"{slug}.pdf"
    pdf_path.unlink()
    hits.clear()
    await scrape_urls([url], config, output, language="en")
    assert any("/lesson-1" in item for item in hits)
    assert pdf_path.is_file()


@pytest.mark.asyncio
async def test_single_url_keeps_unprefixed_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    html = read_fixture("static_article.html")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", FakeClient)
    config = AppConfig()
    config.extraction.primary = "dom"
    config.fetch.browser = "never"
    config.ocr.enabled = "off"
    config.vision.enabled = "off"
    config.cache.directory = str(tmp_path / "cache")
    config.output.css_template = str(Path("templates/default.css").resolve())
    output = tmp_path / "output"
    results = await scrape_urls(
        ["https://example.com/lesson-1"],
        config,
        output,
        language="en",
    )
    assert len(results) == 1
    assert not results[0].startswith("01-")
    assert not (output / "MD" / "index.md").exists()


@pytest.mark.asyncio
async def test_login_wall_is_not_saved_as_lesson_pdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    login_html = read_fixture("login_page.html")

    def handler(request: httpx.Request) -> httpx.Response:
        if "/login" in str(request.url):
            return httpx.Response(200, text=login_html, headers={"content-type": "text/html"})
        return httpx.Response(302, headers={"location": "https://example.com/cms/system/login?required=true"})

    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("ai_web_scraper.pipeline.httpx.AsyncClient", FakeClient)
    config = AppConfig()
    config.extraction.primary = "dom"
    config.fetch.browser = "never"
    config.ocr.enabled = "off"
    config.vision.enabled = "off"
    config.cache.directory = str(tmp_path / "cache")
    output = tmp_path / "output"
    with pytest.raises(ScraperError, match="страницы входа|All URLs failed"):
        await scrape_urls(["https://example.com/lesson-1"], config, output, language="en")
    assert not (output / "PDF").exists() or not any((output / "PDF").glob("*.pdf"))
