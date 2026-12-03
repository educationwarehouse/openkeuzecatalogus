"""Structural validation for product tiered pricing JSON."""

import typing as t

from pydal.validators import IS_JSON, ValidationError

TIER_PRICE_KEYS = ("price_excl", "price_incl")


def is_amount(value: t.Any) -> bool:
    """Return whether *value* is a price amount or an explicitly unknown (None) amount."""
    if value is None:
        return True

    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_price_tier(tier: t.Any) -> bool:
    """Return whether *tier* has an integer quantity and both price amounts."""
    if not isinstance(tier, dict):
        return False

    qty = tier.get("qty")
    if not isinstance(qty, int) or isinstance(qty, bool):
        return False

    return all(key in tier and is_amount(tier[key]) for key in TIER_PRICE_KEYS)


def is_tiered_pricing(value: t.Any) -> bool:
    """Return whether *value* matches the `ProductTieredPricing` structure."""
    if not isinstance(value, dict):
        return False

    if not isinstance(value.get("price_type"), str):
        return False

    tiers = value.get("tiers")
    if not isinstance(tiers, list):
        return False

    return all(is_price_tier(tier) for tier in tiers)


# noinspection PyPep8Naming
class IS_TIERED_PRICING(IS_JSON):
    """Validate JSON input and require the `ProductTieredPricing` structure."""

    def __init__(
        self,
        error_message: str = "Ongeldige JSON",
        structure_error_message: str = (
            'Verwacht {"price_type": "...", "tiers": [{"qty": 1, "price_excl": 1.0, "price_incl": 1.21}]}'
        ),
    ) -> None:
        """Initialize the validator with messages for malformed JSON and unexpected structure."""
        super().__init__(error_message=error_message)
        self.structure_error_message = structure_error_message

    def validate(self, value: t.Any, record_id: int | None = None) -> t.Any:
        """Parse JSON input and reject values that do not match the tiered-pricing structure."""
        if value == "":
            return None

        parsed = super().validate(value, record_id)
        if parsed is None:
            return None

        if not is_tiered_pricing(parsed):
            raise ValidationError(self.translator(self.structure_error_message))

        return parsed
