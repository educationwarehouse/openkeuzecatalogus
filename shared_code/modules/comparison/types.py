"""Typed template payloads for public method and product comparisons."""

import typing as t

from shared_code.data_model import CatalogEntityKind
from shared_code.modules.visions.types import VisionIds


class ComparisonValueLinks(t.TypedDict):
    """The URLs in one raw field value, one per item for list fields, and its other list items."""

    links: list[str]
    texts: list[str]


class ComparisonField(t.TypedDict):
    """One public model field displayed across all selected records."""

    name: str
    label: str
    # Raw field values in record order; the compare template represents each value for display.
    values: list[t.Any]
    # per record: the URLs in the raw value, and its other list items when it has URLs
    links: list[ComparisonValueLinks]
    different: bool


class ComparisonVision(t.TypedDict):
    """One education-quality theme displayed across all selected records."""

    theme: str
    values: list[ComparisonVisionValue]
    different: bool


class ComparisonVisionValue(t.TypedDict):
    """A resolved vision value for one selected record."""

    source: str
    content: str
    properties: str


class ComparisonRecord(t.TypedDict):
    """One selected catalogue record used as a comparison column heading."""

    gid: str
    name: str
    image_url: str


class ComparisonPage(t.TypedDict):
    """Data needed to render a public comparison page."""

    records: list[ComparisonRecord]
    fields: list[ComparisonField]
    visions: list[ComparisonVision]
    missing_count: int
    # packages are products too, so this is the model kind behind the compared listing
    catalog_entity_kind: CatalogEntityKind


__all__ = [
    "ComparisonField",
    "ComparisonPage",
    "ComparisonRecord",
    "ComparisonValueLinks",
    "ComparisonVision",
    "ComparisonVisionValue",
    "VisionIds",
]
