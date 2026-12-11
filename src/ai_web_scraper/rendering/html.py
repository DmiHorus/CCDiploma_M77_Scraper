from __future__ import annotations

from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin


def markdown_to_html(markdown: str) -> str:
    parser = MarkdownIt("gfm-like", {"html": True, "linkify": False})
    parser.use(dollarmath_plugin, allow_labels=False, allow_space=True, double_inline=True)
    return parser.render(markdown)
