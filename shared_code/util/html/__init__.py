"""HTML rendering helpers shared by widgets and filter definitions."""

import html
import re

from markdown2 import Markdown

_MARKDOWN = Markdown()
_TAG_PATTERN = re.compile(r"<[^>]+>")
_WHITESPACE_PATTERN = re.compile(r"\s+")


def convert_attrs[V](attrs: dict[str, V]) -> dict[str, V]:
    """Convert literal HTML attrs into YATL-compatible keyword attrs.

    YATL takes element attributes as `_`-prefixed keywords, which is unreadable for the
    hyphenated ones (`data-bs-toggle`, `aria-expanded`). Write them literally and pass the
    dict through here. Already-prefixed keys are left alone.
    """
    return {(key if key.startswith("_") else f"_{key}"): value for key, value in attrs.items()}


def markdown_to_text(markdown: str) -> str:
    """Render markdown to HTML, then strip tags for plain-text contexts like search.

    Raw HTML is escaped before conversion, mirroring `MarkdownMixin`, so the result
    matches the text a visitor actually sees.
    """
    rendered = _MARKDOWN.convert(html.escape(markdown))
    text = _TAG_PATTERN.sub(" ", rendered)
    return _WHITESPACE_PATTERN.sub(" ", html.unescape(text)).strip()
