"""Fixture that gives templates hrefs for the fixed site links."""

from py4web.core import Fixture, Template

from common.constants import SITE_LINKS
from py4web import request
from shared_code.modules.link_tracking import LinkPlacement


def plain_site_link_href(name: str, placement: LinkPlacement) -> str:
    """Return a site link's own URL, for templates rendered without click tracking."""
    return SITE_LINKS[name]


class SiteLinkHelpers(Fixture):
    """Give templates `site_link_href(name, placement)`, tracked when the request allows it.

    py4web runs `on_success` in reverse fixture order and the DAL fixture hands its connection
    back in its own `on_success`. List this fixture after `db`, so it runs while the request
    still holds the connection.

    Only GET and HEAD requests resolve gids, because creating a missing link commits and that
    must not happen halfway through a form submission. Other requests get the plain URLs.
    """

    def on_success(self, context: dict) -> None:
        """Add the formatter to the template context only, never to a JSON payload."""
        if not isinstance(context["output"], dict):
            return

        if request.method in {"GET", "HEAD"}:
            # imported here: common.models imports this fixtures package
            from ..models.link_tracking import site_link_href_factory

            context["template_inject"]["site_link_href"] = site_link_href_factory()
        else:
            context["template_inject"]["site_link_href"] = plain_site_link_href


site_link_helpers = SiteLinkHelpers()


def site_link_fixtures(template: str | Template | Fixture | None) -> tuple[Fixture, ...]:
    """Return the site link fixture for chains that render a template; JSON routes get none."""
    if template is None:
        return ()
    return (site_link_helpers,)
