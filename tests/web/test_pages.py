from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from ai_web_scraper.application.dto import JobOptions, JobStatus
from ai_web_scraper.cli import app as cli_app
from ai_web_scraper.web.app import create_app
from tests.web.helpers import fake_scrape, make_service, wait_job


def test_main_page_renders(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            response = client.get("/")
            assert response.status_code == 200
            assert "Название проекта — Learning Scraper" in response.text
            assert "Новый ресурс" not in response.text
            assert "Начать" in response.text
            assert "Куда сохранить" not in response.text
            assert "Настройки проекта" in response.text
            assert 'id="project-name-input"' in response.text
            assert 'id="edit-project-name"' not in response.text  # name is always editable now
            assert "readonly" not in response.text.split('id="project-name-input"')[1].split(">")[0]
            assert 'id="existing-project-picker"' in response.text
            assert "Форматы вывода" in response.text
            assert 'id="fmt-html"' in response.text
            assert 'id="fmt-json"' in response.text
            assert 'id="fmt-md"' in response.text
            assert 'id="fmt-pdf"' in response.text
            assert response.text.count('name="project_name"') == 1
            # Order: links first, then project settings, then the collapsed login/recognition block.
            assert response.text.index("Ссылки на страницы") < response.text.index("Настройки проекта")
            assert response.text.index("Настройки проекта") < response.text.index("Папка вывода")
            assert response.text.index("Папка вывода") < response.text.index("Логин / email")
            assert 'id="advanced-settings"' in response.text
            assert 'id="site-username"' in response.text
            assert 'id="site-password"' in response.text
            assert "Обзор…" in response.text
            assert "Зафиксировать ссылку" not in response.text  # saved automatically
            assert 'id="lock-project-pages"' not in response.text
            assert 'id="pages-save-status"' in response.text
            assert "data-start-summary" in response.text
            assert "data-url-status" in response.text
            assert "process-crumbs" in response.text
            assert ">Состав<" in response.text
            assert ">Обработка<" in response.text
            assert ">Результат<" in response.text
            assert "Дополнить состав" not in response.text
            assert "Добавить ссылку" in response.text
            assert "Уже скачанные страницы повторно не качаются" in response.text
            assert "Эта ссылка уже есть в списке проекта" in response.text
            assert "data-dup-hint" in response.text
            assert response.text.index('id="browse-output-path"') < response.text.index('id="output-path-input"')
            assert "Очистить форму" in response.text
            assert "Пока нет проектов" in response.text
            assert "Пока нет запусков" not in response.text
            settings = client.get("/settings")
            assert settings.status_code == 200
            assert "Зависимости" in settings.text
            assert "Playwright" in settings.text
            assert "Назад" in settings.text
            assert "browse-settings-output" in settings.text
            assert settings.text.index('id="browse-settings-output"') < settings.text.index('id="settings-output-path"')
            assert "Журнал" in response.text
    finally:
        service.shutdown()


def test_job_and_workspace_pages(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/jobs",
                json={
                    "urls": ["https://example.com/lesson-1"],
                    "output_path": str(tmp_path / "out"),
                    "options": {"project_name": "Test Project"},
                },
            )
            job_id = created.json()["job_id"]
            # ?progress=1 pins the processing page even if the job already finished.
            progress = client.get(f"/jobs/{job_id}", params={"progress": "1"})
            assert progress.status_code == 200
            assert "Назад" in progress.text
            assert "data-job-progress" in progress.text
            assert "Выполняется" in progress.text or "Ожидание" in progress.text or "%" in progress.text
            wait_job(service, job_id)
            workspace = client.get(f"/jobs/{job_id}")
            assert workspace.status_code == 200
            assert "Обработка завершена" in workspace.text
            assert "Дополнить проект" in workspace.text
            assert "Назад" in workspace.text
            assert "process-crumbs" in workspace.text
            replay = client.get(f"/jobs/{job_id}", params={"progress": "1"})
            assert replay.status_code == 200
            assert "Обработка" in replay.text
            assert "data-job-page" in replay.text
            assert "Обработка завершена" in replay.text or "data-live-activity" in replay.text
            body = client.get(f"/jobs/{job_id}/partials/workspace")
            assert body.status_code == 200
            assert "HTTP caching" in body.text
            assert "Introduction" in body.text
            markdown = client.get(f"/jobs/{job_id}/partials/workspace", params={"tab": "markdown"})
            assert "# Introduction" in markdown.text
            source = client.get(f"/jobs/{job_id}/partials/workspace", params={"tab": "source"})
            assert "source" in source.text
            inspector = client.get(
                f"/jobs/{job_id}/partials/workspace",
                params={"tab": "preview", "asset": "img-1"},
            )
            assert "PaddleOCR" in inspector.text
            assert "qwen2.5-vl-7b" in inspector.text
            assert "API Gateway routes requests" in inspector.text
            assert "Label near Service B" in inspector.text
            assert "Описание от ИИ" in inspector.text
    finally:
        service.shutdown()


def test_cli_exposes_ui_and_scrape() -> None:
    result = CliRunner().invoke(cli_app, ["--help"])
    assert result.exit_code == 0
    assert "scrape" in result.stdout
    assert "ui" in result.stdout


def test_progress_card_hides_duplicate_image_count_and_uses_fixed_layout(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        job = service.create_job(
            ["https://example.com/lesson-1"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="Layout"),
        )
        job.status = JobStatus.RUNNING
        job.current_url = "https://university.example.com/pl/teach/control/lesson/view?id=347353305&editMode=0"
        job.extra["media_progress"] = "9/9"
        job.extra["activity"] = "9/9 images"
        service.store.save(job)
        with TestClient(app) as client:
            html = client.get(f"/jobs/{job.id}/partials/progress").text
            assert ">Изображения 9/9<" in html
            assert 'class="hidden" data-job-activity' in html
            assert "job-ellipsis" in html
            assert "job-progress-stages" in html
            assert "grid-cols-8" not in html
            assert "job-progress-meta" in html
            assert "Процесс ещё выполняется" not in html
            assert "data-live-activity" in html
            job.current_stage = "MEDIA"
            job.started_at = datetime.now(UTC) - timedelta(seconds=90)
            service.store.save(job)
            timed = client.get(f"/jobs/{job.id}/partials/progress").text
            assert "Скачивание изображений" in timed
            assert "изображения 9/9" in timed
            assert "1 минута" in timed
            assert "секунд" in timed
    finally:
        service.shutdown()


def test_sidebar_lists_each_project_once(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        for url in ("https://example.com/a", "https://example.com/b", "https://example.com/c"):
            service.create_job([url], str(tmp_path / "out"), options=JobOptions(project_name="PE_F2"))
        service.create_job(
            ["https://example.com/one"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="CC1"),
        )
        with TestClient(app) as client:
            html = client.get("/").text
            assert html.count('data-sidebar-project="PE_F2"') == 1
            assert html.count('data-sidebar-project="CC1"') == 1
            assert 'data-sidebar-project="PE_F2"' in html
            names = service.sidebar_projects()
            assert [item["name"] for item in names] == ["CC1", "PE_F2"]
            service.projects._write_open_projects({})
            assert service.sidebar_projects() == []
            empty = client.get("/").text
            assert "Пока нет проектов" in empty
            assert 'data-sidebar-project="PE_F2"' not in empty
    finally:
        service.shutdown()


def test_home_fills_project_name_when_selected(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        service.create_job(
            ["https://example.com/one"],
            str(tmp_path / "out"),
            options=JobOptions(project_name="CC_Итог"),
        )
        with TestClient(app) as client:
            home = client.get("/").text
            assert 'id="project-name-input"' in home
            assert 'id="project-name-input"' in home and 'value="CC_Итог"' not in home.split('id="project-name-input"', 1)[1].split(">", 1)[0]
            chosen = client.get("/", params={"project": "CC_Итог"}).text
            name_attrs = chosen.split('id="project-name-input"', 1)[1].split(">", 1)[0]
            assert 'value="CC_Итог"' in name_attrs
            assert 'value="CC_Итог"' in chosen
            assert "selected" in chosen.split('id="existing-project-picker"', 1)[1].split("</select>", 1)[0]
            assert 'data-sidebar-project="CC_Итог"' in chosen
            assert "is-active" in chosen
            assert "/?project=" in chosen
    finally:
        service.shutdown()


def test_core_modules_do_not_import_fastapi() -> None:
    root = Path("src/ai_web_scraper")
    skipped = {"web", "api"}
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        if any(part in skipped for part in path.parts):
            continue
        text = path.read_text(encoding="utf-8")
        if "fastapi" in text or "uvicorn" in text:
            offenders.append(str(path))
    assert offenders == []


def test_static_files_are_revalidated_by_the_browser(tmp_path: Path) -> None:
    # Without this an updated script can stay stale in the browser cache.
    service = make_service(tmp_path, fake_scrape)
    client = TestClient(create_app(config=service.config, service=service))
    for path in ("/static/js/main.js", "/static/js/job.js", "/static/css/app.css"):
        assert client.get(path).headers["cache-control"] == "no-cache"
    service.shutdown()
