"""Public comparison data assembly."""

import json
import typing as t

from endow import Domain
from typedal.tables import TypedRow

from shared_code.data_model import Method, Product, Supplier
from shared_code.data_model.constants import get_themes
from shared_code.data_model.constants.catalog import CatalogListingKind
from shared_code.data_model.fields import is_public_readable_field
from shared_code.modules.catalog_filters import CatalogEntityKind
from shared_code.modules.comparison.types import (
    ComparisonField,
    ComparisonPage,
    ComparisonRecord,
    ComparisonValueLinks,
    ComparisonVision,
    ComparisonVisionValue,
    VisionIds,
)
from shared_code.modules.methods import MethodBackend
from shared_code.modules.products import ProductBackend
from shared_code.modules.visions import VisionBackend
from shared_code.services import Applogger
from shared_code.util.lists import uniq
from shared_code.util.types import Ordered
from shared_code.util.urls import catalog_external_url, catalog_external_urls


class ComparisonBackend(Domain):
    """Load public catalogue records and their resolved visions for comparison."""

    methods: MethodBackend
    products: ProductBackend
    applog: Applogger
    visions: VisionBackend

    def load_public_comparison(self, entity_kind: CatalogListingKind, gids: Ordered[str]) -> ComparisonPage:
        """Return selected public records in URL order with their comparison payload."""
        if entity_kind == "method":
            rows = self.methods.list_public_methods_for_comparison(gids)
        else:
            rows = self.products.list_public_products_for_comparison(gids, catalog_kind=entity_kind)

        model_kind: CatalogEntityKind = "method" if entity_kind == "method" else "product"
        rows_by_gid = {row.gid: row for row in rows}
        ordered_rows = [rows_by_gid[gid] for gid in gids if gid in rows_by_gid]
        visions_by_gid, vision_ids = self._comparison_visions(ordered_rows, model_kind)
        fields_by_gid = {row.gid: self._comparison_field_values(row, model_kind) for row in ordered_rows}
        links_by_gid = {row.gid: self._comparison_field_links(row, model_kind) for row in ordered_rows}
        fields = self._comparison_fields(ordered_rows, model_kind, fields_by_gid, links_by_gid)
        visions = self._comparison_vision_rows(ordered_rows, visions_by_gid)

        self.applog.log_catalog_compare(
            model_kind,
            requested_gids=gids,
            rows=ordered_rows,
            vision_ids=vision_ids,
        )
        return {
            "records": [self._comparison_record(row) for row in ordered_rows],
            "fields": fields,
            "visions": visions,
            "missing_count": len(gids) - len(ordered_rows),
            "catalog_entity_kind": model_kind,
        }

    @staticmethod
    def _table(entity_kind: CatalogEntityKind) -> type[Method] | type[Product]:
        """Return the model table compared for an entity kind."""
        if entity_kind == "method":
            return Method
        return Product

    @classmethod
    def _comparison_field_values(cls, row: TypedRow, entity_kind: CatalogEntityKind) -> dict[str, t.Any]:
        """Return the raw public field values; the template represents each value exactly once."""
        table = cls._table(entity_kind)

        record = {name: row[name] for name in table.fields if is_public_readable_field(table, name)}
        record["supplier"] = row.supplier.name
        record.pop("supplier_gid", None)
        if entity_kind == "product":
            record["method"] = row.method.name
            record.pop("method_gid", None)

        return record

    @classmethod
    def _comparison_text(cls, entity_kind: CatalogEntityKind, name: str, value: t.Any) -> str:
        """Represent a value as text, only to decide whether the selected records differ."""
        # The template shows every empty value as "Niet opgegeven", so empty values never differ from each other.
        if value is None or value == "" or value == [] or value == {}:
            return ""

        table = cls._table(entity_kind)
        represent = getattr(getattr(table, name, None), "represent", None)
        if callable(represent):
            return str(represent(value, None))
        elif isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)

        return str(value)

    @classmethod
    def _comparison_field_links(cls, row: TypedRow, entity_kind: CatalogEntityKind) -> dict[str, ComparisonValueLinks]:
        """Collect the URLs of each public field from its raw value, with the text items next to them.

        Represented values join list items into one string, so a field with several URLs
        could otherwise only be shown as one broken link. List items that are not URLs are
        shown under the links.
        """
        table = cls._table(entity_kind)

        links: dict[str, ComparisonValueLinks] = {}
        for name in table.fields:
            if not is_public_readable_field(table, name):
                continue

            value = row[name]
            if not isinstance(value, (str, list)):
                continue

            if not (urls := catalog_external_urls(value)):
                continue

            items = value if isinstance(value, list) else []
            texts = [text for item in items if not catalog_external_url(item) and (text := item.strip())]
            links[name] = {"links": urls, "texts": texts}

        return links

    @classmethod
    def _comparison_fields(
        cls,
        rows: list[Method | Product],
        entity_kind: CatalogEntityKind,
        fields_by_gid: dict[str, dict[str, t.Any]],
        links_by_gid: dict[str, dict[str, ComparisonValueLinks]],
    ) -> list[ComparisonField]:
        """Transpose record fields into display rows and mark changed values."""
        field_names = uniq(name for row in rows for name in fields_by_gid[row.gid])
        no_links: ComparisonValueLinks = {"links": [], "texts": []}

        result: list[ComparisonField] = []
        for name in field_names:
            label = cls._field_label(entity_kind, name)
            values = [fields_by_gid[row.gid].get(name) for row in rows]
            links = [links_by_gid[row.gid].get(name, no_links) for row in rows]
            texts = {cls._comparison_text(entity_kind, name, value) for value in values}
            result.append({"name": name, "label": label, "values": values, "links": links, "different": len(texts) > 1})

        return result

    @classmethod
    def _comparison_record(cls, row: TypedRow) -> ComparisonRecord:
        """Convert a public ORM row into a comparison column heading."""
        return {
            "gid": row["gid"],
            "name": row.get("name") or row["gid"],
            "image_url": row.get("image_url") or "",
        }

    @classmethod
    def _field_label(cls, entity_kind: CatalogEntityKind, name: str) -> str:
        """Return the model's human-readable label, with a readable fallback."""
        relationship_labels = {"supplier": "Aanbieder", "method": "Methode"}
        if label := relationship_labels.get(name):
            return label

        table = cls._table(entity_kind)
        return str(getattr(getattr(table, name, None), "label", None) or name.replace("_", " ").capitalize())

    def _comparison_visions(
        self, rows: list[Method | Product], entity_kind: CatalogEntityKind
    ) -> tuple[dict[str, list[ComparisonVisionValue]], VisionIds]:
        """Resolve every theme from a method first, then its supplier."""
        sources = {
            row.gid: (
                t.cast(Method, row if entity_kind == "method" else row.method),
                t.cast(Supplier, row.supplier),
            )
            for row in rows
        }
        resolved_by_gid, vision_ids = self.visions.resolve_public_visions(sources)
        result: dict[str, list[ComparisonVisionValue]] = {
            gid: [
                ComparisonVisionValue(
                    source=vision["source"],
                    content=vision["content"],
                    properties=json.dumps(
                        vision["properties"],
                        ensure_ascii=False,
                        indent=2,
                        default=str,
                    ),
                )
                for vision in visions
            ]
            for gid, visions in resolved_by_gid.items()
        }
        return result, vision_ids

    @classmethod
    def _comparison_vision_rows(
        cls,
        rows: list[Method | Product],
        visions_by_gid: dict[str, list[ComparisonVisionValue]],
    ) -> list[ComparisonVision]:
        """Transpose resolved visions into their education-quality theme rows."""
        return [
            {
                "theme": title,
                "values": [visions_by_gid[row.gid][index] for row in rows],
                "different": len({tuple(visions_by_gid[row.gid][index].values()) for row in rows}) > 1,
            }
            for index, title in enumerate(get_themes().values())
        ]
