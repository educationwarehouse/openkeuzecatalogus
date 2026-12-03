"""Helpers for deriving choices from bar-encoded list fields."""

import typing as t

from typedal.fields import TypedField
from typedal.types import Query

if t.TYPE_CHECKING:
    from shared_code.infra.database import DatabaseContext

# Bounds staleness when an invalidation fires before the write it reacts to has committed.
LIST_VALUES_TTL = 300


def possible_list_values(field: TypedField[list[str]], where: str | Query = "") -> set[str]:
    """Return the distinct non-empty values stored in a list field."""
    db = field._db
    table_name = field.table._rname
    column_name = field._rname

    assert db and table_name and column_name, "can't continue without db/field names"

    and_where = f"AND {where}" if where else ""

    query = f"""
    SELECT DISTINCT TRIM(BOTH '|' FROM value)
    FROM {table_name},
    LATERAL unnest(string_to_array({column_name}, '|')) AS value
    WHERE value <> ''
    {and_where}
    ;
    """  # noqa: S608 - `where` is in our control

    return {_[0] for _ in db.executesql(query)}


def cached_list_values(db: DatabaseContext, field: TypedField[list[str]], where: str | Query = "") -> set[str]:
    """Return `possible_list_values`, cached until the field's table changes.

    Meant to be bound with `functools.partial` as a lazy `IS_IN_SET` set, so the
    options follow the data instead of freezing when the tables are defined.
    `db.caching` is read per call, so swapping the cache service keeps working.
    """
    # imported here: the services package imports the data model
    from shared_code.services.caching import TableDep

    table_name = str(field.table)

    with db.caching(
        "possible_list_values", table_name, field.name, str(where), scope=None, ttl=LIST_VALUES_TTL
    ) as cache:
        if cache.valid:
            return t.cast(set[str], cache.value)

        # `executesql` bypasses the dependency recorder, so declare the table by hand
        cache.update_deps(TableDep(table_name))
        return cache.set(possible_list_values(field, where=where))


__all__ = ["cached_list_values", "possible_list_values"]
