from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import ValidationError

from ai_web_scraper.api.schemas import (
    CloseProjectRequest,
    CreateJobRequest,
    CredentialsIn,
    JournalIn,
    LockProjectPagesRequest,
    PickFolderRequest,
)
from ai_web_scraper.acquisition.auth import Credentials
from ai_web_scraper.application.dto import JobOptions, output_root
from ai_web_scraper.application.service import ApplicationService, validate_http_url
from ai_web_scraper.config import default_downloads_dir
from ai_web_scraper.exceptions import ScraperError
from ai_web_scraper.web.files import safe_under
from ai_web_scraper.web.folder_dialog import FolderDialogError, open_folder_dialog

router = APIRouter(prefix="/api")


def _service(request: Request) -> ApplicationService:
    return request.app.state.service


@router.post("/jobs")
async def create_job(payload: CreateJobRequest, request: Request) -> dict:
    service = _service(request)
    try:
        options = JobOptions.model_validate(payload.options.model_dump())
        credentials = None
        username = (payload.username or "").strip()
        if username and payload.password:
            credentials = Credentials(username=username, password=payload.password)
        job = service.create_job(payload.urls, payload.output_path, options, credentials=credentials)
        service.start_job(job.id)
    except (ScraperError, ValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"job_id": job.id, "status": job.status.value}


@router.post("/pick-folder")
async def pick_folder(payload: PickFolderRequest) -> dict:
    initial_dir = payload.initial_dir or default_downloads_dir()
    try:
        path = await asyncio.to_thread(open_folder_dialog, initial_dir)
    except FolderDialogError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"path": path}


@router.get("/projects")
async def get_project(name: Annotated[str, Query(min_length=1)], request: Request) -> dict:
    return _service(request).project_pages(name)


@router.get("/projects/sidebar")
async def list_sidebar_projects(request: Request) -> dict:
    return {"projects": _service(request).sidebar_projects()}


@router.post("/projects/close")
async def close_project(payload: CloseProjectRequest, request: Request) -> dict:
    try:
        return _service(request).close_project(payload.name)
    except ScraperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/lock")
async def lock_project_pages(payload: LockProjectPagesRequest, request: Request) -> dict:
    try:
        return _service(request).lock_project_pages(payload.name, payload.urls)
    except ScraperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/append")
async def append_project_pages(payload: LockProjectPagesRequest, request: Request) -> dict:
    try:
        return _service(request).append_project_pages(payload.name, payload.urls)
    except ScraperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/jobs")
async def list_jobs(request: Request) -> dict:
    jobs = _service(request).recent_jobs()
    return {"jobs": [job.summary() | {"status": job.status.value, "progress": job.progress} for job in jobs]}


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, request: Request) -> dict:
    job = _service(request).get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    return json.loads(job.model_dump_json())


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request) -> StreamingResponse:
    service = _service(request)
    if service.get_job(job_id) is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    queue = service.events.subscribe(job_id)

    async def generate():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield "event: ping\ndata: {}\n\n"
                    continue
                if event is None:
                    break
                yield f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"
                if event.type in {"job_completed", "job_failed", "job_cancelled"}:
                    break
        finally:
            service.events.unsubscribe(job_id, queue)

    return StreamingResponse(generate(), media_type="text/event-stream")


@router.post("/jobs/{job_id}/credentials")
async def submit_credentials(job_id: str, payload: CredentialsIn, request: Request) -> dict:
    service = _service(request)
    try:
        service.submit_credentials(job_id, payload.username, payload.password)
    except ScraperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/jobs/{job_id}/resume")
async def resume_job(job_id: str, request: Request) -> dict:
    try:
        job = _service(request).resume_job(job_id)
    except ScraperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"job_id": job.id, "status": job.status.value}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, request: Request) -> dict:
    try:
        job = _service(request).cancel(job_id)
    except ScraperError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"job_id": job.id, "status": job.status.value}


@router.get("/jobs/{job_id}/documents")
async def list_documents(job_id: str, request: Request) -> dict:
    service = _service(request)
    job = service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    pages = job.pages or service.collect_pages(job)
    return {"documents": [page.model_dump() for page in pages]}


