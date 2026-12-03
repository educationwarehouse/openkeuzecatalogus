"""Give outbound links a unique gid and record anonymous clicks on them."""

import typing as t

from endow import Domain

from shared_code.data_model import TrackedLink, TrackedLinkClick, TrackedLinkEntityKind
from shared_code.data_model.fields import is_public_readable_field
from shared_code.data_model.tables.tracked_link import TRACKED_LINK_ENTITY_KINDS
from shared_code.data_model.validators.is_uuid import is_uuid
from shared_code.modules.methods import MethodBackend
from shared_code.modules.products import ProductBackend
from shared_code.modules.suppliers import SupplierBackend
from shared_code.util.urls import catalog_external_url, catalog_external_urls

from .types import (
    DETAIL_BUTTON_FALLBACK_FIELDS,
    LINK_PLACEMENTS,
    CatalogLinkTarget,
    LinkPlacement,
    PublicRecordSource,
)

if t.TYPE_CHECKING:
    from shared_code.infra.database import DatabaseContext

SITE_LINK_NAME_LENGTH = 120


def is_safe_destination(url: str) -> bool:
    """Accept an absolute HTTP(S) URL that can be sent as a redirect header as it is.

    Whitespace and control characters are refused: a line break cannot go into a `Location`
    header, and a value such as "https://a, https://b" holds several URLs rather than one.
    """
    if catalog_external_url(url) != url:
        return False

    return not any(character.isspace() or not character.isprintable() for character in url)


