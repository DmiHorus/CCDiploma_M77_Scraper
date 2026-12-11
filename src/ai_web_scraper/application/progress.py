from __future__ import annotations

from ai_web_scraper.application.dto import Job, JobOptions
from ai_web_scraper.log import EventKind, Stage, StageInfo

STAGES = tuple(item for item in Stage if item is not Stage.AUTH)


def stages_for_options(options: JobOptions | None) -> tuple[str, ...]:
    """Pipeline stages that actually run for this job's settings."""
    options = options or JobOptions()
    stages = [Stage.FETCH, Stage.EXTRACT, Stage.MEDIA]
    if options.ocr != "off":
        stages.append(Stage.OCR)
    if options.vision != "off":
        stages.append(Stage.VISION)
    stages.append(Stage.BUILD)
    if options.save_pdf:
        stages.append(Stage.PDF)
    stages.append(Stage.DONE)
    return tuple(stages)


def _ratio(info: StageInfo) -> float | None:
    if info.done is None or not info.total or info.total <= 0:
        return None
    return info.done / info.total


def intra_stage_fraction(stage: str, info: StageInfo) -> float | None:
    """Progress inside the current stage (0..1), from the event's typed fields."""
    kind = info.kind
    if stage == Stage.MEDIA:
        if kind is not EventKind.MEDIA_COUNT:
            return None
        if not info.total or info.total <= 0:
            return 1.0
        return min(1.0, max(0.0, (info.done or 0) / info.total))
    if stage != Stage.VISION:
        return None
    if kind is EventKind.VISION_SKIPPED:
        return 1.0
    if kind is EventKind.VISION_DOWNLOAD:
        ratio = _ratio(info)
        return 0.08 if ratio is None else min(0.45, 0.05 + 0.40 * ratio)
    if kind is EventKind.VISION_ON_DISK:
        return 0.5
    if kind is EventKind.VISION_ANALYZE:
        ratio = _ratio(info)
        if ratio is not None:
            return min(1.0, 0.55 + 0.45 * ratio)
    return 0.2


def project_progress(job: Job, stage: str, info: StageInfo) -> float:
    """Percent of the whole job (all pages × enabled stages), never going backwards."""
    stages = stages_for_options(job.options)
    total_pages = max(len(job.urls), 1)
    completed = int(job.extra.get("pages_completed") or 0)
    if stage == Stage.DONE and info.kind is EventKind.PAGE_DONE:
        completed += 1
        job.extra["pages_completed"] = completed
        fraction = 1.0
    elif stage in stages:
        idx = stages.index(stage)
        fraction = (idx + 1) / len(stages)
        intra = intra_stage_fraction(stage, info)
        if intra is not None:
            fraction = (idx + intra) / len(stages)
    else:
        fraction = 0.0
    if stage == Stage.DONE:
        value = 100.0 * completed / total_pages
    else:
        value = 100.0 * (completed + fraction) / total_pages
    return min(99.0, max(job.progress, value))
