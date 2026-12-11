from __future__ import annotations

import os
import sys
from pathlib import Path

from ai_web_scraper.log import stage, stage_error
from ai_web_scraper.rendering.html import markdown_to_html


def _expose_homebrew_libs() -> None:
    # Standalone (uv-managed) Pythons on macOS don't search Homebrew's lib dir,
    # so WeasyPrint can't find pango/glib there; this must run before it imports.
    if sys.platform != "darwin":
        return
    brew_lib = "/opt/homebrew/lib"
    if not Path(brew_lib).is_dir():
        return
    current = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
    if brew_lib not in current.split(":"):
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = f"{current}:{brew_lib}" if current else brew_lib


_expose_homebrew_libs()

DEFAULT_CSS = """
@page {
    size: A4;
    margin: 20mm 18mm 22mm 18mm;
    @bottom-center {
        content: counter(page);
        font-size: 10pt;
        color: #444;
    }
}

html, body {
    font-family: "Noto Sans", "DejaVu Sans", "Helvetica Neue", "Arial Unicode MS", "Arial", sans-serif;
    font-size: 11pt;
    line-height: 1.45;
    color: #111;
}

h1, h2, h3, h4 {
    font-weight: 700;
    line-height: 1.25;
    page-break-after: avoid;
}

h1 { font-size: 20pt; margin: 0 0 0.8em; }
h2 { font-size: 15pt; margin: 1.4em 0 0.6em; }
h3 { font-size: 13pt; margin: 1.2em 0 0.5em; }
h4 { font-size: 11.5pt; margin: 1em 0 0.4em; }

p { margin: 0 0 0.7em; }

a { color: #0b57d0; text-decoration: none; }

code, pre {
    font-family: "Noto Sans Mono", "DejaVu Sans Mono", "Menlo", "Consolas", monospace;
    font-size: 0.92em;
}

pre {
    background: #f5f5f5;
    border: 1px solid #ddd;
    padding: 10px 12px;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}

blockquote {
    margin: 0.8em 0;
    padding: 0.2em 0 0.2em 1em;
    border-left: 3px solid #888;
    color: #333;
}

table {
    border-collapse: collapse;
    width: 100%;
    margin: 0.8em 0;
    font-size: 0.95em;
}

th, td {
    border: 1px solid #ccc;
    padding: 6px 8px;
    vertical-align: top;
}

th { background: #f0f0f0; }

img {
    max-width: 100%;
    height: auto;
}

figure, table, pre {
    break-inside: avoid;
}

.course-lesson {
    break-before: page;
    page-break-before: always;
}

.math-block {
    display: block;
    margin: 0.8em 0;
    text-align: center;
}
"""


def load_css(css_path: Path | None) -> str:
    candidates: list[Path] = []
    if css_path:
        candidates.append(css_path)
        if not css_path.is_absolute():
            candidates.append(Path.cwd() / css_path)
    packaged = Path(__file__).resolve().parent.parent / "templates" / "default.css"
    candidates.append(packaged)
    candidates.append(Path.cwd() / "templates" / "default.css")
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return DEFAULT_CSS


def directory_uri(path: Path) -> str:
    uri = path.resolve().as_uri()
    return uri if uri.endswith("/") else f"{uri}/"


def markdown_for_pdf(markdown: str) -> str:
    """Rewrite MD-folder-relative asset paths so WeasyPrint can resolve them
    from the output root (PDF lives in PDF/, Markdown in MD/).
    """
    return markdown.replace("](../assets/", "](assets/").replace("](../HTML/", "](HTML/")


def render_pdf(markdown: str, dest: Path, *, base_url: Path, css_path: Path | None) -> Path | None:
    try:
        from weasyprint import HTML
    except Exception as exc:
        stage_error("PDF", f"WeasyPrint is unavailable: {exc}")
        return None

    body = markdown_to_html(markdown_for_pdf(markdown))
    css = load_css(css_path)
    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<style>{css}</style></head><body>{body}</body></html>"
    )
    dest = dest.resolve()
    try:
        HTML(string=html, base_url=directory_uri(base_url)).write_pdf(dest)
    except Exception as exc:
        stage_error("PDF", f"PDF generation failed: {exc}")
        return None
    if not dest.is_file() or dest.stat().st_size == 0:
        stage_error("PDF", f"PDF file is empty: {dest}")
        return None
    stage("PDF", "PDF created")
    return dest
