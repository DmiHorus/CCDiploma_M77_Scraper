from __future__ import annotations

from bs4 import NavigableString, Tag

from ai_web_scraper.extraction.cleaning import attr_text, class_list


def latex_from_node(node: Tag) -> tuple[str, bool] | None:
    """Return (latex, display) if a math node contains a LaTeX source."""
    display = _is_display(node)

    script_type = attr_text(node, "type").lower()
    if node.name == "script" and "math" in script_type:
        text = node.string or node.get_text() or ""
        text = text.strip()
        if text:
            return text, "display" in script_type or display

    for attr in ("data-latex", "data-original", "data-tex", "aria-label"):
        value = attr_text(node, attr)
        if value and _looks_like_latex(value):
            return value.strip(), display

    annotation = node.find("annotation", attrs={"encoding": lambda v: v and "tex" in v.lower()})
    if annotation:
        text = annotation.get_text().strip()
        if text:
            return text, display

    if node.name == "math" or node.find("math"):
        mathml = node.find("math") or node
        annotation = mathml.find("annotation")
        if annotation and annotation.get_text().strip():
            return annotation.get_text().strip(), display
        text = _mathml_to_text(mathml)
        if text:
            return text, display

    classes = " ".join(class_list(node)).lower()
    if "katex" in classes or "mathjax" in classes or "mjx-" in classes:
        text = node.get_text(" ", strip=True)
        if text:
            return text, display

    return None


def _is_display(node: Tag) -> bool:
    display = attr_text(node, "display").lower()
    if display == "block":
        return True
    classes = " ".join(class_list(node)).lower()
    if "display" in classes or "katex-display" in classes:
        return True
    script_type = attr_text(node, "type").lower()
    return "display" in script_type


def _looks_like_latex(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return False
    markers = ("\\", "^", "_", "{", "}", "=")
    return any(marker in stripped for marker in markers)


def _mathml_to_text(node: Tag) -> str:
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, NavigableString):
            text = str(child).strip()
            if text:
                parts.append(text)
        elif isinstance(child, Tag):
            if child.name == "annotation":
                continue
            parts.append(_mathml_to_text(child))
    return " ".join(p for p in parts if p).strip()
