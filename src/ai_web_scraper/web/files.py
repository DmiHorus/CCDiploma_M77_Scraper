from __future__ import annotations

from pathlib import Path


def safe_under(root: Path, relative: str) -> Path:
    if not relative or relative.startswith(("/", "\\")):
        raise ValueError("Path must be relative")
    base = root.expanduser().resolve()
    target = (base / relative).resolve()
    if not target.is_relative_to(base):
        raise ValueError("Path traversal is not allowed")
    return target
