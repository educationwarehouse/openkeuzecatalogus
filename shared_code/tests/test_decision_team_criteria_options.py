"""Decision-team criteria options follow the product catalogue instead of freezing at startup."""

import typing as t
import uuid

import pytest
from pydal.validators import IS_IN_SET, ValidationError
from typedal.fields import TypedField

from shared_code.data_model import DecisionTeam, MethodEd, ProductEd, Supplier
from shared_code.infra.database import DatabaseContext
from shared_code.services.caching import MemoryCacheService


def criteria_validator(field: TypedField[list[str]]) -> IS_IN_SET:
    """Return the `IS_IN_SET` validator that supplies a criteria field's options."""
    requires = field.requires if isinstance(field.requires, list) else [field.requires]
    return next(requirement for requirement in requires if isinstance(requirement, IS_IN_SET))


def criteria_options(field: TypedField[list[str]]) -> set[str]:
    """Resolve a criteria field's options the way forms and widgets do."""
    return {key for key, _ in criteria_validator(field).options(zero=False)}


@pytest.fixture()
def catalogue_product(
    supplier_factory: t.Callable[..., Supplier],
    method_factory: t.Callable[..., MethodEd],
    product_factory: t.Callable[..., ProductEd],
) -> t.Callable[..., ProductEd]:
    """Create a product under a fresh supplier and method."""
    suffix = uuid.uuid4().hex[:8]
    supplier = supplier_factory(name=f"Criteria supplier {suffix}", email_domains=[f"{suffix}.example.test"])
    method = method_factory(supplier_gid=supplier.gid, olid=f"criteria-method-{suffix}", name=f"Method {suffix}")

    def create(**fields: t.Any) -> ProductEd:
        product_suffix = uuid.uuid4().hex[:8]
        return product_factory(
            supplier_gid=supplier.gid,
            method_gid=method.gid,
            olid=f"criteria-product-{product_suffix}",
            name=f"Criteria product {product_suffix}",
            **fields,
        )

    return create


def test_new_product_values_reach_warm_criteria_options(
    db_per_file: DatabaseContext,
    memory_caching: MemoryCacheService,
    catalogue_product: t.Callable[..., ProductEd],
) -> None:
    """A product written after the options were cached shows up without a restart."""
    first_level = f"niveau-{uuid.uuid4().hex[:8]}"
    later_level = f"niveau-{uuid.uuid4().hex[:8]}"
    later_subject = f"vak-{uuid.uuid4().hex[:8]}"

    catalogue_product(levels=[first_level])

    # first call fills the cache, second call must be served from it
    assert first_level in criteria_options(DecisionTeam.levels)
    assert first_level in criteria_options(DecisionTeam.levels)

    catalogue_product(levels=[later_level], subjects=[later_subject])

    assert {first_level, later_level} <= criteria_options(DecisionTeam.levels)
    assert later_subject in criteria_options(DecisionTeam.courses)


def test_removed_products_do_not_contribute_criteria_options(
    db_per_file: DatabaseContext,
    memory_caching: MemoryCacheService,
    catalogue_product: t.Callable[..., ProductEd],
) -> None:
    """Values that only occur on removed products are not offered."""
    removed_level = f"niveau-{uuid.uuid4().hex[:8]}"

    catalogue_product(levels=[removed_level], available="verwijderd")

    assert removed_level not in criteria_options(DecisionTeam.levels)


def test_criteria_validator_accepts_values_added_after_definition(
    db_per_file: DatabaseContext,
    memory_caching: MemoryCacheService,
    catalogue_product: t.Callable[..., ProductEd],
) -> None:
    """Team forms accept a level that only exists since the cache was filled, and still reject unknown ones."""
    known_level = f"niveau-{uuid.uuid4().hex[:8]}"
    later_level = f"niveau-{uuid.uuid4().hex[:8]}"
    validator = criteria_validator(DecisionTeam.levels)

    catalogue_product(levels=[known_level])
    assert validator.validate([known_level]) == [known_level]

    with pytest.raises(ValidationError):
        validator.validate([later_level])

    catalogue_product(levels=[later_level])
    assert validator.validate([later_level]) == [later_level]
