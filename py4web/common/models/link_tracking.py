"""Hrefs that send outbound clicks through the `/c/<gid>` redirect.

Everything that queries the database runs in controllers or fixtures: py4web hands the
connection back before the template renders, so templates only format resolved hrefs.
"""

import dataclasses as dc
import typing as t

from common.constants import SITE_LINKS
from py4web import URL
from shared_code.modules.link_tracking import CatalogLinkTarget, LinkPlacement
from shared_code.util.urls import catalog_external_url, catalog_external_urls

from .backend import backend

if t.TYPE_CHECKING:
    from shared_code.data_model import TrackedLinkEntityKind

# (record gid, field name, field value); list values are tracked per URL item.
CatalogLinkValue = tuple[str, str, str | list[str] | None]
SiteLinkHref = t.Callable[[str, LinkPlacement], str]

# Site link gids never change once created, so one lookup per process is enough.
_site_link_gids: dict[str, str] = {}


def tracked_href(link_gid: str, placement: LinkPlacement) -> str:
    """Return the redirect route that counts a click before opening the link."""
    return URL("c", link_gid, vars={"from": placement}, use_appname=False)


def site_link_href_factory() -> SiteLinkHref:
    """Resolve all site link gids now and return a formatter that needs no database."""
    if missing := {name: url for name, url in SITE_LINKS.items() if name not in _site_link_gids}:
        _site_link_gids.update(backend.link_tracking.site_link_gids(missing))

    gids = dict(_site_link_gids)

    def site_link_href(name: str, placement: LinkPlacement) -> str:
        """Return the tracked href for a named site link, or its own URL when it is not tracked."""
        if link_gid := gids.get(name):
            return tracked_href(link_gid, placement)
        else:
            return SITE_LINKS[name]

    return site_link_href


@dc.dataclass(frozen=True, slots=True)
class CatalogLinkHrefs:
    """Tracked hrefs for the catalogue URLs on one rendered page, fetched in one go."""

    entity_kind: TrackedLinkEntityKind
    placement: LinkPlacement
    gids: dict[CatalogLinkTarget, str]

    def with_placement(self, placement: LinkPlacement) -> CatalogLinkHrefs:
        """Reuse the same links for another place on the page, without another lookup."""
        return dc.replace(self, placement=placement)

    def href(self, entity_gid: str, field_name: str, url: str) -> str:
        """Return the tracked href for a URL, or the URL itself when it is not tracked."""
        if normalized := catalog_external_url(url):
            link_gid = self.gids.get(CatalogLinkTarget(self.entity_kind, entity_gid, field_name, normalized))
        else:
            link_gid = None

        if link_gid:
            return tracked_href(link_gid, self.placement)
        else:
            return url

    def for_field(self, entity_gid: str, field_name: str) -> t.Callable[[str], str]:
        """Bind a record field, for renderers that only know the URL they are linking."""
        return lambda url: self.href(entity_gid, field_name, url)


def catalog_link_hrefs(
    entity_kind: TrackedLinkEntityKind,
    placement: LinkPlacement,
    values: t.Iterable[CatalogLinkValue],
) -> CatalogLinkHrefs:
    """Create or look up the tracked links for all catalogue URLs on a page in one batch.

    Call this from a controller, while the request still holds its database connection.
    """
    targets: list[CatalogLinkTarget] = []
    for entity_gid, field_name, value in values:
        for url in catalog_external_urls(value):
            targets.append(CatalogLinkTarget(entity_kind, entity_gid, field_name, url))

    return CatalogLinkHrefs(entity_kind, placement, backend.link_tracking.catalog_link_gids(targets))
