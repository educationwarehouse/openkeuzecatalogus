"""List validation for forms that post one input per list item."""

import typing as t

from pydal.validators import IS_LIST_OF_STRINGS


# noinspection PyPep8Naming
class IS_LIST_OF_ITEMS(IS_LIST_OF_STRINGS):
    """Like pydal's `IS_LIST_OF_STRINGS`, but a single posted value is one item.

    py4web's `Form` turns a one-item list into a plain string, and `IS_LIST_OF_STRINGS`
    splits a string on spaces, commas and semicolons, so one alias such as
    "Nederlandse taal" would be saved as two. List widgets post every item separately.
    """

    def validate(self, value: t.Any, record_id: int | None = None) -> list[str]:
        """Wrap a single value in a list and leave lists as they are."""
        if isinstance(value, str) and value:
            value = [value]

        return super().validate(value, record_id)
