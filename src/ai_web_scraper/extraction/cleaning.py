from __future__ import annotations

from bs4 import Tag

PRESERVE_HINTS = (
    "callout",
    "note",
    "warning",
    "example",
    "exercise",
    "definition",
    "caption",
    "reference",
    "footnote",
    "admonition",
    "alert",
    "tip",
    "important",
    "f-text",
    "f-header",
    "lesson-title",
    "modal-block-content",
    "lt-block",
    "editable",
)

# LMS/account chrome. Matched against class + id. Prefer keeping educational blocks.
CHROME_HINTS = (
    "gc-account",
    "gc-page-nav",
    "gcaccountusermenu",
    "openinapp",
    "menu-item-icon",
    "notify-count",
    "standard-logo",
    "header-top",
    "search-wrapper",
    "searchblock",
    "btn_top",
    "header_breadcrumbs",
    "lesson-navigation",
    "top-notification",
    "account-user-menu",
    "account-leftbar",
    "toggler-item",
    "logo-wrapper",
    "title-widget-badges",
    "header_block",
    "header_lesson",
    "header-view",
    "nav-duplicate",
    "nav-buttons",
    "nav-button",
    "lesson-feedback",
    "feedback-modal",
    "feedback-backdrop",
    "feedback-form",
    "feedback-close",
    "part-surveyfields",
    "surveyfields",
    "custom-form",
    "custom-field",
    "field-wrapper",
    "field-content",
    "lt-lesson-mission-block",
    "lt-lesson-comment-block",
    "lesson-send-answer-block",
    "lesson-answers-title",
    "answers-list",
)

NOISE_HINTS = (
    "cookie",
    "consent",
    "sidebar",
    "advert",
    "adsense",
    "sponsor",
    "social-share",
    "share-buttons",
    "related-posts",
    "newsletter",
    "popup",
    "nav-menu",
    "breadcrumb",
    "comments",
    "flockapi",
    "flocktory",
)

NOISE_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search"}

CHROME_PHRASES = {
    "открыть в приложении",
    "открыть в приложении действия",
    "написать в тех. поддержку",
    "написать в тех поддержку",
    "предыдущий урок",
    "следующий урок",
    "предыдущий урок следующий урок",
    "предыдущий урок следующий урок ‹ ›",
    "список тренингов",
    "отзыв принят, спасибо!",
    "в дополнение к отзыву вы можете оставить комментарий.",
    "благодарим вас за помощь в развитии платформы.",
    "закрыть ‹ › 0",
    "‹ › 0",
    "анкета обратной связи по уроку",
    "понравился ли урок?",
    "эл. адрес",
    "отправить",
    "ссылка на это место страницы",
    "#dz",
    "задание принято",
    "задание выполнено",
    "этот ответ не виден другим ученикам",
    "задание принято этот ответ не виден другим ученикам",
    "ваш ответ принят, дополнительные вопросы вы можете задать в чате поддержки вашему куратору",
}

# Lesson-page LMS sections: drop heading and following body. Keep "Домашнее задание".
DROP_SECTION_HEADINGS = frozenset(
    {
        "что мы умеем",
        "на следующем занятии",
        "задание",
        "ответы и комментарии",
        "эксперт модуля",
    }
)

STUDENT_ADDRESS_PREFIXES = (
    "дорогой студент",
    "дорогая студентка",
    "уважаемый студент",
    "уважаемые студенты",
)

CHROME_IMAGE_PATHS = (
    "/public/img/bars",
    "/public/img/service/",
    "top-1-icon",
    "menu-item-icon",
)


def class_list(tag: Tag) -> list[str]:
    if tag.attrs is None:
        return []
    raw = tag.get("class")
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(item) for item in raw if item]
    return str(raw).split()


def attr_text(tag: Tag, name: str) -> str:
    if tag.attrs is None:
        return ""
    value = tag.get(name)
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(str(item) for item in value if item is not None)
    return str(value)


def haystack(tag: Tag) -> str:
    return " ".join(
        filter(
            None,
            [" ".join(class_list(tag)), attr_text(tag, "id"), attr_text(tag, "aria-label")],
        )
    ).lower()


def looks_like_content(tag: Tag) -> bool:
    text = tag.get_text(" ", strip=True)
    return len(text) > 400 or tag.find(["p", "h1", "h2", "h3", "pre", "table", "details"]) is not None


def has_preserve_hint(tag: Tag) -> bool:
    blob = haystack(tag)
    return any(hint in blob for hint in PRESERVE_HINTS)


def is_chrome_container(tag: Tag) -> bool:
    blob = haystack(tag)
    return any(hint in blob for hint in CHROME_HINTS)


def is_chrome_image(tag: Tag, src: str | None, alt: str | None, width: int | None, height: int | None) -> bool:
    classes = " ".join(class_list(tag)).lower()
    if "menu-item-icon" in classes:
        return True
    if (alt or "").strip().lower() in {"logo", "icon"}:
        return True
    src_l = (src or "").lower()
    if any(part in src_l for part in CHROME_IMAGE_PATHS):
        return True
    parent = tag.parent
    hops = 0
    while isinstance(parent, Tag) and hops < 4:
        parent_blob = haystack(parent)
        if any(hint in parent_blob for hint in CHROME_HINTS):
            return True
        if has_preserve_hint(parent):
            return False
        parent = parent.parent
        hops += 1
    if width is not None and width <= 50 and height is not None and height <= 50:
        return True
    return False


def is_void_href(href: str | None) -> bool:
    if not href:
        return False
    lowered = href.strip().lower()
    return lowered.startswith("javascript:") or lowered in {"#", "#dz"}


AV_EXTENSIONS = (
    ".mp4",
    ".webm",
    ".mkv",
    ".mov",
    ".avi",
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
    ".aac",
    ".flac",
)

AV_HREF_MARKERS = (
    "youtube.com/embed",
    "youtube.com/watch",
    "youtube.com/shorts",
    "youtu.be/",
    "player.vimeo.com",
    "/sign-player/",
    "gceuproxy.com",
    "kinescope.io",
    "wistia.net",
    "wistia.com/embed",
)


def is_av_href(href: str | None) -> bool:
    """True for video/audio files and HTML players. These stay out of Markdown/PDF."""
    if not href:
        return False
    lowered = href.strip().lower()
    path = lowered.split("?", 1)[0].split("#", 1)[0]
    if any(path.endswith(ext) for ext in AV_EXTENSIONS):
        return True
    return any(marker in lowered for marker in AV_HREF_MARKERS)


def normalize_heading(text: str) -> str:
    return " ".join(text.lower().replace("ё", "е").split()).strip(".:;—-–")


def is_student_address(text: str) -> bool:
    key = normalize_heading(text)
    return any(key.startswith(prefix) for prefix in STUDENT_ADDRESS_PREFIXES)


def is_widget_json(text: str) -> bool:
    stripped = text.strip()
    return stripped.startswith("{") and '"signature"' in stripped


CHROME_PHRASES = {normalize_heading(item) for item in CHROME_PHRASES}


def squash_whitespace(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()
