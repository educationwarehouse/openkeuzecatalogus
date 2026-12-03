"""Types and fixed vocabularies for outbound link tracking."""

import dataclasses as dc
import typing as t

from typedal import TypedTable

from shared_code.data_model import TrackedLinkEntityKind

LinkPlacement = t.Literal[
    # catalogue data links
    "detail_button",
    "detail_fields",
    "compare",
    "catalog_results",
    # site-level links
    "nav_desktop",
    "nav_mobile",
    "home_planning",
]
LINK_PLACEMENTS: frozenset[str] = frozenset(t.get_args(LinkPlacement))

# The detail page's "Meer informatie" button uses the first filled field, in this order.
DETAIL_BUTTON_FIELDS = ("more_information", "preview_digital_environment", "demo_environment_link")
DETAIL_BUTTON_FALLBACK_FIELDS = DETAIL_BUTTON_FIELDS[1:]


class PublicRecordSource(t.Protocol):
    """A catalogue domain that can load one of its records while the public catalogue shows it."""

    @property
    def entity_kind(self) -> TrackedLinkEntityKind:
        """The catalogue kind whose records this source loads."""
        ...

    def public_record(self, gid: str) -> TypedTable | None:
        """Return the record, or None when it does not exist or is not public."""
        ...


@dc.dataclass(frozen=True, slots=True)
class CatalogLinkTarget:
    """One URL as it appears in one field of one catalogue record."""

    entity_kind: TrackedLinkEntityKind
    entity_gid: str
    field_name: str
    url: str
