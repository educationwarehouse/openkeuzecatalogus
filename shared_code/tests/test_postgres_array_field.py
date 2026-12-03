"""Native Postgres array fields.

Storage and `contains` are exercised through supplier_participation.edu_v_names; the other
pydal query methods, NULL arrays and integer arrays through a temporary probe table.
"""

import typing as t
import uuid

import pytest
from typedal import TypeDAL, TypedTable
from typedal.fields import TypedField
from typedal.types import Query

from shared_code.data_model import SupplierParticipation
from shared_code.data_model.fields import PostgresArrayDialect, PostgresArrayType, TextArrayField
from shared_code.data_model.mixins.search import basic_search_query


@pytest.fixture()
def participation_gids(db_per_file: TypeDAL) -> t.Iterator[list[str]]:
    """Remove the participation rows a test created."""
    gids: list[str] = []

    yield gids

    if gids:
        SupplierParticipation.where(SupplierParticipation.supplier_gid.belongs(gids)).delete()
    db_per_file.commit()


def insert_participation(gids: list[str], **values: object) -> SupplierParticipation:
    """Insert a participation row for an unrelated supplier gid and register it for cleanup."""
    supplier_gid = str(uuid.uuid4())
    gids.append(supplier_gid)

    return SupplierParticipation.insert(supplier_gid=supplier_gid, **values)


def test_array_type_is_a_native_column_that_py4web_forms_can_render() -> None:
    """The column type is the element type plus `[]`, and pydal and py4web treat the field as a list."""
    array_type = PostgresArrayType("integer")

    assert array_type.native == "integer[]"
    assert array_type.split() == ["text"]
    assert array_type.startswith("list:")
    assert not array_type.startswith("list:string")


def test_values_that_need_quoting_survive_a_round_trip(
    db_per_file: TypeDAL,
    participation_gids: list[str],
) -> None:
    """Quotes, apostrophes, backslashes, separators and non-ASCII text come back unchanged."""
    names = ['Uitgever "A"', "O'Neil", "back\\slash", "a|b", "a, b", "{braces}", "Geïmporteerd"]
    row = insert_participation(participation_gids, edu_v_names=names)
    db_per_file.commit()

    assert SupplierParticipation(row.id).edu_v_names == names


def test_empty_and_omitted_lists_read_back_as_empty(
    db_per_file: TypeDAL,
    participation_gids: list[str],
) -> None:
    """An empty list is stored as an empty array rather than NULL, and an omitted field uses the column default."""
    empty = insert_participation(participation_gids, edu_v_names=[])
    omitted = insert_participation(participation_gids)
    db_per_file.commit()

    assert SupplierParticipation(empty.id).edu_v_names == []
    assert SupplierParticipation(omitted.id).edu_v_names == []


def test_blank_items_are_not_stored(db_per_file: TypeDAL, participation_gids: list[str]) -> None:
    """An empty list-widget input is dropped, as pydal's `|a|b|` lists did, instead of becoming an element."""
    with_blanks = insert_participation(participation_gids, edu_v_names=["Uitgever", "", "  "])
    only_blank = insert_participation(participation_gids, edu_v_names=[""])
    db_per_file.commit()

    assert SupplierParticipation(with_blanks.id).edu_v_names == ["Uitgever"]
    assert SupplierParticipation(only_blank.id).edu_v_names == []


def test_update_replaces_the_array(db_per_file: TypeDAL, participation_gids: list[str]) -> None:
    """Updating through a query writes the new list, including back to empty."""
    row = insert_participation(participation_gids, edu_v_names=["Oud"])

    SupplierParticipation.where(SupplierParticipation.id == row.id).update(edu_v_names=["Nieuw", "Ook nieuw"])
    replaced = SupplierParticipation(row.id).edu_v_names
    SupplierParticipation.where(SupplierParticipation.id == row.id).update(edu_v_names=[])
    emptied = SupplierParticipation(row.id).edu_v_names
    db_per_file.commit()

    assert replaced == ["Nieuw", "Ook nieuw"]
    assert emptied == []


