from __future__ import annotations

from pydantic import BaseModel, Field


class JobOptionsIn(BaseModel):
    browser: str = "auto"
    ocr: str = "auto"
    vision: str = "auto"
    language: str = "auto"
    storage_state: str | None = None
    project_name: str | None = None
    save_html: bool = True
    save_json: bool = True
    save_markdown: bool = True
    save_pdf: bool = True


class CreateJobRequest(BaseModel):
    urls: list[str] = Field(default_factory=list)
    output_path: str = "./output"
    options: JobOptionsIn = Field(default_factory=JobOptionsIn)
    username: str | None = None
    password: str | None = None


class CredentialsIn(BaseModel):
    username: str
    password: str


class PickFolderRequest(BaseModel):
    initial_dir: str | None = None


class LockProjectPagesRequest(BaseModel):
    name: str
    urls: list[str] = Field(default_factory=list)


class CloseProjectRequest(BaseModel):
    name: str


class JournalIn(BaseModel):
    message: str
    source: str = "ui"
    detail: str | None = None
    path: str | None = None
    job_id: str | None = None


class JobSummary(BaseModel):
    job_id: str
    status: str
    title: str | None = None
    progress: float = 0
    warnings_count: int = 0
    output_path: str | None = None
