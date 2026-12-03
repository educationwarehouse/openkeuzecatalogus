"""Shared base table definition for the project's data model tables."""

from typedal import TypedTable

from shared_code.data_model.fields import InternalUUIDField
from shared_code.data_model.mixins.effdt.mixin import EffdtFields
from shared_code.data_model.mixins.markdown import MarkdownMixin
from shared_code.data_model.mixins.timestamps import UtcTimestampsMixin


class TableWithGid(TypedTable):
    """Base table for almost all tables in the platform, simply adds a gid field."""

    gid = InternalUUIDField(label="Unieke Identifier", public=True)


class BaseTable(TableWithGid, UtcTimestampsMixin, MarkdownMixin):
    """Base table for most tables in the platform.

    Adds gid field, UTC timestamps and markdown conversion to all tables.
    """


class EffdtTable(EffdtFields, BaseTable):
    """Concrete base table for effective-dated source models."""
