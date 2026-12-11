from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


class FileCache:
    def __init__(self, root: Path, enabled: bool = True) -> None:
        self.root = root
        self.enabled = enabled
        self.pages_dir = root / "pages"
        self.images_dir = root / "images"
        self.ocr_dir = root / "ocr"
        self.vision_dir = root / "vision"
        if enabled:
            for directory in (
                self.pages_dir,
                self.images_dir,
                self.ocr_dir,
                self.vision_dir,
            ):
                directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(*parts: str) -> str:
        digest = hashlib.sha256()
        for part in parts:
            digest.update(part.encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()

    def get_page(self, url: str, extra: str = "") -> dict[str, Any] | None:
        if not self.enabled:
            return None
        path = self.pages_dir / f"{self.key(url, extra)}.json"
        html_path = self.pages_dir / f"{self.key(url, extra)}.html"
        if not path.is_file() or not html_path.is_file():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["html"] = html_path.read_text(encoding="utf-8")
        return payload

    def put_page(
        self,
        url: str,
        html: str,
        meta: dict[str, Any],
        extra: str = "",
    ) -> None:
        if not self.enabled:
            return
        digest = self.key(url, extra)
        (self.pages_dir / f"{digest}.html").write_text(html, encoding="utf-8")
        (self.pages_dir / f"{digest}.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_image_by_url(self, url: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        meta_path = self.images_dir / f"url-{self.key(url)}.json"
        if not meta_path.is_file():
            return None
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        data_path = self.images_dir / payload["data_file"]
        if not data_path.is_file():
            return None
        payload["data"] = data_path.read_bytes()
        return payload

    def get_image_by_hash(self, sha256: str) -> bytes | None:
        if not self.enabled:
            return None
        path = self.images_dir / f"{sha256}.bin"
        if not path.is_file():
            return None
        return path.read_bytes()

    def put_image(
        self,
        url: str | None,
        sha256: str,
        data: bytes,
        meta: dict[str, Any],
    ) -> None:
        if not self.enabled:
            return
        data_file = f"{sha256}.bin"
        (self.images_dir / data_file).write_bytes(data)
        record = {**meta, "sha256": sha256, "data_file": data_file}
        (self.images_dir / f"{sha256}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if url:
            (self.images_dir / f"url-{self.key(url)}.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    def get_ocr(self, sha256: str, language: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        path = self.ocr_dir / f"{sha256}-{language}.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put_ocr(self, sha256: str, language: str, payload: dict[str, Any]) -> None:
        if not self.enabled:
            return
        path = self.ocr_dir / f"{sha256}-{language}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def get_vision(self, sha256: str, model: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        path = self.vision_dir / f"{sha256}-{self.key(model)}.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put_vision(self, sha256: str, model: str, payload: dict[str, Any]) -> None:
        if not self.enabled:
            return
        path = self.vision_dir / f"{sha256}-{self.key(model)}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
