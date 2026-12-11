from __future__ import annotations

import logging
from collections.abc import Callable
from contextvars import ContextVar

logger = logging.getLogger("ai_web_scraper")

ProgressHook = Callable[[str, str, str], None]
progress_hook: ContextVar[ProgressHook | None] = ContextVar("progress_hook", default=None)


def stage(name: str, message: str) -> None:
    logger.info("[%s] %s", name, message)
    _notify(name, "info", message)


def stage_warning(name: str, message: str) -> None:
    logger.warning("[%s] %s", name, message)
    _notify(name, "warning", message)


def stage_error(name: str, message: str) -> None:
    logger.error("[%s] %s", name, message)
    _notify(name, "error", message)


def _notify(stage_name: str, level: str, message: str) -> None:
    hook = progress_hook.get()
    if hook is not None:
        hook(stage_name, level, message)
