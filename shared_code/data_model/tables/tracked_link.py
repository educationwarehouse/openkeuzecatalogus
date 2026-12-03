"""Outbound links whose clicks are counted through the `/c/<gid>` redirect."""

import datetime as dt
import typing as t

from pydal.validators import IS_IN_SET
from typedal import relationship
from typedal.fields import TextField, TypedField

from shared_code.data_model.fields import UUIDReferenceField
from shared_code.data_model.fields.uuid import OptionalUUIDField
from shared_code.data_model.tables.base import TableWithGid

TrackedLinkEntityKind = t.Literal["product", "method", "supplier"]
TRACKED_LINK_ENTITY_KINDS = t.get_args(TrackedLinkEntityKind)


class TrackedLink(TableWithGid):
    """One external URL, either from a catalogue record field or a named site location."""

    url = TextField(label="URL", notnull=True)
    entity_kind = TypedField(
        str | None,
        length=20,
        requires=IS_IN_SET(TRACKED_LINK_ENTITY_KINDS, zero=None),
        label="Type catalogusitem",
    )
    entity_gid = OptionalUUIDField(label="Catalogusitem")
    field_name = TypedField(str | None, length=80, label="Veld")
    name = TypedField(str | None, length=120, label="Naam sitelink")
    # filled by the database default so every row uses the same clock
    created_at = TypedField(dt.datetime, writable=False, label="Aangemaakt op")


class TrackedLinkClick(TableWithGid):
    """One anonymous click on a tracked link, without session or user data."""

    link_gid = UUIDReferenceField(label="Link")
    # filled by the database default so every row uses the same clock
    clicked_at = TypedField(dt.datetime, writable=False, label="Geklikt op")
    placement = TypedField(str | None, length=40, label="Plek op de pagina")
    fallback = TypedField(bool, default=False, label="Terugvallink")

    link = relationship(TrackedLink, lambda click, link: click.link_gid == link.gid)
