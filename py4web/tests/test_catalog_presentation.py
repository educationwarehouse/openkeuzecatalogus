"""Public catalogue presentation of product price tiers."""

import uuid

from apps._default.models.catalog_presentation import catalog_fields, display_catalog_value
from common.models.link_tracking import CatalogLinkHrefs

from shared_code.data_model.constants import ProductTieredPricing

SCHOOL_SIZE_PRICING: ProductTieredPricing = {
    "price_type": "schoolSize",
    "tiers": [
        {"qty": 200, "price_excl": 157.02, "price_incl": 190.0},
        {"qty": 400, "price_excl": None, "price_incl": 290.0},
    ],
}


def test_tiered_pricing_renders_a_table_with_thresholds_and_both_vat_amounts() -> None:
    """School-size tiers show the student threshold and the price excluding and including VAT."""
    html = str(display_catalog_value(SCHOOL_SIZE_PRICING, entity_kind="product", field_name="tiered_pricing"))

    assert '<table class="okl-price-tiers">' in html
    assert "<caption>Staffelprijzen naar schoolgrootte</caption>" in html
    assert '<th scope="col">Vanaf aantal leerlingen</th>' in html
    assert "<td>200</td><td>€\u00a0157,02</td><td>€\u00a0190,00</td>" in html
    assert '<td>400</td><td><span class="okl-data-empty">Niet opgegeven</span></td><td>€\u00a0290,00</td>' in html


def test_order_tiers_count_copies() -> None:
    """Order tiers use ordered copies as their threshold."""
    tier_pricing: ProductTieredPricing = {
        "price_type": "tier",
        "tiers": [{"qty": 10, "price_excl": 27.5, "price_incl": 29.15}],
    }

    html = str(display_catalog_value(tier_pricing, entity_kind="product", field_name="tiered_pricing"))

    assert "<caption>Staffelprijzen per besteld aantal</caption>" in html
    assert '<th scope="col">Vanaf aantal exemplaren</th>' in html


def test_specifications_include_the_full_price_information() -> None:
    """Specifications list both base price amounts and the tier table, not only the base price."""
    fields = catalog_fields(
        {
            "gid": str(uuid.uuid4()),
            "recommended_price": 90.0,
            "recommended_price_excl": 74.38,
            "tiered_pricing": SCHOOL_SIZE_PRICING,
        },
        "product",
        CatalogLinkHrefs("product", "detail_fields", {}),
    )

    # the first field is the gid that tracked links are stored under
    price_fields = fields[1:]

    assert [field["label"] for field in price_fields] == ["Prijs incl. btw", "Prijs excl. btw", "Staffelprijzen"]
    assert price_fields[0]["value"] == "€\u00a090,00"
    assert price_fields[1]["value"] == "€\u00a074,38"
    assert "okl-price-tiers" in str(price_fields[2]["value"])
