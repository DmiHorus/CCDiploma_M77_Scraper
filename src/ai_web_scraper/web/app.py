from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from ai_web_scraper.api.router import router as api_router
from ai_web_scraper.application.service import ApplicationService
from ai_web_scraper.config import AppConfig
from ai_web_scraper.web.routes.pages import router as pages_router

PACKAGE_DIR = Path(__file__).resolve().parent

_JSON_ESCAPES = {ord("<"): "\\u003c", ord(">"): "\\u003e", ord("&"): "\\u0026"}


class _RevalidatedStaticFiles(StaticFiles):
    """Makes the browser check for a newer script or style before using its copy."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _tojson_filter(value: object) -> Markup:
    return Markup(json.dumps(value).translate(_JSON_ESCAPES))


_STATUS_LABELS_RU = {
    "PENDING": "В очереди",
    "RUNNING": "Выполняется",
    "AWAITING_CREDENTIALS": "Ожидает вход",
    "COMPLETED": "Завершено",
    "COMPLETED_WITH_WARNINGS": "Завершено с предупреждениями",
    "FAILED": "Ошибка",
    "CANCELLED": "Отменено",
    "INTERRUPTED": "Прервано",
}

_STAGE_LABELS_RU = {
    "FETCH": "Загрузка",
    "EXTRACT": "Разбор",
    "MEDIA": "Медиа",
    "OCR": "OCR",
    "VISION": "ИИ",
    "BUILD": "Сборка",
    "PDF": "PDF",
    "DONE": "Готово",
    "AUTH": "Вход",
}


def format_size(value: int | float) -> str:
    """Human-readable byte count for the UI (1.5 МБ)."""
    size = float(max(value or 0, 0))
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{int(size)} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} ГБ"


def _status_label(value: str) -> str:
    return _STATUS_LABELS_RU.get(value, value)


def _stage_label(value: str) -> str:
    return _STAGE_LABELS_RU.get(value, value)


def create_app(
    *,
    config: AppConfig | None = None,
    service: ApplicationService | None = None,
    config_path: Path | None = None,
) -> FastAPI:
    config = config or AppConfig.load(config_path)
    service = service or ApplicationService(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        import asyncio

        loop = asyncio.get_running_loop()
        service.events.loop = loop
        service._loop = loop
        service.recover_orphaned_jobs(auto_resume=True)
        yield
        service.shutdown()

    app = FastAPI(title="Learning Scraper", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.config = config
    app.state.service = service
    app.state.templates = Jinja2Templates(directory=str(PACKAGE_DIR / "templates"))
    app.state.templates.env.filters["tojson"] = _tojson_filter
    app.state.templates.env.filters["filesize"] = format_size
    app.state.templates.env.globals["status_label"] = _status_label
    app.state.templates.env.globals["stage_label"] = _stage_label
    app.include_router(api_router)
    app.include_router(pages_router)
    app.mount("/static", _RevalidatedStaticFiles(directory=str(PACKAGE_DIR / "static")), name="static")

    @app.middleware("http")
    async def capture_http_errors(request, call_next):
        try:
            response = await call_next(request)
        except Exception as exc:
            service.record_error(str(exc), source="server", path=request.url.path)
            raise
        if response.status_code >= 400 and response.status_code != 404:
            service.record_error(
                f"HTTP {response.status_code} {request.method} {request.url.path}",
                source="http",
                path=request.url.path,
            )
        return response

    return app


def serve(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    config_path: Path | None = None,
    open_browser: bool = True,
) -> None:
    import socket
    import webbrowser

    import uvicorn

    bound = port
    with socket.socket() as sock:
        if sock.connect_ex((host, port)) == 0:
            sock.close()
            with socket.socket() as probe:
                probe.bind((host, 0))
                bound = probe.getsockname()[1]
        else:
            sock.close()

    from ai_web_scraper.acquisition.playwright_runtime import configure_playwright_browsers_path

    configure_playwright_browsers_path()
    app = create_app(config_path=config_path)
    url = f"http://{host}:{bound}"
    print("AI Learning Scraper\n")
    print(f"Local UI:\n{url}\n")
    print("Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=host, port=bound, log_level="warning")