def test_sql_tools_read_the_column_as_a_real_array(db_per_file: TypeDAL, participation_gids: list[str]) -> None:
    """Reporting queries can unnest the column without splitting bar-separated text."""
    row = insert_participation(participation_gids, edu_v_names=["Eerste", "Tweede"])
    db_per_file.commit()

    unnested = db_per_file.executesql(
        "SELECT unnest(edu_v_names) FROM supplier_participation WHERE id = %(id)s ORDER BY 1",
        placeholders={"id": row.id},
    )

    assert [value for (value,) in unnested] == ["Eerste", "Tweede"]


@pytest.fixture()
def eisma_and_boom(db_per_file: TypeDAL, participation_gids: list[str]) -> tuple[int, int]:
    """Two rows whose names overlap as substrings but not as list elements."""
    eisma = insert_participation(participation_gids, edu_v_names=["Eisma Edumedia", "Eisma"])
    boom = insert_participation(participation_gids, edu_v_names=["Boom Uitgevers"])
    db_per_file.commit()

    return eisma.id, boom.id


def matching_ids(query: Query, candidate_ids: t.Iterable[int]) -> set[int]:
    """Return which of the test's rows a list query selects."""
    rows = SupplierParticipation.where(query & SupplierParticipation.id.belongs(candidate_ids))

    return set(rows.column(SupplierParticipation.id))


def test_contains_matches_a_whole_element(eisma_and_boom: tuple[int, int]) -> None:
    """Like a pydal list:string field, `contains` matches one element, not a substring of one."""
    eisma, boom = eisma_and_boom
    names = SupplierParticipation.edu_v_names

    assert matching_ids(names.contains("Eisma Edumedia"), eisma_and_boom) == {eisma}
    assert matching_ids(names.contains("Edumedia"), eisma_and_boom) == set()
    assert matching_ids(names.contains("Boom Uitgevers"), eisma_and_boom) == {boom}


def test_contains_ignores_case_unless_asked(eisma_and_boom: tuple[int, int]) -> None:
    """pydal's `contains` is case-insensitive by default and case-sensitive on request."""
    eisma, _boom = eisma_and_boom
    names = SupplierParticipation.edu_v_names

    assert matching_ids(names.contains("eisma edumedia"), eisma_and_boom) == {eisma}
    assert matching_ids(names.contains("eisma edumedia", case_sensitive=True), eisma_and_boom) == set()


def test_contains_with_a_list_matches_any_or_all(eisma_and_boom: tuple[int, int]) -> None:
    """A list argument matches rows with any of the values, or with all of them when `all=True`."""
    eisma, boom = eisma_and_boom
    names = SupplierParticipation.edu_v_names

    assert matching_ids(names.contains(["Eisma", "Boom Uitgevers"]), eisma_and_boom) == {eisma, boom}
    assert matching_ids(names.contains(["Eisma", "Eisma Edumedia"], all=True), eisma_and_boom) == {eisma}
    assert matching_ids(names.contains(["Eisma", "Boom Uitgevers"], all=True), eisma_and_boom) == set()


def test_equality_compares_the_whole_list(eisma_and_boom: tuple[int, int]) -> None:
    """Comparing with a list selects rows holding exactly that list, in that order."""
    eisma, boom = eisma_and_boom
    names = SupplierParticipation.edu_v_names

    assert matching_ids(names == ["Eisma Edumedia", "Eisma"], eisma_and_boom) == {eisma}
    assert matching_ids(names == ["Eisma", "Eisma Edumedia"], eisma_and_boom) == set()
    assert matching_ids(names != ["Boom Uitgevers"], eisma_and_boom) == {eisma}
    assert matching_ids(names == [], eisma_and_boom) == set()


def test_contains_treats_like_wildcards_as_plain_text(db_per_file: TypeDAL, participation_gids: list[str]) -> None:
    """`%` and `_` in stored or searched names are characters, not LIKE wildcards."""
    row = insert_participation(participation_gids, edu_v_names=["50%_korting"])
    db_per_file.commit()
    names = SupplierParticipation.edu_v_names

    assert matching_ids(names.contains("50%_korting"), [row.id]) == {row.id}
    assert matching_ids(names.contains("50x-korting"), [row.id]) == set()
    assert matching_ids(names.contains("50%"), [row.id]) == set()


def test_shared_databases_use_the_array_dialect(db_per_file: TypeDAL) -> None:
    """`define_tables` installs the array dialect and keeps what TypeDAL attached to the old one."""
    dialect = db_per_file._adapter.dialect

    assert isinstance(dialect, PostgresArrayDialect)
    assert getattr(dialect, "update_returning_supported", False)


