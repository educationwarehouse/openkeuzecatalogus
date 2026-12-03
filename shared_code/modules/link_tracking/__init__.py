"""Click tracking for outbound links."""

from .module import LinkTracking, is_safe_destination
from .types import (
    DETAIL_BUTTON_FALLBACK_FIELDS,
    DETAIL_BUTTON_FIELDS,
    LINK_PLACEMENTS,
    CatalogLinkTarget,
    LinkPlacement,
)

__all__ = [
    "DETAIL_BUTTON_FALLBACK_FIELDS",
    "DETAIL_BUTTON_FIELDS",
    "LINK_PLACEMENTS",
    "CatalogLinkTarget",
    "LinkPlacement",
    "LinkTracking",
    "is_safe_destination",
]
