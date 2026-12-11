from __future__ import annotations

import json
from pathlib import Path
import threading
from urllib.parse import urlparse

import httpx

from ai_web_scraper.acquisition.auth import (
    AuthenticationFailedError,
    AuthenticationRequiredError,
    CredentialProvider,
    LoginContext,
    cookies_from_storage_state,
    detect_login_form,
    perform_login,
    probe_login_form,
)
from ai_web_scraper.acquisition.fetcher import PageFetcher, _looks_like_login, is_login_wall
from ai_web_scraper.cache import FileCache
from ai_web_scraper.config import AppConfig
from ai_web_scraper.document.builder import choose_language, output_slug, write_canonical
from ai_web_scraper.document.course import CourseEntry, prefixed_slug, title_from_lesson, write_course_index
from ai_web_scraper.document.outputs import completed_slugs_by_url
from ai_web_scraper.exceptions import AcquisitionError, ExtractionError, ScraperError
from ai_web_scraper.extraction import extract_document
from ai_web_scraper.log import stage, stage_error, stage_warning
from ai_web_scraper.media import MediaPipeline
from ai_web_scraper.media.classify import classify_image
from ai_web_scraper.media.ocr import apply_ocr
from ai_web_scraper.media.vision import apply_vision
from ai_web_scraper.quality import check_document, check_outputs, check_pdf
from ai_web_scraper.rendering import render_pdf