class ArrayProbe(TypedTable):
    """Nullable text and integer arrays beside a plain text column, for query-method tests."""

    names = TextArrayField()
    numbers = TypedField(list[int], type=PostgresArrayType("integer"))
    label = TypedField(str)


class ProbeRows(t.TypedDict):
    """Ids of the probe rows, named after their contents."""

    eisma_boom: int
    zwijsen: int
    empty: int
    null: int


@pytest.fixture()
def probe_rows(db_per_file: TypeDAL) -> t.Iterator[ProbeRows]:
    """Fill a temporary table, visible only to this connection, with typical and edge-case arrays."""
    db_per_file.executesql("""
        CREATE TEMP TABLE array_probe (
            id      serial PRIMARY KEY,
            names   text[],
            numbers integer[],
            label   text
        );
    """)
    db_per_file.define(ArrayProbe, rname="array_probe", migrate=False, redefine=True)

    rows = ProbeRows(
        eisma_boom=ArrayProbe.insert(names=["Eisma", "Boom"], numbers=[1, 2], label="Boom").id,
        zwijsen=ArrayProbe.insert(names=["Zwijsen"], numbers=[3], label="x").id,
        empty=ArrayProbe.insert(names=[], numbers=[], label="").id,
        null=0,
    )
    rows["null"] = db_per_file.executesql("INSERT INTO array_probe DEFAULT VALUES RETURNING id;")[0][0]

    yield rows

    db_per_file.rollback()
    db_per_file.executesql("DROP TABLE IF EXISTS array_probe;")
    db_per_file.commit()


def probe_ids(query: Query) -> set[int]:
    """Return the probe rows a query selects."""
    return set(ArrayProbe.where(query).column(ArrayProbe.id))


def test_null_arrays_read_back_empty_and_match_null_checks(probe_rows: ProbeRows) -> None:
    """A NULL column decodes to an empty list but is still distinct from an empty array in queries."""
    names = ArrayProbe.names

    assert ArrayProbe(probe_rows["null"]).names == []
    assert probe_ids(names == None) == {probe_rows["null"]}
    assert probe_ids(names != None) == {
        probe_rows["eisma_boom"],
        probe_rows["zwijsen"],
        probe_rows["empty"],
    }


def test_belongs_compares_whole_lists(probe_rows: ProbeRows) -> None:
    """`belongs` selects rows whose list equals one of the given lists."""
    names = ArrayProbe.names

    assert probe_ids(names.belongs([["Zwijsen"], []])) == {probe_rows["zwijsen"], probe_rows["empty"]}
    assert probe_ids(names.belongs([["Boom", "Eisma"]])) == set()


def test_negated_contains_skips_null_arrays(probe_rows: ProbeRows) -> None:
    """`~contains` selects lists without the value; a NULL array is unknown, so it is not selected either."""
    assert probe_ids(~ArrayProbe.names.contains("Eisma")) == {probe_rows["zwijsen"], probe_rows["empty"]}


def test_contains_empty_value_matches_nothing(probe_rows: ProbeRows) -> None:
    """An empty value or list matches no row, not even an empty array, which holds no elements."""
    names = ArrayProbe.names

    assert probe_ids(names.contains("")) == set()
    assert probe_ids(names.contains([])) == set()


def test_contains_another_column(probe_rows: ProbeRows) -> None:
    """`contains` accepts a field and matches rows whose list holds that row's value."""
    assert probe_ids(ArrayProbe.names.contains(ArrayProbe.label)) == {probe_rows["eisma_boom"]}


def test_like_matches_the_array_text(probe_rows: ProbeRows) -> None:
    """`like` and `ilike` search the array's text form, as they search the `|a|b|` text of a list:string field."""
    names = ArrayProbe.names

    assert probe_ids(names.like("%Eisma%")) == {probe_rows["eisma_boom"]}
    assert probe_ids(names.ilike("%eisma%")) == {probe_rows["eisma_boom"]}
    assert probe_ids(names.like("%eisma%")) == set()


