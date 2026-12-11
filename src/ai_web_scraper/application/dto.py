from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class JobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    AWAITING_CREDENTIALS = "AWAITING_CREDENTIALS"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    INTERRUPTED = "INTERRUPTED"


ACTIVE_STATUSES = {JobStatus.PENDING, JobStatus.RUNNING, JobStatus.AWAITING_CREDENTIALS}


class JobOptions(BaseModel):
    browser: Literal["auto", "always", "never"] = "auto"
    ocr: Literal["auto", "on", "off"] = "auto"
    vision: Literal["auto", "on", "off"] = "auto"
    language: str = "auto"
    storage_state: str | None = None
    project_name: str | None = None
    save_html: bool = True
    save_json: bool = True
    save_markdown: bool = True
    save_pdf: bool = True


class ProgressEvent(BaseModel):
    type: str
    job_id: str
    stage: str | None = None
    current: int | None = None
    total: int | None = None
    progress: float = 0
    message: str = ""
    url: str | None = None
    level: str = "info"


class PageResult(BaseModel):
    id: str
    title: str
    url: str | None = None
    directory: str
    warnings: list[str] = Field(default_factory=list)
    has_markdown: bool = False
    has_pdf: bool = False
    has_source: bool = False
    image_count: int = 0


class Job(BaseModel):
    id: str
    status: JobStatus = JobStatus.PENDING
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    urls: list[str]
    output_path: str
    options: JobOptions = Field(default_factory=JobOptions)
    current_url: str | None = None
    current_stage: str | None = None
    progress: float = 0
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    log: list[str] = Field(default_factory=list)
    title: str | None = None
    pages: list[PageResult] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
            "title": self.title,
            "urls": self.urls,
            "output_path": self.output_path,
            "warnings_count": len(self.warnings),
        }


def output_root(job: Job) -> Path:
    return Path(job.output_path).expanduser().resolve()
