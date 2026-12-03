"""Native Postgres array fields, such as text[]."""

import typing as t

from pydal import SQLCustomType
from pydal.dialects.postgre import PostgreDialectJSON
from pydal.objects import Expression
from pydal.validators import IS_LIST_OF_INTS, Validator
from typedal import TypeDAL
from typedal.fields import TypedField
from typedal.types import FieldSettings

from shared_code.data_model.validators.is_list_of_items import IS_LIST_OF_ITEMS

# pydal stores a falsy encoded value as NULL, so an empty list is sent as the empty array literal.
EMPTY_ARRAY_LITERAL = "{}"


class ArrayElement(t.NamedTuple):
    """How pydal quotes and validates the elements of one array type."""

    pydal_type: str
    validator: type[Validator]


ARRAY_ELEMENTS = {
    "text": ArrayElement("string", IS_LIST_OF_ITEMS),
    "varchar": ArrayElement("string", IS_LIST_OF_ITEMS),
    "integer": ArrayElement("integer", IS_LIST_OF_INTS),
    "bigint": ArrayElement("bigint", IS_LIST_OF_INTS),
}


class PostgresArrayType(SQLCustomType):
    """A native `<element>[]` column holding a Python list.

    The pydal type stays "text" because pydal only passes text values through the
    connection's adapter, and psycopg2 turns a list into a properly quoted `ARRAY[...]`.
    psycopg2 also returns array columns as Python lists, so reading needs no parsing.
    """

    def __init__(self, element_type: str) -> None:
        """Map list values onto a `<element_type>[]` column, for example `text` or `integer`."""
        if element_type not in ARRAY_ELEMENTS:
            raise ValueError(f"Unsupported array element type: {element_type}")

        super().__init__(type="text", native=f"{element_type}[]", encoder=self.encode, decoder=self.decode)
        self.element_pydal_type = ARRAY_ELEMENTS[element_type].pydal_type
        self.list_validator = ARRAY_ELEMENTS[element_type].validator

    @staticmethod
    def encode(values: t.Iterable[object] | None) -> list[object] | str:
        """Pass the list on for psycopg2 to adapt, dropping blank items like pydal's `|a|b|` lists do.

        A list widget submits an empty input as "", which would otherwise be stored as a real element.
        """
        items = [value for value in values or () if value is not None and str(value).strip()]

        return items or EMPTY_ARRAY_LITERAL

    @staticmethod
    def decode(value: list[object] | None) -> list[object]:
        """Read NULL as an empty list."""
        return list(value or ())

    def startswith(self, text: str | None = None) -> bool:
        """Report a `list:` type, so pydal allows `contains()` and py4web forms render a list widget."""
        return text is not None and f"list:{self.element_pydal_type}".startswith(text)

    def split(self, on: str | None = None) -> list[str]:
        """Split the type name, because py4web forms call `field.type.split()`."""
        return str(self).split(on)


class PostgresArrayDialect(PostgreDialectJSON):
    """pydal's psycopg2 Postgres dialect, with `contains()`, `like()` and `len()` working on native array fields.

    pydal's own array dialect only comes with the `postgres2` adapters, which would also
    read every existing `|a|b|` list column as an array. This one only changes array fields.
    """

    def contains(
        self,
        first: Expression,
        second: object,
        case_sensitive: bool = True,
        query_env: dict[str, t.Any] | None = None,
    ) -> str:
        """Match one whole element, ignoring case for text unless `case_sensitive` is set."""
        query_env = query_env or {}
        array_type = first.type
        if not isinstance(array_type, PostgresArrayType):
            return super().contains(first, second, case_sensitive=case_sensitive, query_env=query_env)

        column = self.expand(first, query_env=query_env)
        value = self.expand(second, array_type.element_pydal_type, query_env=query_env)

        if case_sensitive or array_type.element_pydal_type != "string":
            return f"({value} = ANY({column}))"
        else:
            # Lowercase the array through its text form; `ILIKE ANY` would treat % and _ in elements as wildcards.
            return f"(lower({value}) = ANY(lower({column}::text)::text[]))"

    def like(
        self,
        first: Expression,
        second: object,
        escape: str | None = None,
        query_env: dict[str, t.Any] | None = None,
    ) -> str:
        """Match an array field's text form; pydal would cast it to `CHAR(512)` and cut long arrays off."""
        if isinstance(getattr(first, "type", None), PostgresArrayType):
            first = first.cast("text")

        return super().like(first, second, escape=escape, query_env=query_env or {})

    def ilike(
        self,
        first: Expression,
        second: object,
        escape: str | None = None,
        query_env: dict[str, t.Any] | None = None,
    ) -> str:
        """Match an array field's text form case-insensitively, without pydal's `CHAR(512)` cast."""
        if isinstance(getattr(first, "type", None), PostgresArrayType):
            first = first.cast("text")

        return super().ilike(first, second, escape=escape, query_env=query_env or {})

    def length(self, val: Expression, query_env: dict[str, t.Any] | None = None) -> str:
        """Count the elements of an array field; `LENGTH()` only exists for strings."""
        query_env = query_env or {}
        if not isinstance(getattr(val, "type", None), PostgresArrayType):
            return super().length(val, query_env=query_env)

        # `array_length(column, 1)` would return NULL for an empty array instead of 0.
        return f"cardinality({self.expand(val, query_env=query_env)})"


def install_postgres_array_dialect(db: TypeDAL) -> None:
    """Let queries on this database's array fields use `contains()` and `len()`.

    The psycopg2 adapter picks its dialect itself rather than through pydal's dialect
    registry. TypeDAL and pydal also attach per-database state to that dialect object
    (TypeDAL's update and upsert extensions, pydal's expression helpers), so the object is
    kept and only its class is switched; the subclass adds a method and no state.
    """
    dialect = db._adapter.dialect
    if isinstance(dialect, PostgresArrayDialect):
        return

    assert type(dialect) is PostgreDialectJSON, (
        f"Array fields extend pydal's psycopg2 Postgres dialect, but this database uses {type(dialect)}"
    )
    dialect.__class__ = PostgresArrayDialect


# noinspection PyPep8Naming
def TextArrayField(**kw: t.Unpack[FieldSettings]) -> TypedField[list[str]]:
    """Database type is text[], Python type is list[str].

    Unlike `TypedField(list[str])`, which pydal stores as `|a|b|` text, the column is a
    native array that SQL tools such as Superset can read without splitting strings.
    """
    array_type = PostgresArrayType("text")
    # pydal only picks default validators for its own types. Without this one, a single form value stays a string.
    settings: FieldSettings = {"type": array_type, "requires": array_type.list_validator()} | kw

    return TypedField(list[str], **settings)
