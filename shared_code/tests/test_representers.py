"""Tests for data-model representer helpers."""

import datetime as dt
from decimal import Decimal

import pytest
import pytz

from shared_code.data_model.constants import DELIVERY_TYPE_LABELS, ProductTieredPricing
from shared_code.data_model.representers.dates import dutch_date
from shared_code.data_model.representers.lists import comma_separated
from shared_code.data_model.representers.numbers import dutch_currency
from shared_code.data_model.representers.products import delivery_types, group_delivery_types, tiered_pricing
from shared_code.data_model.tables.shared_product import physical_digital_mix_nederlands
from shared_code.modules.scrapers.eduv.generated import catalogue_v1_1_0, catalogue_v2_0_0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "€\u00a00,00"),
        (Decimal("1234.56"), "€\u00a01.234,56"),
        ("-1234.56", "€\u00a0-1.234,56"),
        ("Op aanvraag", "Op aanvraag"),
        ("NaN", "NaN"),
    ],
)
def test_dutch_currency_uses_dutch_locale(value: int | Decimal | str, expected: str) -> None:
    """Currency formatting handles grouping, negative values and non-price text."""
    assert dutch_currency(value) == expected


def test_dutch_date_returns_empty_string_for_none() -> None:
    """Return an empty string when no date value is provided."""
    assert dutch_date(None) == ""


def test_dutch_date_returns_original_string_for_non_date_input() -> None:
    """Return string inputs unchanged."""
    assert dutch_date("already formatted") == "already formatted"


def test_dutch_date_formats_date_without_time() -> None:
    """Format plain dates using the default Dutch format."""
    date_value = dt.date(2026, 1, 2)
    assert dutch_date(date_value) == "02-01-2026"


def test_dutch_date_converts_naive_datetime_from_utc_to_target_timezone() -> None:
    """Convert naive datetimes from UTC into the target timezone."""
    value = dt.datetime(2026, 1, 2, 12, 0, 0)
    timezone = pytz.timezone("Europe/Amsterdam")
    assert dutch_date(value, timezone=timezone) == "02-01-2026 13:00:00"


def test_dutch_date_converts_aware_datetime_instead_of_relabelling_it() -> None:
    """An aware non-UTC datetime keeps its moment in time instead of being read as UTC."""
    value = dt.datetime(2026, 1, 2, 12, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    assert dutch_date(value) == "02-01-2026 18:00:00"


def test_dutch_date_defaults_to_dutch_summer_time() -> None:
    """Without an explicit timezone, UTC values are shown in Dutch time, including summer time."""
    assert dutch_date(dt.datetime(2026, 7, 1, 22, 30, 0)) == "02-07-2026 00:30:00"


def test_dutch_date_uses_custom_format() -> None:
    """Apply a custom output format when provided."""
    value = dt.datetime(2026, 6, 1, 12, 34, 56)
    timezone = pytz.timezone("Europe/Amsterdam")
    assert dutch_date(value, timezone=timezone, str_format="%Y/%m/%d %H:%M") == "2026/06/01 14:34"


def test_comma_separated_with_list() -> None:
    """Join list values with commas."""
    assert comma_separated(["a", "b", "c"], None) == "a, b, c"


def test_comma_separated_with_json_string_list() -> None:
    """Parse and join JSON-array strings."""
    assert comma_separated('["x", "y"]', None) == "x, y"


def test_comma_separated_with_invalid_json_string_returns_empty() -> None:
    """Return empty output for invalid JSON strings."""
    assert comma_separated("not-json", None) == ""


def test_comma_separated_with_empty_values_returns_empty() -> None:
    """Return empty output for empty inputs."""
    assert comma_separated([], None) == ""
    assert comma_separated("", None) == ""


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["school-all"], "Hele school"),
        (["customer-activationcode"], "Leerling koopt zelf (activatiecode)"),
        (["school-all", "school-studies"], "Via school: Hele school, Per opleiding of leerjaar"),
        (
            ["customer-student", "school-subjects", "school-groups"],
            "Via school: Per vak, Per klas of groep; Particulier: Leerling koopt zelf",
        ),
        (["school-all", "school-all"], "Hele school"),
        (["school-admin", "future-code"], "Via school: School Admin; Overig: future-code"),
        ([], "Niet opgegeven"),
        (None, "Niet opgegeven"),
    ],
)
def test_delivery_types_groups_short_labels_per_channel(value: list[str] | None, expected: str) -> None:
    """Show supplied delivery types as short Dutch labels, grouped per ordering channel when there are several."""
    assert delivery_types(value, None) == expected


def test_group_delivery_types_keeps_supplied_order_within_channel() -> None:
    """Order channels as school before private, keep the supplied order inside a channel and drop duplicates."""
    groups = group_delivery_types(["customer-student", "school-students", "school-all", "school-students"])

    assert groups == [
        {"label": "Via school", "codes": ["school-students", "school-all"]},
        {"label": "Particulier", "codes": ["customer-student"]},
    ]


def test_every_edu_v_delivery_type_has_a_label() -> None:
    """Map every delivery type of the generated Edu-V schemas, so no raw codes reach the catalogue."""
    edu_v_codes = {entry.value for entry in catalogue_v1_1_0.DeliveryType} | {
        entry.value for entry in catalogue_v2_0_0.DeliveryType
    }

    assert edu_v_codes <= DELIVERY_TYPE_LABELS.keys()


@pytest.mark.parametrize(
    ("value", "expected"),
    [("digital", "Digitaal"), ("physical", "Folio"), ("mix", "Mix"), ("other", "Onbekend")],
)
def test_physical_digital_mix_shows_product_type(value: str, expected: str) -> None:
    """Show the Edu-V `type` as Digitaal, Folio or Mix."""
    assert physical_digital_mix_nederlands(value) == expected


def test_tiered_pricing_renders_school_size_tiers_as_lines() -> None:
    """School-size tiers render their student threshold with both VAT amounts."""
    value: ProductTieredPricing = {
        "price_type": "schoolSize",
        "tiers": [
            {"qty": 200, "price_excl": 157.02, "price_incl": 190.0},
            {"qty": 400, "price_excl": None, "price_incl": 290.0},
        ],
    }

    assert tiered_pricing(value, None) == (
        "Staffelprijzen naar schoolgrootte:\n"
        "Vanaf 200 leerlingen: €\u00a0157,02 excl. btw / €\u00a0190,00 incl. btw\n"
        "Vanaf 400 leerlingen: onbekend / €\u00a0290,00 incl. btw"
    )


def test_tiered_pricing_uses_copies_for_order_tiers_and_is_empty_without_tiers() -> None:
    """Order tiers count copies; products without tiers render nothing."""
    value: ProductTieredPricing = {
        "price_type": "tier",
        "tiers": [{"qty": 10, "price_excl": 27.5, "price_incl": 29.15}],
    }

    assert tiered_pricing(value, None) == (
        "Staffelprijzen per besteld aantal:\nVanaf 10 exemplaren: €\u00a027,50 excl. btw / €\u00a029,15 incl. btw"
    )
    assert tiered_pricing(None, None) == ""
    assert tiered_pricing({"price_type": "tier", "tiers": []}, None) == ""
