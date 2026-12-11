from __future__ import annotations

import re

_CYRILLIC = re.compile(r"[\u0400-\u04FF]")
_LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")
_CJK = re.compile(r"[\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]")

_STOPWORDS = {
    "en": {"the", "and", "of", "to", "in", "is", "for", "that", "with", "this"},
    "de": {"der", "die", "das", "und", "ist", "von", "den", "nicht", "ein", "eine"},
    "ru": {"и", "в", "не", "на", "что", "с", "как", "по", "это", "для"},
    "fr": {"le", "la", "les", "et", "des", "une", "est", "dans", "que", "pour"},
    "es": {"el", "la", "de", "que", "y", "en", "los", "las", "un", "una"},
}


def detect_language(text: str) -> str | None:
    sample = text[:8000]
    if not sample.strip():
        return None

    cyr = len(_CYRILLIC.findall(sample))
    latin = len(_LATIN.findall(sample))
    cjk = len(_CJK.findall(sample))
    total = cyr + latin + cjk
    if total == 0:
        return None

    if cjk > latin and cjk > cyr:
        return "zh"
    if cyr > latin * 0.4:
        return "ru"

    tokens = re.findall(r"[A-Za-zÀ-ÿА-яЁё]+", sample.lower())
    scores: dict[str, int] = {code: 0 for code in _STOPWORDS}
    for token in tokens:
        for code, words in _STOPWORDS.items():
            if token in words:
                scores[code] += 1
    best = max(scores, key=scores.get)
    if scores[best] >= 3:
        return best
    return "en" if latin else None
