from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated, Optional

import typer

from ai_web_scraper.acquisition.auth import CliCredentialProvider
from ai_web_scraper.application.service import ApplicationService
from ai_web_scraper.config import AppConfig
from ai_web_scraper.exceptions import ScraperError

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Local educational web scraper. Produces Markdown + PDF without rewriting source text.",
)


@app.callback()
def main() -> None:
    """Local educational web scraper."""


@app.command("scrape")
def scrape(
    urls: Annotated[Optional[list[str]], typer.Argument(help="One or more page URLs")] = None,
    file: Annotated[
        Optional[Path],
        typer.Option("--file", help="Text file with one URL per line"),
    ] = None,
    output: Annotated[
        Path,
        typer.Option("--output", help="Output directory"),
    ] = Path("./output"),
    browser: Annotated[
        str,
        typer.Option("--browser", help="auto | always | never"),
    ] = "auto",
    ocr: Annotated[str, typer.Option("--ocr", help="auto | on | off")] = "auto",
    vision: Annotated[str, typer.Option("--vision", help="auto | on | off")] = "auto",
    language: Annotated[str, typer.Option("--language", help="auto or language code")] = "auto",
    config_path: Annotated[
        Optional[Path],
        typer.Option("--config", help="YAML config file"),
    ] = None,
) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("weasyprint").setLevel(logging.ERROR)
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    collected = list(urls or [])
    if file:
        collected.extend(_read_url_file(file))
    collected = [item.strip() for item in collected if item and item.strip() and not item.strip().startswith("#")]
    if not collected:
        raise typer.BadParameter("Provide at least one URL or --file")

    if browser not in {"auto", "always", "never"}:
        raise typer.BadParameter("--browser must be auto, always, or never")
    if ocr not in {"auto", "on", "off"}:
        raise typer.BadParameter("--ocr must be auto, on, or off")
    if vision not in {"auto", "on", "off"}:
        raise typer.BadParameter("--vision must be auto, on, or off")

    config = AppConfig.load(config_path)
    config.fetch.browser = browser  # type: ignore[assignment]
    config.ocr.enabled = ocr  # type: ignore[assignment]
    config.vision.enabled = vision  # type: ignore[assignment]
    config.ocr.language = language
    config.output.directory = str(output)

    service = ApplicationService(config)
    try:
        service.scrape_cli(collected, output, language=language, credential_provider=CliCredentialProvider())
    except ScraperError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    finally:
        service.shutdown()


@app.command("ui")
def ui(
    port: Annotated[int, typer.Option("--port", help="Localhost port")] = 8765,
    host: Annotated[
        str,
        typer.Option("--host", help="Bind address; default localhost only"),
    ] = "127.0.0.1",
    config_path: Annotated[
        Optional[Path],
        typer.Option("--config", help="YAML config file"),
    ] = None,
    open_browser: Annotated[bool, typer.Option("--open/--no-open")] = True,
) -> None:
    from ai_web_scraper.web.app import serve

    serve(host=host, port=port, config_path=config_path, open_browser=open_browser)


def _read_url_file(path: Path) -> list[str]:
    if not path.is_file():
        raise typer.BadParameter(f"URL file not found: {path}")
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]


if __name__ == "__main__":
    app()