@router.get("/jobs/{job_id}/documents/{document_id}")
async def get_document(job_id: str, document_id: str, request: Request) -> dict:
    job = _require_job(request, job_id)
    root = output_root(job)
    markdown = _page_file(root, "MD", document_id, "md")
    source = _page_file(root, "HTML", document_id, "html")
    meta = _page_file(root, "JSON", document_id, "json")
    pdf = _page_file(root, "PDF", document_id, "pdf")
    return {
        "id": document_id,
        "markdown": markdown.read_text(encoding="utf-8") if markdown.is_file() else "",
        "source": source.read_text(encoding="utf-8") if source.is_file() else "",
        "metadata": json.loads(meta.read_text(encoding="utf-8")) if meta.is_file() else {},
        "pdf": pdf.is_file(),
    }


@router.get("/jobs/{job_id}/assets/{asset_id}")
async def get_asset(job_id: str, asset_id: str, request: Request) -> dict:
    service = _service(request)
    job = _require_job(request, job_id)
    root = output_root(job)
    pages = job.pages or service.collect_pages(job)
    for page in pages:
        meta_path = _page_file(root, "JSON", page.directory, "json")
        if not meta_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for image in meta.get("images") or []:
            if image.get("id") == asset_id or image.get("file") == asset_id:
                rel = image.get("file")
                return {
                    **image,
                    "document_id": page.id,
                    "url": f"/api/jobs/{job_id}/files/{rel}",
                }
    raise HTTPException(status_code=404, detail="Файл не найден")


@router.get("/jobs/{job_id}/metadata")
async def job_metadata(job_id: str, request: Request) -> dict:
    job = _require_job(request, job_id)
    root = output_root(job)
    index_meta = root / "JSON" / "index.json"
    if index_meta.is_file():
        return json.loads(index_meta.read_text(encoding="utf-8"))
    return {"pages": [page.model_dump() for page in job.pages]}


@router.get("/jobs/{job_id}/files/{rel_path:path}")
async def job_file(job_id: str, rel_path: str, request: Request) -> FileResponse:
    job = _require_job(request, job_id)
    try:
        path = safe_under(output_root(job), rel_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Файл не найден")
    return FileResponse(path)


@router.post("/jobs/{job_id}/open")
async def open_artifact(
    job_id: str,
    request: Request,
    target: Annotated[str, Query()] = "folder",
    document_id: str | None = None,
) -> JSONResponse:
    job = _require_job(request, job_id)
    root = output_root(job)
    if target == "folder":
        path = root
    elif target == "index-pdf":
        path = root / "PDF" / "index.pdf"
    elif target == "index-md":
        path = root / "MD" / "index.md"
    elif target in {"pdf", "markdown"} and document_id:
        path = _page_file(root, "PDF" if target == "pdf" else "MD", document_id, "pdf" if target == "pdf" else "md")
    else:
        raise HTTPException(status_code=400, detail="Неизвестная цель открытия")
    if not path.exists():
        raise HTTPException(status_code=404, detail="Файл не найден")
    reveal_path(path)
    return JSONResponse({"opened": str(path)})


@router.get("/config")
async def get_config(request: Request) -> dict:
    service = _service(request)
    return {
        "settings": service.load_ui_settings(),
        "dependencies": service.dependency_status(),
        "cache": service.cache_stats(),
        "core": json.loads(service.config.model_dump_json()),
    }


@router.put("/config")
async def put_config(payload: dict, request: Request) -> dict:
    _service(request).save_ui_settings(payload)
    return {"ok": True}


@router.post("/cache/clear")
async def clear_cache(request: Request) -> dict:
    return {"ok": True, "cache": _service(request).clear_cache()}


@router.post("/journal")
async def add_journal_entry(payload: JournalIn, request: Request) -> dict:
    entry = _service(request).record_error(
        payload.message,
        source=payload.source or "ui",
        job_id=payload.job_id,
        path=payload.path,
        detail=payload.detail,
    )
    return {"ok": True, "entry": entry}


@router.get("/journal")
async def list_journal(request: Request, limit: int = 200) -> dict:
    return {"entries": _service(request).journal.list_entries(limit=limit)}


@router.get("/validate-url")
async def check_url(url: str) -> dict:
    try:
        validate_http_url(url)
    except ScraperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "url": url}


def _require_job(request: Request, job_id: str):
    job = _service(request).get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    return job


def _page_file(root: Path, subdir: str, document_id: str, ext: str) -> Path:
    try:
        return safe_under(root / subdir, f"{document_id}.{ext}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def reveal_path(path: Path) -> None:
    import subprocess
    import sys

    resolved = str(path)
    if sys.platform == "darwin":
        subprocess.Popen(["open", resolved], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform == "win32":
        subprocess.Popen(["cmd", "/c", "start", "", resolved], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", resolved], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
