from __future__ import annotations

import logging
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum

logger = logging.getLogger("ai_web_scraper")


class Stage(StrEnum):
    """Pipeline stages reported to progress listeners (values are the wire names)."""

    AUTH = "AUTH"
    FETCH = "FETCH"
    EXTRACT = "EXTRACT"
    MEDIA = "MEDIA"
    OCR = "OCR"
    VISION = "VISION"
    BUILD = "BUILD"
    PDF = "PDF"
    DONE = "DONE"


class EventKind(StrEnum):
    """What a progress event means, so listeners never have to parse the text."""

    PAGE_DONE = "page_done"  # one page finished (saved, skipped as already saved, or failed)
    MEDIA_COUNT = "media_count"  # done/total images processed
    VISION_SKIPPED = "vision_skipped"  # nothing for the VLM to do
    VISION_DOWNLOAD = "vision_download"  # model weights; done/total are bytes when known
    VISION_ON_DISK = "vision_on_disk"  # weights already local
    VISION_ANALYZE = "vision_analyze"  # done/total diagrams analysed


@dataclass(frozen=True, slots=True)
class StageInfo:
    """Machine-readable part of a progress event; the message stays for humans."""

    kind: EventKind | None = None
    done: int | None = None
    total: int | None = None
    url: str | None = None


NO_INFO = StageInfo()

ProgressHook = Callable[[str, str, str, StageInfo], None]
progress_hook: ContextVar[ProgressHook | None] = ContextVar("progress_hook", default=None)


def stage(
    name: Stage | str,
    message: str,
    *,
    kind: EventKind | None = None,
    done: int | None = None,
    total: int | None = None,
    url: str | None = None,
) -> None:
    logger.info("[%s] %s", name, message)
    _notify(name, "info", message, StageInfo(kind, done, total, url))


def stage_warning(name: Stage | str, message: str, *, url: str | None = None) -> None:
    logger.warning("[%s] %s", name, message)
    _notify(name, "warning", message, StageInfo(url=url))


def stage_error(
    name: Stage | str,
    message: str,
    *,
    kind: EventKind | None = None,
) -> None:
    logger.error("[%s] %s", name, message)
    _notify(name, "error", message, StageInfo(kind=kind))


def _notify(stage_name: Stage | str, level: str, message: str, info: StageInfo) -> None:
    hook = progress_hook.get()
    if hook is not None:
        hook(stage_name, level, message, info)