class ScrapePipeline:
    def __init__(self, config: AppConfig, *, language: str = "auto") -> None:
        self.config = config
        self.language = language
        self.cache = FileCache(
            Path(config.cache.directory),
            enabled=config.cache.enabled,
        )
        self._auth_cookies: httpx.Cookies | None = None
        self._credentials: Credentials | None = None
        self._credential_provider: CredentialProvider | None = None
        self._job_id: str | None = None

    async def ensure_authenticated(
        self,
        urls: list[str],
        credential_provider: CredentialProvider | None,
        *,
        job_id: str | None = None,
    ) -> None:
        """Probe the first URL for a real login form and, only if one is
        found, ask for credentials and sign in before anything else runs.

        Raises AuthenticationRequiredError / AuthenticationFailedError
        (both ScraperError subclasses) when login is required but cannot be
        completed, which the caller lets propagate to stop the job before
        any page is scraped.
        """
        self._credential_provider = credential_provider
        self._job_id = job_id
        if credential_provider is not None:
            preset = getattr(credential_provider, "preset", None)
            if preset is not None:
                self._credentials = preset
        if not urls or self.config.fetch.login_check == "off" or credential_provider is None:
            return
        probe_url = urls[0]
        if self.config.fetch.browser == "never":
            # Browser rendering is explicitly disallowed: fall back to a
            # plain HTTP probe. This will miss a JS-rendered login wall
            # (no <input> in the raw HTML at all), but that follows from
            # the user's own choice to disable the browser everywhere.
            try:
                html, final_url = await self._probe(probe_url)
            except AcquisitionError:
                return
            form = detect_login_form(html, final_url)
        else:
            form, final_url = await probe_login_form(
                probe_url,
                user_agent=self.config.fetch.user_agent,
                timeout=self.config.fetch.timeout,
            )
        login_needed = form is not None or _looks_like_login(final_url)
        preset = getattr(credential_provider, "preset", None)
        if not login_needed and preset is None:
            return
        login_url = final_url if _looks_like_login(final_url) else (final_url or urls[0])
        if login_needed:
            stage("AUTH", f"Требуется вход: {login_url}")
            credentials = await credential_provider.request(
                LoginContext(url=login_url, form=form, job_id=job_id)
            )
            if credentials is None:
                raise AuthenticationRequiredError(
                    f"Требуется вход на {login_url}, но данные для входа не были предоставлены."
                )
        else:
            credentials = preset
            stage("AUTH", f"Вход по сохранённым данным: {login_url}")
        self._credentials = credentials
        try:
            await self._sign_in(login_url, credentials)
        except AuthenticationFailedError:
            if login_needed:
                raise
            stage(
                "AUTH",
                "Предварительный вход не удался; если сайт потребует авторизацию, попытка будет повторена.",
            )
            return

    def _persist_session(self, state: dict, page_url: str) -> None:
        self._auth_cookies = cookies_from_storage_state(state)
        if self.config.fetch.storage_state:
            state_path = Path(self.config.fetch.storage_state)
        else:
            domain = urlparse(page_url).netloc.replace(":", "_") or "session"
            state_path = self.cache.root / "auth" / f"{domain}.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.config.fetch.storage_state = str(state_path)

    async def _sign_in(self, login_url: str, credentials: Credentials) -> None:
        state = await perform_login(
            login_url,
            credentials,
            user_agent=self.config.fetch.user_agent,
            timeout=self.config.fetch.timeout,
        )
        self._persist_session(state, login_url)
        stage("AUTH", "Вход выполнен успешно; сессия будет использована до конца этой задачи.")

    async def _recover_login_wall(self, login_url: str) -> bool:
        credentials = self._credentials
        if credentials is None and self._credential_provider is not None:
            credentials = await self._credential_provider.request(
                LoginContext(url=login_url, form=None, job_id=self._job_id)
            )
            self._credentials = credentials
        if credentials is None:
            return False
        stage("AUTH", f"Повторный вход по адресу страницы авторизации: {login_url}")
        await self._sign_in(login_url, credentials)
        return True

    async def _probe(self, url: str) -> tuple[str, str]:
        headers = {"User-Agent": self.config.fetch.user_agent}
        timeout = httpx.Timeout(self.config.fetch.timeout)
        # A dedicated, disabled cache: an unauthenticated probe fetch must
        # never populate (or be served from) the real page cache, or the
        # first URL would keep returning the pre-login HTML after sign-in.
        probe_cache = FileCache(self.cache.root, enabled=False)
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout,
            headers=headers,
        ) as client:
            fetcher = PageFetcher(self.config.fetch, cache=probe_cache, client=client)
            result = await fetcher.fetch(url)
            return result.html, result.final_url or url

    async def scrape_url(
        self,
        url: str,
        output_root: Path,
        *,
        order: int | None = None,
        total: int | None = None,
    ) -> str:
        if not url.startswith(("http://", "https://", "file://")):
            raise AcquisitionError(f"Unsupported URL (need http(s) or file): {url}")
        warnings: list[str] = []
        headers = {"User-Agent": self.config.fetch.user_agent}
        timeout = httpx.Timeout(self.config.fetch.timeout)
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout,
            headers=headers,
            cookies=self._auth_cookies,
        ) as client:
            fetcher = PageFetcher(self.config.fetch, cache=self.cache, client=client)
            fetch = await fetcher.fetch(url)
            if is_login_wall(url, fetch.final_url):
                login_url = fetch.final_url or url
                recovered = await self._recover_login_wall(login_url)
                if recovered:
                    async with httpx.AsyncClient(
                        follow_redirects=True,
                        timeout=timeout,
                        headers=headers,
                        cookies=self._auth_cookies,
                    ) as retry_client:
                        retry_fetcher = PageFetcher(
                            self.config.fetch, cache=self.cache, client=retry_client
                        )
                        fetch = await retry_fetcher.fetch(url)
            if is_login_wall(url, fetch.final_url):
                raise AcquisitionError(
                    f"Получена страница входа ({fetch.final_url}) вместо урока. "
                    "Проверьте логин и пароль — без сессии PDF не будет соответствовать странице."
                )
            try:
                document = extract_document(
                    fetch.html,
                    fetch.final_url or url,
                    language=None if self.language == "auto" else self.language,
                    primary=self.config.extraction.primary,
                    fallback=self.config.extraction.fallback,
                    conservative_cleaning=self.config.extraction.conservative_cleaning,
                )
            except ExtractionError:
                raise
            except Exception as exc:
                raise ExtractionError(f"Extraction crashed for {url}: {exc}") from exc
            document.source_url = url
            document.language = choose_language(self.language, document)
            warnings.extend(
                check_document(
                    document,
                    loss_threshold=self.config.extraction.content_loss_threshold,
                )
            )

            slug = output_slug(document)
            if order is not None and total is not None and total > 1:
                slug = prefixed_slug(slug, order, total)
            output_root.mkdir(parents=True, exist_ok=True)
            assets_dir = output_root / "assets" / slug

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
            document.media = await media.materialize(document.media, assets_dir, slug=slug)
            for asset in document.media:
                asset.image_class = classify_image(asset)
            _, ocr_warnings = apply_ocr(
                document.media,
                output_root,
                self.config.ocr,
                cache=self.cache,
                document_language=document.language,
            )
            warnings.extend(ocr_warnings)
            for asset in document.media:
                asset.image_class = classify_image(asset)
            _, vision_warnings = apply_vision(
                document,
                output_root,
                self.config.vision,
                cache=self.cache,
            )
            warnings.extend(vision_warnings)

            markdown_path = write_canonical(
                document,
                fetch,
                output_root,
                slug,
                save_html=self.config.output.save_source_html and self.config.fetch.save_html,
                save_metadata=self.config.output.save_metadata,
                save_markdown=self.config.output.markdown,
                warnings=warnings,
            )
            if self.config.output.pdf:
                css = Path(self.config.output.css_template)
                pdf_dir = output_root / "PDF"
                pdf_dir.mkdir(parents=True, exist_ok=True)
                pdf_path = pdf_dir / f"{slug}.pdf"
                rendered = render_pdf(
                    markdown_path.read_text(encoding="utf-8"),
                    pdf_path,
                    base_url=output_root,
                    css_path=css,
                )
                if rendered is None:
                    warnings.append("PDF generation failed; Markdown and assets were saved.")
                else:
                    warnings.extend(check_pdf(pdf_path))
            if self.config.output.markdown:
                warnings.extend(check_outputs(output_root, slug, document))
            else:
                markdown_path.unlink(missing_ok=True)
            if self.config.output.save_metadata:
                _rewrite_warnings(output_root / "JSON" / f"{slug}.json", warnings)
            stage("DONE", slug)
            return slug


