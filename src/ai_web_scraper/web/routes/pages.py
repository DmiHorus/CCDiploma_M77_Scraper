from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ai_web_scraper.application.dto import JobStatus, output_root
from ai_web_scraper.application.resume import INTERRUPT_MESSAGE
from ai_web_scraper.application.service import stages_for_options
from ai_web_scraper.web.files import safe_under

router = APIRouter()

_STAGE_ACTIVITY = {
    "FETCH": "Загрузка страницы",
    "EXTRACT": "Разбор содержимого",
    "MEDIA": "Скачивание изображений",
    "OCR": "Распознавание текста на изображениях",
    "VISION": "Описание диаграмм",
    "BUILD": "Сборка документов",
    "PDF": "Сборка PDF",
    "DONE": "Сохранение результатов",
    "AUTH": "Вход на сайт",
}

_DONE_STATUSES = {JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS}
_STOPPED_STATUSES = {JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.INTERRUPTED}


def templates(request: Request):
    return request.app.state.templates


def render(request: Request, name: str, **context) -> HTMLResponse:
    service = request.app.state.service
    context.setdefault("jobs", service.recent_jobs())
    context.setdefault("projects", service.sidebar_projects())
    context.setdefault("nav", _nav_context(request, service, **context))
    context.setdefault("active_project", context["nav"].get("project"))
    return templates(request).TemplateResponse(request, name, context)


def _nav_context(request: Request, service, **context) -> dict:
    job = context.get("job")
    stage = context.get("nav_stage") or "setup"
    name = (context.get("nav_project") or request.query_params.get("project") or "").strip()
    if job is not None:
        name = (job.options.project_name or job.title or name or "").strip()
    items = context.get("projects") or service.sidebar_projects()
    match = next((item for item in items if item.get("name") == name), None)
    crumb_source = match or (items[0] if items and not name else None)
    job_id = job.id if job is not None else (match or crumb_source or {}).get("job_id")
    status = job.status if job is not None else None
    status_value = status.value if status is not None else (match or crumb_source or {}).get("status")
    result_ready = status in _DONE_STATUSES or status_value in {"COMPLETED", "COMPLETED_WITH_WARNINGS"}
    process_href = None
    result_href = None
    if job_id:
        process_href = f"/jobs/{job_id}?progress=1" if result_ready else f"/jobs/{job_id}"
        if result_ready:
            result_href = f"/jobs/{job_id}"
    return {
        "stage": stage,
        "project": name,
        "job_id": job_id,
        "result_ready": result_ready,
        "setup_href": f"/?project={quote(name)}" if name else "/",
        "process_href": process_href,
        "result_href": result_href,
    }


@router.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    service = request.app.state.service
    settings = service.load_ui_settings()
    saved = service.site_credentials()
    project = (request.query_params.get("project") or "").strip()
    return render(
        request,
        "index.html",
        jobs=service.recent_jobs(),
        settings=settings,
        dependencies=service.dependency_status(),
        project_names=service.recent_project_names(),
        site_username=saved.username if saved else "",
        has_saved_password=bool(saved and saved.password),
        interrupted_jobs=[
            job for job in service.recent_jobs() if job.status == JobStatus.INTERRUPTED
        ],
        nav_stage="setup",
        nav_project=project,
    )


@router.get("/journal", response_class=HTMLResponse)
async def journal_page(request: Request) -> HTMLResponse:
    service = request.app.state.service
    return render(
        request,
        "journal.html",
        jobs=service.recent_jobs(),
        entries=service.journal.list_entries(limit=300),
        nav_stage="other",
    )


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> HTMLResponse:
    service = request.app.state.service
    return render(
        request,
        "settings.html",
        settings=service.load_ui_settings(),
        dependencies=service.dependency_status(),
        jobs=service.recent_jobs(),
        cache=service.cache_stats(),
        core=service.config,
        nav_stage="other",
    )


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
async def job_page(job_id: str, request: Request) -> HTMLResponse:
    service = request.app.state.service
    job = service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    force_progress = request.query_params.get("progress") == "1"
    show_saved = request.query_params.get("view") == "result" and job.status in _STOPPED_STATUSES
    if (job.status in _DONE_STATUSES and not force_progress) or show_saved:
        pages = job.pages or service.collect_pages(job)
        selected = pages[0].id if pages else None
        return render(
            request,
            "workspace.html",
            job=job,
            pages=pages,
            selected=selected,
            partial_result=show_saved,
            total_pages=len(job.urls),
            jobs=service.recent_jobs(),
            nav_stage="result",
        )
    return render(
        request,
        "job.html",
        job=job,
        jobs=service.recent_jobs(),
        nav_stage="process",
        **progress_context(service, job),
    )


