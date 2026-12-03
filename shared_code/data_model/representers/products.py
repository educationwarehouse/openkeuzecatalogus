"""Product field representer helpers."""

import typing as t

from shared_code.data_model.constants import (
    DELIVERY_TYPE_LABELS,
    PRODUCT_COMPOSITION_LABELS,
    TIERED_PRICE_QUANTITY_LABELS,
    TIERED_PRICE_TYPE_LABELS,
    ProductPriceTier,
    ProductTieredPricing,
)
from shared_code.data_model.representers.numbers import dutch_currency


def product_composition(value: str, *_: t.Any) -> str:
    """Render a product-composition code using its maintained Dutch label."""
    return PRODUCT_COMPOSITION_LABELS.get(value, value)


class DeliveryTypeGroup(t.TypedDict):
    """Delivery-type codes that share an ordering channel, such as "Via school"."""

    label: str
    codes: list[str]


# Channels are listed in this order; unknown future codes are kept visible in a trailing group.
DELIVERY_TYPE_GROUP_ORDER = ("Via school", "Particulier", "Overig")


def group_delivery_types(codes: list[str] | None) -> list[DeliveryTypeGroup]:
    """Group delivery-type codes by ordering channel, keeping the supplied order and dropping duplicates."""
    codes_per_group: dict[str, list[str]] = {label: [] for label in DELIVERY_TYPE_GROUP_ORDER}

    for code in dict.fromkeys(codes or []):
        label = DELIVERY_TYPE_LABELS.get(code)
        if label is None:
            codes_per_group["Overig"].append(code)
        else:
            codes_per_group[label["group"]].append(code)

    return [{"label": label, "codes": group_codes} for label, group_codes in codes_per_group.items() if group_codes]


def delivery_type(value: str, *_: t.Any) -> str:
    """Render one Edu-V delivery-type code using its short Dutch label; unknown codes stay raw."""
    label = DELIVERY_TYPE_LABELS.get(value)
    if label is None:
        return value

    return label["name"]


def delivery_types(value: list[str] | None, *_: t.Any) -> str:
    """Render delivery-type codes as Dutch labels, grouped per ordering channel when there are several."""
    codes = list(dict.fromkeys(value or []))
    if not codes:
        return "Niet opgegeven"

    if len(codes) == 1:
        return delivery_type(codes[0])

    return "; ".join(
        f"{group['label']}: {', '.join(delivery_type(code) for code in group['codes'])}"
        for group in group_delivery_types(codes)
    )


def price_tier_amount(value: float | None, vat_label: str) -> str:
    """Render one tier amount with its VAT label, or a placeholder when unknown."""
    if value is None:
        return "onbekend"

    return f"{dutch_currency(value)} {vat_label}"


def price_tier_line(tier: ProductPriceTier, quantity_label: str) -> str:
    """Render one price tier as a single line of text."""
    excl = price_tier_amount(tier["price_excl"], "excl. btw")
    incl = price_tier_amount(tier["price_incl"], "incl. btw")
    return f"Vanaf {tier['qty']} {quantity_label}: {excl} / {incl}"


def tiered_pricing(value: ProductTieredPricing | None, *_: t.Any) -> str:
    """Render product price tiers as multi-line text."""
    if not value or not value["tiers"]:
        return ""

    price_type = value["price_type"]
    quantity_label = TIERED_PRICE_QUANTITY_LABELS.get(price_type, "stuks")
    heading = TIERED_PRICE_TYPE_LABELS.get(price_type, "Staffelprijzen")

    return "\n".join([f"{heading}:", *(price_tier_line(tier, quantity_label) for tier in value["tiers"])])
