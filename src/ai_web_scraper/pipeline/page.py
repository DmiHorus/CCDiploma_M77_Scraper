from __future__ import annotations

import json
from pathlib import Path

import httpx

from ai_web_scraper.acquisition.auth import CredentialProvider
from ai_web_scraper.acquisition.fetcher import FetchResult, PageFetcher, is_login_wall
from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import AppConfig
from ai_web_scraper.document.builder import choose_language, output_slug, write_canonical
from ai_web_scraper.document.course import prefixed_slug
from ai_web_scraper.exceptions import AcquisitionError, ExtractionError
from ai_web_scraper.extraction import extract_document
from ai_web_scraper.log import EventKind, stage
from ai_web_scraper.media import MediaPipeline
from ai_web_scraper.media.classify import classify_image
from ai_web_scraper.media.ocr import apply_ocr
from ai_web_scraper.media.vision import apply_vision
from ai_web_scraper.models import Document
from ai_web_scraper.pipeline.session import AuthSession
from ai_web_scraper.quality import check_document, check_outputs, check_pdf
from ai_web_scraper.rendering import render_pdf


class PageJob:
    """One page's trip through the pipeline, one method per stage."""

    def __init__(
        self,
        url: str,
        output_root: Path,
        *,
        config: AppConfig,
        language: str,
        cache: FileCache,
        session: AuthSession,
        order: int | None = None,
        total: int | None = None,
    ) -> None:
        self.url = url
        self.output_root = output_root
        self.config = config
        self.language = language
        self.cache = cache
        self.session = session
        self.order = order
        self.total = total
        self.warnings: list[str] = []

    async def run(self) -> str:
        if not self.url.startswith(("http://", "https://", "file://")):
            raise AcquisitionError(f"Unsupported URL (need http(s) or file): {self.url}")
        stage("FETCH", f"Загрузка страницы: {self.url}", url=self.url)
        async with self._client() as client:
            fetch = await self._fetch(client)
            document = self._extract(fetch)
            slug = self._slug(document)
            self.output_root.mkdir(parents=True, exist_ok=True)
            await self._materialize_media(client, document, fetch, slug)
            self._enrich(document)
            markdown_path = self._write(document, fetch, slug)
            self._render_pdf(markdown_path, slug)
            self._check_outputs(document, slug, markdown_path)
            stage("DONE", slug, kind=EventKind.PAGE_DONE)
            return slug

    # --- stages -----------------------------------------------------------

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(self.config.fetch.timeout),
            headers={"User-Agent": self.config.fetch.user_agent},
            cookies=self.session.cookies,
        )

    async def _fetch(self, client: httpx.AsyncClient) -> FetchResult:
        fetch = await self._fetcher(client).fetch(self.url)
        if is_login_wall(self.url, fetch.final_url) and await self.session.recover_login_wall(
            fetch.final_url or self.url
        ):
            async with self._client() as retry_client:
                fetch = await self._fetcher(retry_client).fetch(self.url)
        if is_login_wall(self.url, fetch.final_url):
            raise AcquisitionError(
                f"Получена страница входа ({fetch.final_url}) вместо урока. "
                "Проверьте логин и пароль — без сессии PDF не будет соответствовать странице."
            )
        return fetch

    def _fetcher(self, client: httpx.AsyncClient) -> PageFetcher:
        return PageFetcher(self.session.fetch_config, cache=self.cache, client=client)

    def _extract(self, fetch: FetchResult) -> Document:
        try:
            document = extract_document(
                fetch.html,
                fetch.final_url or self.url,
                language=None if self.language == "auto" else self.language,
                primary=self.config.extraction.primary,
                fallback=self.config.extraction.fallback,
                conservative_cleaning=self.config.extraction.conservative_cleaning,
            )
        except ExtractionError:
            raise
        except Exception as exc:
            raise ExtractionError(f"Extraction crashed for {self.url}: {exc}") from exc
        document.source_url = self.url
        document.language = choose_language(self.language, document)
        self.warnings.extend(
            check_document(
                document,
                loss_threshold=self.config.extraction.content_loss_threshold,
            )
        )
        return document

    def _slug(self, document: Document) -> str:
        slug = output_slug(document)
        if self.order is not None and self.total is not None and self.total > 1:
            slug = prefixed_slug(slug, self.order, self.total)
        return slug

    async def _materialize_media(
        self, client: httpx.AsyncClient, document: Document, fetch: FetchResult, slug: str
    ) -> None:
        media = MediaPipeline(
            client=client,
            cache=self.cache,
            max_dimension=self.config.media.max_dimension,
            preserve_svg=self.config.media.preserve_svg,
            deduplicate=self.config.media.deduplicate,
            timeout=self.config.media.download_timeout,
            user_agent=self.config.fetch.user_agent,
            referer=fetch.final_url,
        )
        assets_dir = self.output_root / "assets" / slug
        document.media = await media.materialize(document.media, assets_dir, slug=slug)

    def _enrich(self, document: Document) -> None:
        """Classify images, then run OCR and the vision model over them."""
        for asset in document.media:
            asset.image_class = classify_image(asset)
        _, ocr_warnings = apply_ocr(
            document.media,
            self.output_root,
            self.config.ocr,
            cache=self.cache,
            document_language=document.language,
        )
        self.warnings.extend(ocr_warnings)
        for asset in document.media:
            asset.image_class = classify_image(asset)
        _, vision_warnings = apply_vision(
            document,
            self.output_root,
            self.config.vision,
            cache=self.cache,
        )
        self.warnings.extend(vision_warnings)

    def _write(self, document: Document, fetch: FetchResult, slug: str) -> Path:
        return write_canonical(
            document,
            fetch,
            self.output_root,
            slug,
            save_html=self.config.output.save_source_html and self.config.fetch.save_html,
            save_metadata=self.config.output.save_metadata,
            save_markdown=self.config.output.markdown,
            warnings=self.warnings,
        )

    def _render_pdf(self, markdown_path: Path, slug: str) -> None:
        if not self.config.output.pdf:
            return
        pdf_dir = self.output_root / "PDF"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = pdf_dir / f"{slug}.pdf"
        rendered = render_pdf(
            markdown_path.read_text(encoding="utf-8"),
            pdf_path,
            base_url=self.output_root,
            css_path=Path(self.config.output.css_template),
        )
        if rendered is None:
            self.warnings.append("PDF generation failed; Markdown and assets were saved.")
        else:
            self.warnings.extend(check_pdf(pdf_path))

    def _check_outputs(self, document: Document, slug: str, markdown_path: Path) -> None:
        if self.config.output.markdown:
            self.warnings.extend(check_outputs(self.output_root, slug, document))
        else:
            markdown_path.unlink(missing_ok=True)
        if self.config.output.save_metadata:
            _rewrite_warnings(self.output_root / "JSON" / f"{slug}.json", self.warnings)


def _rewrite_warnings(meta: Path, warnings: list[str]) -> None:
    if not meta.is_file():
        return
    payload = json.loads(meta.read_text(encoding="utf-8"))
    payload["warnings"] = warnings
    meta.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class ScrapePipeline:
    """Scraping entry point: holds the run-wide cache and login session."""

    def __init__(self, config: AppConfig, *, language: str = "auto") -> None:
        self.config = config
        self.language = language
        self.cache = FileCache(
            Path(config.cache.directory),
            enabled=config.cache.enabled,
        )
        self.session = AuthSession(config, self.cache)

    async def ensure_authenticated(
        self,
        urls: list[str],
        credential_provider: CredentialProvider | None,
        *,
        job_id: str | None = None,
    ) -> None:
        await self.session.ensure_authenticated(urls, credential_provider, job_id=job_id)

    async def scrape_url(
        self,
        url: str,
        output_root: Path,
        *,
        order: int | None = None,
        total: int | None = None,
    ) -> str:
        return await PageJob(
            url,
            output_root,
            config=self.config,
            language=self.language,
            cache=self.cache,
            session=self.session,
            order=order,
            total=total,
        ).run()