@router.get("/jobs/{job_id}/partials/progress", response_class=HTMLResponse)
async def progress_partial(job_id: str, request: Request) -> HTMLResponse:
    job = request.app.state.service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    return render(
        request,
        "partials/progress.html",
        job=job,
        nav_stage="process",
        **progress_context(request.app.state.service, job),
    )


@router.get("/jobs/{job_id}/partials/workspace", response_class=HTMLResponse)
async def workspace_partial(
    job_id: str,
    request: Request,
    document_id: str | None = None,
    tab: str = "preview",
    asset: str | None = None,
) -> HTMLResponse:
    service = request.app.state.service
    job = service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    pages = job.pages or service.collect_pages(job)
    selected = document_id or (pages[0].id if pages else None)
    markdown = source = ""
    metadata: dict = {}
    preview = ""
    if selected:
        root = output_root(job)
        md_path = safe_under(root / "MD", f"{selected}.md")
        src_path = safe_under(root / "HTML", f"{selected}.html")
        meta_path = safe_under(root / "JSON", f"{selected}.json")
        markdown = md_path.read_text(encoding="utf-8") if md_path.is_file() else ""
        source = src_path.read_text(encoding="utf-8") if src_path.is_file() else ""
        metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        html = service.preview_html(markdown)
        preview = _rewrite_media(html, job.id)
    inspector = _inspector_payload(metadata, asset)
    return render(
        request,
        "partials/workspace_body.html",
        job=job,
        pages=pages,
        selected=selected,
        tab=tab,
        preview=preview,
        markdown=markdown,
        source=source,
        metadata=metadata,
        inspector=inspector,
        asset=asset,
        nav_stage="result",
    )


def _plural_ru(count: int, one: str, few: str, many: str) -> str:
    mod10 = count % 10
    mod100 = count % 100
    if mod10 == 1 and mod100 != 11:
        word = one
    elif mod10 in {2, 3, 4} and mod100 not in {12, 13, 14}:
        word = few
    else:
        word = many
    return f"{count} {word}"


def format_elapsed_ru(seconds: int) -> str:
    total = max(0, int(seconds))
    minutes, rest = divmod(total, 60)
    if minutes == 0:
        return _plural_ru(rest, "секунда", "секунды", "секунд")
    return (
        f"{_plural_ru(minutes, 'минута', 'минуты', 'минут')} "
        f"{_plural_ru(rest, 'секунда', 'секунды', 'секунд')}"
    )


def live_activity(job) -> str:
    status = job.status
    if status == JobStatus.PENDING:
        return "В очереди — ожидание свободного слота"
    if status == JobStatus.AWAITING_CREDENTIALS:
        return "Ожидание входа на сайт"
    if status == JobStatus.INTERRUPTED:
        return "Обработка прервана, можно продолжить"
    if status == JobStatus.CANCELLED:
        return "Задача отменена"
    if status == JobStatus.FAILED:
        return "Обработка завершилась с ошибкой"
    if status in _DONE_STATUSES:
        return "Обработка завершена"
    extra = job.extra or {}
    media = extra.get("media_progress") or ""
    activity = extra.get("vision_status") or extra.get("activity") or ""
    stage = job.current_stage or ""
    stage_text = _STAGE_ACTIVITY.get(stage, "")
    parts: list[str] = []
    if stage_text:
        parts.append(stage_text)
    if media and (stage == "MEDIA" or "image" in str(activity).lower()):
        parts.append(f"изображения {media}")
    elif activity and activity not in parts:
        parts.append(str(activity))
    total = len(job.urls or [])
    done = extra.get("pages_completed")
    if isinstance(done, int) and total:
        current = min(done + 1, total) if status == JobStatus.RUNNING else min(done, total)
        parts.append(f"страница {current} из {total}")
    return " · ".join(parts) if parts else "Идёт обработка"


