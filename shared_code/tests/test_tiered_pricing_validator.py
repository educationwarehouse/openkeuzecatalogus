"""Tests for tiered-pricing JSON validation."""

import pytest

from shared_code.data_model.validators.is_tiered_pricing import IS_TIERED_PRICING

VALID_PRICING = {
    "price_type": "schoolSize",
    "tiers": [
        {"qty": 200, "price_excl": 157.02, "price_incl": 190.0},
        {"qty": 400, "price_excl": None, "price_incl": 290},
    ],
}


def test_is_tiered_pricing_accepts_structured_dict() -> None:
    """Accept imported dicts with complete tiers, including explicitly unknown amounts."""
    parsed, error = IS_TIERED_PRICING()(VALID_PRICING)

    assert error is None
    assert parsed == VALID_PRICING


def test_is_tiered_pricing_parses_json_text() -> None:
    """Parse admin form JSON text into the stored structure."""
    parsed, error = IS_TIERED_PRICING()(
        '{"price_type": "tier", "tiers": [{"qty": 1, "price_excl": 1, "price_incl": 1.21}]}'
    )

    assert error is None
    assert parsed == {"price_type": "tier", "tiers": [{"qty": 1, "price_excl": 1, "price_incl": 1.21}]}


@pytest.mark.parametrize("value", [None, "", "null"])
def test_is_tiered_pricing_accepts_empty_values(value: str | None) -> None:
    """Treat empty input as no tiered pricing."""
    parsed, error = IS_TIERED_PRICING()(value)

    assert error is None
    assert parsed is None


@pytest.mark.parametrize(
    "value",
    [
        [],
        {"tiers": []},
        {"price_type": "tier"},
        {"price_type": "tier", "tiers": {}},
        {"price_type": "tier", "tiers": ["200"]},
        {"price_type": "tier", "tiers": [{"qty": 200, "price_incl": 190.0}]},
        {"price_type": "tier", "tiers": [{"qty": 200, "price_excl": 157.02}]},
        {"price_type": "tier", "tiers": [{"price_excl": 157.02, "price_incl": 190.0}]},
        {"price_type": "tier", "tiers": [{"qty": "200", "price_excl": 157.02, "price_incl": 190.0}]},
        {"price_type": "tier", "tiers": [{"qty": True, "price_excl": 157.02, "price_incl": 190.0}]},
        {"price_type": "tier", "tiers": [{"qty": 200, "price_excl": "157", "price_incl": 190.0}]},
    ],
)
def test_is_tiered_pricing_rejects_wrong_structure(value: object) -> None:
    """Reject well-formed JSON that the catalog presenters cannot render."""
    _, error = IS_TIERED_PRICING(structure_error_message="Invalid structure")(value)

    assert error == "Invalid structure"


def test_is_tiered_pricing_rejects_malformed_json() -> None:
    """Keep rejecting text that is not JSON at all."""
    _, error = IS_TIERED_PRICING(error_message="Invalid JSON")("{not json")

    assert error == "Invalid JSON"
