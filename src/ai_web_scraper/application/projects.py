from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from ai_web_scraper.application.dto import ACTIVE_STATUSES, Job, JobStatus, output_root
from ai_web_scraper.application.jobs import JobStore
from ai_web_scraper.application.urls import unique_http_urls
from ai_web_scraper.config import AppConfig
from ai_web_scraper.document.outputs import completed_slugs_by_url
from ai_web_scraper.exceptions import ScraperError


class ProjectRegistry:
    """Projects open in the UI and the locked page catalog.

    Persists to ``open_projects.json`` and ``projects.json`` in the cache directory.
    """

    def __init__(self, config: AppConfig, store: JobStore, cancel: Callable[[str], Job]) -> None:
        self.config = config
        self.store = store
        self._cancel = cancel
        self._lock = threading.Lock()

    def recent_project_names(self, limit: int = 20) -> list[str]:
        return [item["name"] for item in self.sidebar_projects(limit=limit)]

    def sidebar_projects(self, limit: int = 40) -> list[dict]:
        """Projects currently loaded in the UI — not job or catalog history."""
        records = self._read_open_projects()
        ranked = sorted(
            records.items(),
            key=lambda item: str((item[1] or {}).get("opened_at") or ""),
            reverse=True,
        )
        items: list[dict] = []
        for name, rec in ranked:
            label = (name or "").strip()
            if not label:
                continue
            rec = rec if isinstance(rec, dict) else {}
            job = self.store.get(rec.get("job_id") or "") if rec.get("job_id") else None
            if job is None:
                job = self._latest_job_for_project(label)
            items.append(
                {
                    "name": label,
                    "status": job.status.value if job else str(rec.get("status") or "PENDING"),
                    "job_id": job.id if job else rec.get("job_id"),
                    "output_path": (job.output_path if job else rec.get("output_path")) or "",
                }
            )
            if len(items) >= limit:
                break
        return items

    def open_project(
        self,
        project_name: str,
        *,
        job_id: str | None = None,
        output_path: str | None = None,
    ) -> dict:
        name = (project_name or "").strip()
        if not name:
            return {}
        with self._lock:
            records = self._read_open_projects()
            rec = records.get(name) if isinstance(records.get(name), dict) else {}
            if job_id:
                rec["job_id"] = job_id
            if output_path:
                rec["output_path"] = output_path
            rec["opened_at"] = datetime.now(UTC).isoformat()
            rec["name"] = name
            records[name] = rec
            self._write_open_projects(records)
        return rec

    def close_project(self, project_name: str) -> dict:
        name = (project_name or "").strip()
        if not name:
            raise ScraperError("Укажите название проекта, чтобы закрыть его.")
        cancelled: list[str] = []
        for job in self.store.recent(limit=200):
            job_name = (job.options.project_name or job.title or "").strip()
            if job_name != name:
                continue
            if job.status in ACTIVE_STATUSES or job.status == JobStatus.INTERRUPTED:
                self._cancel(job.id)
                cancelled.append(job.id)
        with self._lock:
            catalog = self._read_project_catalog()
            catalog.pop(name, None)
            self._write_project_catalog(catalog)
            records = self._read_open_projects()
            records.pop(name, None)
            self._write_open_projects(records)
        return {"closed": name, "cancelled": cancelled}

    def urls_for_project(self, project_name: str, *, limit: int = 500) -> list[str]:
        return list(self.project_pages(project_name, limit=limit)["urls"])

    def project_pages(self, project_name: str, *, limit: int = 500) -> dict:
        """Canonical page list: locked catalog first, otherwise history union."""
        name = (project_name or "").strip()
        if not name:
            return {"name": "", "urls": [], "count": 0, "locked": False, "source": "empty"}
        catalog = self._read_project_catalog()
        record = catalog.get(name) or {}
        if record.get("locked") and record.get("urls"):
            urls = [item for item in record["urls"] if item]
            payload = {
                "name": name,
                "urls": urls,
                "count": len(urls),
                "locked": True,
                "source": "catalog",
                "locked_at": record.get("locked_at"),
            }
        else:
            urls = self._history_urls_for_project(name, limit=limit)
            payload = {
                "name": name,
                "urls": urls,
                "count": len(urls),
                "locked": False,
                "source": "history",
                "locked_at": None,
            }
        return self._with_download_coverage(payload)

    def lock_project_pages(self, project_name: str, urls: list[str]) -> dict:
        name = (project_name or "").strip()
        if not name:
            raise ScraperError("Укажите название проекта, чтобы зафиксировать список страниц.")
        cleaned, duplicate_count = unique_http_urls(urls)
        if not cleaned:
            raise ScraperError("Чтобы зафиксировать состав проекта, нужен хотя бы один http(s) адрес.")
        catalog = self._read_project_catalog()
        catalog[name] = {
            "urls": cleaned,
            "locked": True,
            "locked_at": datetime.now(UTC).isoformat(),
            "count": len(cleaned),
        }
        self._write_project_catalog(catalog)
        result = self.project_pages(name)
        result["duplicates_dropped"] = duplicate_count
        result["added"] = 0
        self.open_project(name)
        return result

    def append_project_pages(self, project_name: str, urls: list[str]) -> dict:
        name = (project_name or "").strip()
        if not name:
            raise ScraperError("Укажите название проекта, чтобы дополнить список страниц.")
        incoming, duplicate_count = unique_http_urls(urls)
        if not incoming:
            raise ScraperError("Чтобы дополнить проект, нужна хотя бы одна новая http(s) ссылка.")
        catalog = self._read_project_catalog()
        record = catalog.get(name) or {}
        existing = [item for item in (record.get("urls") or []) if item]
        if not existing:
            existing = self._history_urls_for_project(name)
        existing_set = set(existing)
        added = [url for url in incoming if url not in existing_set]
        merged, _dropped = unique_http_urls([*existing, *incoming])
        catalog[name] = {
            "urls": merged,
            "locked": True,
            "locked_at": datetime.now(UTC).isoformat(),
            "count": len(merged),
        }
        self._write_project_catalog(catalog)
        result = self.project_pages(name)
        result["duplicates_dropped"] = duplicate_count
        result["added"] = len(added)
        self.open_project(name)
        return result

    def merge_locked_urls(self, project_name: str, urls: list[str]) -> list[str]:
        catalog = self._read_project_catalog()
        record = catalog.get(project_name) or {}
        existing = [item for item in (record.get("urls") or []) if item]
        if not record.get("locked") or not existing:
            return urls
        merged, _dropped = unique_http_urls([*existing, *urls])
        if merged != existing:
            catalog[project_name] = {
                **record,
                "urls": merged,
                "locked": True,
                "locked_at": datetime.now(UTC).isoformat(),
                "count": len(merged),
            }
            self._write_project_catalog(catalog)
        return merged

    def _latest_job_for_project(self, name: str) -> Job | None:
        for job in self.store.recent(limit=100):
            if (job.options.project_name or "").strip() == name:
                return job
        return None

    def _with_download_coverage(self, payload: dict) -> dict:
        urls = list(payload.get("urls") or [])
        payload["downloaded"] = []
        payload["missing"] = list(urls)
        payload["downloaded_count"] = 0
        payload["missing_count"] = len(urls)
        job = self._latest_job_for_project(payload.get("name") or "")
        if job is None or not urls:
            return payload
        found = completed_slugs_by_url(
            output_root(job),
            urls,
            require_markdown=job.options.save_markdown,
            require_pdf=job.options.save_pdf,
            require_json=job.options.save_json,
        )
        payload["downloaded"] = [url for url in urls if url in found]
        payload["missing"] = [url for url in urls if url not in found]
        payload["downloaded_count"] = len(payload["downloaded"])
        payload["missing_count"] = len(payload["missing"])
        return payload

    def _history_urls_for_project(self, name: str, *, limit: int = 500) -> list[str]:
        urls: list[str] = []
        for job in self.store.recent(limit):
            job_name = (job.options.project_name or "").strip()
            if job_name != name:
                continue
            for url in job.urls:
                if url and url not in urls:
                    urls.append(url)
            for page in job.pages:
                if page.url and page.url not in urls:
                    urls.append(page.url)
        return urls

    def _project_catalog_path(self) -> Path:
        return Path(self.config.cache.directory).expanduser() / "projects.json"

    def _open_projects_path(self) -> Path:
        return Path(self.config.cache.directory).expanduser() / "open_projects.json"

    def _read_open_projects(self) -> dict:
        path = self._open_projects_path()
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write_open_projects(self, records: dict) -> None:
        path = self._open_projects_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _read_project_catalog(self) -> dict:
        path = self._project_catalog_path()
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write_project_catalog(self, catalog: dict) -> None:
        path = self._project_catalog_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