def test_len_counts_elements(db_per_file: TypeDAL, probe_rows: ProbeRows) -> None:
    """`len()` is the number of elements, and NULL for a NULL array."""
    length = ArrayProbe.names.len()

    rows = db_per_file(ArrayProbe.id > 0).select(ArrayProbe.id, length)
    lengths = {row.array_probe.id: row[length] for row in rows}

    assert lengths == {
        probe_rows["eisma_boom"]: 2,
        probe_rows["zwijsen"]: 1,
        probe_rows["empty"]: 0,
        probe_rows["null"]: None,
    }


def test_orderby_sorts_element_by_element(probe_rows: ProbeRows) -> None:
    """Arrays sort by their elements in order, the empty array first and NULL last."""
    ordered = ArrayProbe.where(ArrayProbe.id > 0).select(ArrayProbe.id, orderby=ArrayProbe.names)

    assert ordered.column(ArrayProbe.id) == [
        probe_rows["empty"],
        probe_rows["eisma_boom"],
        probe_rows["zwijsen"],
        probe_rows["null"],
    ]


def test_groupby_and_aggregates_treat_the_list_as_one_value(db_per_file: TypeDAL, probe_rows: ProbeRows) -> None:
    """Rows with equal lists form one group, and `max` returns the greatest whole list."""
    ArrayProbe.insert(names=["Zwijsen"], numbers=[3], label="x")
    count = ArrayProbe.id.count()
    largest = ArrayProbe.names.max()

    groups = db_per_file(ArrayProbe.id > 0).select(ArrayProbe.names, count, groupby=ArrayProbe.names)
    group_sizes = {tuple(row.array_probe.names): row[count] for row in groups}
    maximum = db_per_file(ArrayProbe.id > 0).select(largest).first()

    assert group_sizes[("Zwijsen",)] == 2
    assert group_sizes[("Eisma", "Boom")] == 1
    assert maximum is not None
    assert maximum[largest] == ["Zwijsen"]


def test_integer_arrays_support_the_same_queries(db_per_file: TypeDAL, probe_rows: ProbeRows) -> None:
    """`contains`, equality and `len()` work on integer arrays, with numbers given as int or digit string."""
    numbers = ArrayProbe.numbers
    length = numbers.len()

    row = db_per_file(ArrayProbe.id == probe_rows["eisma_boom"]).select(numbers, length).first()

    assert ArrayProbe(probe_rows["eisma_boom"]).numbers == [1, 2]
    assert probe_ids(numbers.contains(2)) == {probe_rows["eisma_boom"]}
    assert probe_ids(numbers.contains("2")) == {probe_rows["eisma_boom"]}
    assert probe_ids(numbers.contains([1, 3])) == {probe_rows["eisma_boom"], probe_rows["zwijsen"]}
    assert probe_ids(numbers.contains([1, 2], all=True)) == {probe_rows["eisma_boom"]}
    assert probe_ids(numbers == [3]) == {probe_rows["zwijsen"]}
    assert row is not None
    assert row[length] == 2


def test_like_searches_arrays_longer_than_512_characters(probe_rows: ProbeRows) -> None:
    """pydal casts non-text columns to `CHAR(512)` for LIKE, which would hide the end of a long array."""
    row = ArrayProbe.insert(names=["x" * 100] * 6 + ["Laatste"], numbers=[], label="lang")

    assert probe_ids(ArrayProbe.names.like("%Laatste%")) == {row.id}
    assert probe_ids(ArrayProbe.names.ilike("%laatste%")) == {row.id}


def test_grid_search_finds_rows_by_part_of_an_element(probe_rows: ProbeRows) -> None:
    """The admin grid's text search matches array fields partially, as it does `|a|b|` list fields."""
    assert probe_ids(basic_search_query("Zwij", ArrayProbe)) == {probe_rows["zwijsen"]}
    # a NULL row does not contain the excluded term either, so it stays in the results
    assert probe_ids(basic_search_query("-Zwij", ArrayProbe)) == {
        probe_rows["eisma_boom"],
        probe_rows["empty"],
        probe_rows["null"],
    }


def test_form_input_keeps_one_value_as_one_element() -> None:
    """A single posted value is one element, even with spaces or commas, and lists stay as posted."""
    names = SupplierParticipation.edu_v_names

    assert names.validate("Nederlandse taal, NT2") == (["Nederlandse taal, NT2"], None)
    assert names.validate(["Nederlandse taal", "NT2"]) == (["Nederlandse taal", "NT2"], None)
    assert names.validate("") == ([], None)
    assert names.validate(None) == ([], None)