def format_eta_ru(seconds: float) -> str:
    """Rough «about N» wording for the time left; whole minutes once past a minute."""
    total = max(0, int(seconds))
    if total < 60:
        return "меньше минуты"
    minutes = (total + 30) // 60
    return _plural_ru(minutes, "минута", "минуты", "минут")


def page_summary(job, remaining_count: int | None = None) -> dict:
    """Page counter and a simple time-left estimate for the progress card.

    The counter follows what is really on disk (total minus remaining) so it
    agrees with the page list after a resume; the time estimate uses the speed
    of this run only (``pages_completed`` counts pages finished in this run).
    """
    total = len(job.urls or [])
    extra = job.extra or {}
    run_done = extra.get("pages_completed")
    run_done = max(int(run_done), 0) if isinstance(run_done, int) else 0
    done = total - remaining_count if remaining_count is not None else min(run_done, total)
    done = max(0, min(done, total))
    active = job.status in {JobStatus.RUNNING, JobStatus.AWAITING_CREDENTIALS}
    eta = None
    if job.status == JobStatus.RUNNING and run_done >= 1 and done < total and job.started_at:
        started = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=UTC)
        elapsed = (datetime.now(UTC) - started).total_seconds()
        eta = format_eta_ru(elapsed / run_done * (total - done))
    return {
        "total": total,
        "done": done,
        "current": min(done + 1, total) if active else done,
        "eta": eta,
    }


def page_rows(job, remaining: list[str]) -> list[dict]:
    """Per-page state for the processing screen: done / current / failed / waiting."""
    pending = set(remaining)
    running = job.status in (JobStatus.RUNNING, JobStatus.AWAITING_CREDENTIALS)
    stopped = job.status in _STOPPED_STATUSES
    rows: list[dict] = []
    for index, url in enumerate(job.urls, start=1):
        if url not in pending:
            state = "done"
        elif url == job.current_url and running:
            state = "current"
        elif url == job.current_url and stopped:
            state = "failed"
        else:
            state = "waiting"
        rows.append({"index": index, "url": url, "state": state})
    return rows


def progress_context(service, job) -> dict:
    """Template context shared by the processing page and its live partial."""
    remaining = service.remaining_urls(job)
    errors = [item for item in job.errors if item != INTERRUPT_MESSAGE]
    behind = service.runner.running
    return {
        "stages": stages_for_options(job.options),
        "elapsed": _elapsed(job),
        "page_rows": page_rows(job, remaining),
        "remaining_count": len(remaining),
        "completed_count": len(job.urls) - len(remaining),
        "error_count": len(errors),
        "page_summary": page_summary(job, len(remaining)),
        "queued_behind": job.status == JobStatus.PENDING and behind not in (None, job.id),
        "live_activity": live_activity(job),
    }


def _elapsed(job) -> str:
    if not job.started_at:
        return "—"
    end = job.finished_at or datetime.now(UTC)
    started = job.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    return format_elapsed_ru(int((end - started).total_seconds()))


def _rewrite_media(html: str, job_id: str) -> str:
    prefix = f"/api/jobs/{job_id}/files/"

    def repl(match: re.Match[str]) -> str:
        src = match.group(1)
        if src.startswith(("http://", "https://", "/", "data:")):
            return match.group(0)
        cleaned = src[3:] if src.startswith("../") else src
        return f'src="{prefix}{cleaned}"'

    return re.sub(r'src="([^"]+)"', repl, html)


def _inspector_payload(metadata: dict, asset_id: str | None) -> dict | None:
    images = metadata.get("images") or []
    if not images:
        return {"job": metadata, "image": None, "images": []}
    chosen = None
    if asset_id:
        chosen = next(
            (item for item in images if item.get("id") == asset_id or item.get("file") == asset_id),
            None,
        )
    if chosen is None:
        chosen = images[0]
    return {"job": metadata, "image": chosen, "images": images}
