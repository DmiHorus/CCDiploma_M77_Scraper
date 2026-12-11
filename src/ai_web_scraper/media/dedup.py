from __future__ import annotations

import hashlib


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ContentDeduper:
    def __init__(self) -> None:
        self._seen: dict[str, str] = {}

    def seen(self, digest: str) -> str | None:
        return self._seen.get(digest)

    def remember(self, digest: str, local_filename: str) -> None:
        self._seen[digest] = local_filename
