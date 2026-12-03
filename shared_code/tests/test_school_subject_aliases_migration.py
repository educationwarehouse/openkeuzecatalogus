"""Converting bar-encoded school subject aliases to a native text array."""

import typing as t

import pytest
from pydal.helpers.methods import bar_encode
from typedal import TypeDAL

from shared_code.migrations.migration_support import convert_bar_list_column_to_text_array_v1

# pydal escapes `|` inside values and pads values that start or end with one, so these need real decoding.
ALIAS_LISTS = [
    ["Nederlands", "NL taal"],
    [],
    ["a|b", "c"],
    ["eindigt op |"],
    ["| begint ermee"],
    ['Ne{d}erlands, "x"', "Engels "],
    ["O'Neil", "back\\slash", "één"],
]


@pytest.fixture()
def legacy_aliases(db_per_file: TypeDAL) -> t.Iterator[None]:
    """Shadow school_subject_ed with a temporary table that still stores aliases as bar-encoded text.

    A temporary table comes first in the search path, so the conversion only touches this copy.
    """
    db_per_file.executesql("""
        CREATE TEMP TABLE school_subject_ed (
            id      serial PRIMARY KEY,
            aliases text NOT NULL DEFAULT '||'::text
        );
    """)
    for aliases in ALIAS_LISTS:
        db_per_file.executesql(
            "INSERT INTO school_subject_ed (aliases) VALUES (%(aliases)s);",
            placeholders={"aliases": bar_encode(aliases)},
        )
    db_per_file.executesql("INSERT INTO school_subject_ed DEFAULT VALUES;")

    yield

    db_per_file.rollback()
    db_per_file.executesql("DROP TABLE IF EXISTS pg_temp.school_subject_ed;")
    db_per_file.commit()


def test_conversion_keeps_every_alias_including_escaped_pipes(db_per_file: TypeDAL, legacy_aliases: None) -> None:
    """Each row's aliases come back exactly as pydal decoded them, and the default becomes an empty array."""
    convert_bar_list_column_to_text_array_v1(db_per_file, "school_subject_ed", "aliases")

    converted = [aliases for (aliases,) in db_per_file.executesql("SELECT aliases FROM school_subject_ed ORDER BY id;")]
    default = db_per_file.executesql("""
        SELECT column_default
          FROM information_schema.columns
         WHERE table_name = 'school_subject_ed'
           AND column_name = 'aliases'
           AND table_schema LIKE 'pg_temp%';
    """)

    assert converted == [*ALIAS_LISTS, []]
    assert default == [("'{}'::text[]",)]