class LinkTracking(Domain):
    """Create tracked links for rendered pages and count the clicks that pass through them."""

    db: DatabaseContext
    # the catalogue domains whose records can hold tracked links
    products: ProductBackend
    methods: MethodBackend
    suppliers: SupplierBackend

    def catalog_link_gids(self, targets: t.Iterable[CatalogLinkTarget]) -> dict[CatalogLinkTarget, str]:
        """Return the link gid per target, creating links for URLs that were not seen before.

        Targets that are not a valid catalogue record or a safe absolute HTTP(S) URL are left out,
        so callers render those values without tracking.
        """
        wanted = {target for target in targets if self._is_trackable(target)}
        if not wanted:
            return {}

        found = self._existing_catalog_links(wanted)

        if missing := wanted - found.keys():
            # one statement for the whole page; ORDER BY gives every replica the same insert order,
            # so concurrent first renders cannot deadlock on the unique index
            rows = list(missing)
            self.db.executesql(
                """
                INSERT INTO tracked_link (entity_kind, entity_gid, field_name, url)
                SELECT entity_kind, entity_gid, field_name, url
                FROM unnest(
                    %(entity_kinds)s::varchar[], %(entity_gids)s::uuid[], %(field_names)s::varchar[], %(urls)s::text[]
                ) AS missing (entity_kind, entity_gid, field_name, url)
                ORDER BY entity_kind, entity_gid, field_name, url
                ON CONFLICT (entity_kind, entity_gid, field_name, md5(url)) WHERE name IS NULL DO NOTHING;
                """,
                placeholders={
                    "entity_kinds": [row.entity_kind for row in rows],
                    "entity_gids": [row.entity_gid for row in rows],
                    "field_names": [row.field_name for row in rows],
                    "urls": [row.url for row in rows],
                },
            )
            self.db.commit()

            found |= self._existing_catalog_links(missing)

        return found

    def site_link_gids(self, links: t.Mapping[str, str]) -> dict[str, str]:
        """Return the link gid per site link name, creating links on first use.

        `links` maps a fixed name such as `nav.over_sivon` to its URL. Invalid entries are left out.
        """
        wanted = {
            name: url
            for name, url in links.items()
            if name and len(name) <= SITE_LINK_NAME_LENGTH and is_safe_destination(url)
        }
        if not wanted:
            return {}

        found = self._existing_site_links(wanted)

        if missing := sorted(wanted.keys() - found.keys()):
            # one fixed order on every replica, so concurrent first renders cannot deadlock
            for name in missing:
                self.db.executesql(
                    """
                    INSERT INTO tracked_link (url, name)
                    VALUES (%(url)s, %(name)s)
                    ON CONFLICT (name, md5(url)) WHERE name IS NOT NULL DO NOTHING;
                    """,
                    placeholders={"url": wanted[name], "name": name},
                )
            self.db.commit()

            found |= self._existing_site_links({name: wanted[name] for name in missing})

        return found

    def destination(self, link_gid: str, site_links: t.Mapping[str, str]) -> str | None:
        """Return where a tracked link leads without counting a click, or None for a link that is not shown.

        `site_links` are the site links the templates currently render, by name.
        """
        link = self._current_link(link_gid, site_links)
        return link.url if link else None

    def record_click(
        self, link_gid: str, placement: str | list[str] | None, site_links: t.Mapping[str, str]
    ) -> str | None:
        """Store one anonymous click and return the destination, or None for a link that is not shown.

        A link is only followed while the site still shows its URL: the record is public and its
        field still holds the URL, or `site_links` still maps the name to it. So a removed URL
        stops redirecting, even from old search results and bookmarks.

        An unknown placement is stored as empty instead of refusing the redirect, so a changed
        `from` parameter never blocks a visitor. That includes a repeated `from`, which the
        request parser hands over as a list.
        """
        link = self._current_link(link_gid, site_links)
        if link is None:
            return None

        is_known = isinstance(placement, str) and placement in LINK_PLACEMENTS
        known_placement = t.cast(LinkPlacement, placement) if is_known else None

        TrackedLinkClick.insert(
            link_gid=link.gid,
            placement=known_placement,
            fallback=self._is_fallback(link, known_placement),
        )
        self.db.commit()

        return link.url

    @staticmethod
    def _link(link_gid: str) -> TrackedLink | None:
        """Load a link whose stored URL is still safe to redirect to.

        The uuid check comes first because Postgres raises an error on an invalid uuid literal.
        """
        link = TrackedLink.where(TrackedLink.gid == link_gid.strip()).first() if is_uuid(link_gid) else None

        if link and is_safe_destination(link.url):
            return link
        else:
            return None

    def _current_link(self, link_gid: str, site_links: t.Mapping[str, str]) -> TrackedLink | None:
        """Load a link whose URL the site still shows, so a removed URL stops redirecting."""
        link = self._link(link_gid)
        if link is None:
            return None

        if self._is_shown(link, site_links):
            return link
        else:
            return None

    def _is_shown(self, link: TrackedLink, site_links: t.Mapping[str, str]) -> bool:
        """Whether the site still renders this link's URL, from `site_links` or from its record."""
        if link.name is not None:
            return site_links.get(link.name) == link.url
        else:
            return self._record_shows_url(link)

    def _record_source(self, entity_kind: str | None) -> PublicRecordSource | None:
        """Return the catalogue domain that knows when records of this kind are public."""
        sources: tuple[PublicRecordSource, ...] = (self.products, self.methods, self.suppliers)
        return next((source for source in sources if source.entity_kind == entity_kind), None)

    def _record_shows_url(self, link: TrackedLink) -> bool:
        """The link's record is public and its public field still holds the link's URL."""
        source = self._record_source(link.entity_kind)
        if not (source and link.entity_gid and link.field_name):
            return False

        table = self.db.find_model(source.entity_kind)
        assert table, f"catalogue domain '{source.entity_kind}' should have a model with the same table name"
        if link.field_name not in table.fields or not is_public_readable_field(table, link.field_name):
            return False

        record = source.public_record(link.entity_gid)
        if record is None:
            return False

        value = record[link.field_name]
        return isinstance(value, (str, list)) and link.url in catalog_external_urls(value)

    @staticmethod
    def _is_fallback(link: TrackedLink, placement: LinkPlacement | None) -> bool:
        """The detail button fell back when it linked a record's preview or demo field."""
        return (
            placement == "detail_button"
            and link.entity_gid is not None
            and link.field_name in DETAIL_BUTTON_FALLBACK_FIELDS
        )

    @staticmethod
    def _is_trackable(target: CatalogLinkTarget) -> bool:
        """Accept a known record kind, a field, a valid record gid and a safe URL."""
        return (
            target.entity_kind in TRACKED_LINK_ENTITY_KINDS
            and bool(target.field_name)
            and is_uuid(target.entity_gid)
            and is_safe_destination(target.url)
        )

    @staticmethod
    def _existing_catalog_links(targets: set[CatalogLinkTarget]) -> dict[CatalogLinkTarget, str]:
        """Find the stored links for the given targets in one query on the catalogue link index."""
        rows = (
            TrackedLink.where(TrackedLink.name == None)
            .where(TrackedLink.entity_kind.belongs({target.entity_kind for target in targets}))
            .where(TrackedLink.entity_gid.belongs({target.entity_gid for target in targets}))
            .where(TrackedLink.field_name.belongs({target.field_name for target in targets}))
            .where(TrackedLink.url.belongs({target.url for target in targets}))
            .select(
                TrackedLink.gid,
                TrackedLink.entity_kind,
                TrackedLink.entity_gid,
                TrackedLink.field_name,
                TrackedLink.url,
            )
            .collect()
        )

        found: dict[CatalogLinkTarget, str] = {}
        for row in rows:
            assert row.entity_gid and row.field_name, "tracked_link_one_target gives catalogue links a record and field"
            stored = CatalogLinkTarget(
                entity_kind=t.cast(TrackedLinkEntityKind, row.entity_kind),
                entity_gid=row.entity_gid,
                field_name=row.field_name,
                url=row.url,
            )

            # the per-column filters above can also match a combination nobody asked for
            if stored in targets:
                found[stored] = row.gid

        return found

    @staticmethod
    def _existing_site_links(links: t.Mapping[str, str]) -> dict[str, str]:
        """Find the stored links for the given site link names and URLs in one query."""
        rows = (
            TrackedLink.where(TrackedLink.name.belongs(set(links)))
            .where(TrackedLink.url.belongs(set(links.values())))
            .select(TrackedLink.gid, TrackedLink.name, TrackedLink.url)
            .collect()
        )

        return {name: row.gid for row in rows if (name := row.name) and links.get(name) == row.url}
