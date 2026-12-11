from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from ai_web_scraper.web.app import create_app
from tests.web.helpers import fake_scrape, make_service

JS_DIR = Path(__file__).resolve().parents[2] / "src" / "ai_web_scraper" / "web" / "static" / "js"
IMPORT = re.compile(r'import\s*\{([^}]*)\}\s*from\s*"\./([\w-]+\.js)"')
EXPORT = re.compile(r"export\s+(?:async\s+)?(?:function|const|let)\s+([\w$]+)")


def test_js_modules_import_only_what_exists() -> None:
    exports = {path.name: set(EXPORT.findall(path.read_text())) for path in JS_DIR.glob("*.js")}
    assert "main.js" in exports
    for path in JS_DIR.glob("*.js"):
        for names, target in IMPORT.findall(path.read_text()):
            assert target in exports, f"{path.name} imports missing module {target}"
            for name in (item.strip() for item in names.split(",") if item.strip()):
                assert name in exports[target], f"{path.name}: {target} does not export {name}"


def test_entry_module_is_served_as_javascript(tmp_path: Path) -> None:
    service = make_service(tmp_path, fake_scrape)
    app = create_app(config=service.config, service=service)
    try:
        with TestClient(app) as client:
            page = client.get("/")
            assert '<script type="module" src="/static/js/main.js' in page.text
            for name in ("main.js", "util.js", "setup.js", "sidebar.js"):
                response = client.get(f"/static/js/{name}")
                assert response.status_code == 200
                assert "javascript" in response.headers["content-type"]
    finally:
        service.shutdown()
