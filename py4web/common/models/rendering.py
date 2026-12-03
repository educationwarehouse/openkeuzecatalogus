"""Helpers for rendering shared YATL templates."""

import typing as t
from pathlib import Path

import py4web
from common.fixtures.site_links import plain_site_link_href
from common.fixtures.static_hash import static_hash
from py4web import URL

COMMON_PATH = Path("/p4w/common")


def yatl_render(template: str, templates_path: Path | None = None, **context: t.Any) -> str:
    """Render a YATL template from the shared templates directory."""
    templates_path = templates_path or COMMON_PATH / "templates"
    return py4web.render(filename=templates_path / template, path=templates_path, context=context, delimiters="[[ ]]")


def render_template(
    template: str,
    templates_path: Path | None = None,
    **context: t.Any,
) -> str:
    """Render a shared template with ``URL``, ``STATIC`` and plain site links available in its context."""
    context.setdefault("URL", URL)
    context.setdefault("STATIC", static_hash.url_with_hash)
    # rendered outside a request's fixture chain (error pages), so no tracked site links
    context.setdefault("site_link_href", plain_site_link_href)
    return yatl_render(template, templates_path=templates_path, **context)
