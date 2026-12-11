from __future__ import annotations

from lxml import etree


def extract_svg_text(data: bytes) -> str | None:
    """Pull visible <text> nodes from an SVG. Deterministic; not OCR."""
    if not data:
        return None
    try:
        root = etree.fromstring(data)
    except etree.XMLSyntaxError:
        try:
            parser = etree.HTMLParser()
            root = etree.fromstring(data, parser=parser)
        except Exception:
            return None
    except Exception:
        return None

    parts: list[str] = []
    for node in root.iter():
        tag = _local_name(node.tag)
        if tag != "text" and tag != "tspan" and tag != "title":
            continue
        text = "".join(node.itertext()).strip()
        if text and text not in parts:
            parts.append(text)
    joined = "\n".join(parts).strip()
    return joined or None


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1].lower()
    return tag.lower()
