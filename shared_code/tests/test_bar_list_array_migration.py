"""Converting bar-encoded pydal list columns to native text arrays."""

import typing as t

import pytest
from pydal.helpers.methods import bar_encode
from typedal import TypeDAL

from shared_code.migrations.migration_support import convert_bar_list_column_to_text_array_v1

# pydal escapes `|` inside values and pads values that start or end with one, so these need real decoding.
ITEM_LISTS = [
    ["Nederlands", "NL taal"],
    [],
    ["a|b", "c"],
    ["eindigt op |"],
    ["| begint ermee"],
    ['Ne{d}erlands, "x"', "Engels "],
    ["O'Neil", "back\\slash", "één"],
]

# School subject aliases have their own test in `test_school_subject_aliases_migration.py`.
CONVERTED_COLUMNS = [
    ("supplier_ed", "email_domains"),
    ("organisation_ed", "email_domains"),
]


@pytest.fixture(params=CONVERTED_COLUMNS, ids=lambda param: ".".join(param))
def legacy_column(request: pytest.FixtureRequest, db_per_file: TypeDAL) -> t.Iterator[tuple[str, str]]:
    """Shadow the source table with a temporary table that still stores the column as bar-encoded text.

    A temporary table comes first in the search path, so the conversion only touches this copy.
    """
    table, column = request.param
    db_per_file.executesql(f"""
        CREATE TEMP TABLE {table} (
            id       serial PRIMARY KEY,
            {column} text NOT NULL DEFAULT '||'::text
        );
    """)
    for items in ITEM_LISTS:
        db_per_file.executesql(
            f"INSERT INTO {table} ({column}) VALUES (%(items)s);",
            placeholders={"items": bar_encode(items)},
        )
    db_per_file.executesql(f"INSERT INTO {table} ({column}) VALUES ('');")
    db_per_file.executesql(f"INSERT INTO {table} DEFAULT VALUES;")

    yield table, column

    db_per_file.rollback()
    db_per_file.executesql(f"DROP TABLE IF EXISTS pg_temp.{table};")
    db_per_file.commit()


def test_conversion_keeps_every_item_including_escaped_pipes(
    db_per_file: TypeDAL, legacy_column: tuple[str, str]
) -> None:
    """Each row's items come back exactly as pydal decoded them, and the default becomes an empty array."""
    table, column = legacy_column

    convert_bar_list_column_to_text_array_v1(db_per_file, table, column)

    converted = [items for (items,) in db_per_file.executesql(f"SELECT {column} FROM {table} ORDER BY id;")]
    default = db_per_file.executesql(
        """
        SELECT column_default
          FROM information_schema.columns
         WHERE table_name = %(table)s
           AND column_name = %(column)s
           AND table_schema LIKE 'pg_temp%%';
        """,
        placeholders={"table": table, "column": column},
    )

    assert converted == [*ITEM_LISTS, [], []]
    assert default == [("'{}'::text[]",)]
