from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from ai_web_scraper.application.dto import Job


class JobStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    title TEXT,
                    warnings_count INTEGER DEFAULT 0,
                    payload TEXT NOT NULL
                )
                """
            )

    def save(self, job: Job) -> None:
        payload = job.model_dump_json()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO jobs (id, status, created_at, title, warnings_count, payload)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    title=excluded.title,
                    warnings_count=excluded.warnings_count,
                    payload=excluded.payload
                """,
                (
                    job.id,
                    job.status.value,
                    job.created_at.isoformat(),
                    job.title,
                    len(job.warnings),
                    payload,
                ),
            )

    def get(self, job_id: str) -> Job | None:
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return Job.model_validate_json(row["payload"])

    def recent(self, limit: int = 20) -> list[Job]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [Job.model_validate_json(row["payload"]) for row in rows]

    def list_by_status(self, statuses: set[str]) -> list[Job]:
        if not statuses:
            return []
        placeholders = ",".join("?" * len(statuses))
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT payload FROM jobs WHERE status IN ({placeholders}) ORDER BY created_at DESC",
                tuple(statuses),
            ).fetchall()
        return [Job.model_validate_json(row["payload"]) for row in rows]

    def close(self) -> None:
        return None