def _rewrite_warnings(meta: Path, warnings: list[str]) -> None:
    if not meta.is_file():
        return
    payload = json.loads(meta.read_text(encoding="utf-8"))
    payload["warnings"] = warnings
    meta.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


async def scrape_urls(
    urls: list[str],
    config: AppConfig,
    output_root: Path,
    *,
    language: str = "auto",
    cancel_event: threading.Event | None = None,
    credential_provider: CredentialProvider | None = None,
    job_id: str | None = None,
) -> list[str]:
    pipeline = ScrapePipeline(config, language=language)
    already = completed_slugs_by_url(
        output_root,
        urls,
        require_markdown=config.output.markdown,
        require_pdf=config.output.pdf,
        require_json=config.output.save_metadata,
    )
    pending = [url for url in urls if url not in already]
    if pending:
        await pipeline.ensure_authenticated(pending, credential_provider, job_id=job_id)
    results: list[str] = []
    failures: list[str] = []
    entries: list[CourseEntry] = []
    total = len(urls)
    for index, url in enumerate(urls, start=1):
        if cancel_event is not None and cancel_event.is_set():
            stage_warning("DONE", "Job cancelled")
            break
        saved = already.get(url)
        if saved:
            stage("DONE", f"Страница {index}/{total}: уже сохранена ({saved})")
            results.append(saved)
            entries.append(
                CourseEntry(
                    order=index,
                    url=url,
                    slug=saved,
                    title=title_from_lesson(output_root, saved),
                )
            )
            continue
        try:
            slug = await pipeline.scrape_url(
                url,
                output_root,
                order=index,
                total=total,
            )
            results.append(slug)
            entries.append(
                CourseEntry(
                    order=index,
                    url=url,
                    slug=slug,
                    title=title_from_lesson(output_root, slug),
                )
            )
        except (AcquisitionError, ExtractionError, ScraperError) as exc:
            stage_error("DONE", f"Страница {index}/{total}: {exc}")
            failures.append(f"{url}: {exc}")
            entries.append(CourseEntry(order=index, url=url, error=str(exc)))
    if failures and not results:
        raise ScraperError("All URLs failed:\n" + "\n".join(failures))
    if failures:
        stage_warning("DONE", f"{len(failures)} URL(s) failed")
    if total > 1:
        css = Path(config.output.css_template)
        write_course_index(
            output_root,
            entries,
            pdf=config.output.pdf,
            css_path=css,
        )
    return results
