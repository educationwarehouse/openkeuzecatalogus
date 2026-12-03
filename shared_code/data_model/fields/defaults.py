"""Shared default factories for mutable field values.

pyDAL treats a class passed as ``default`` as a value rather than a factory, so ``default=dict`` triggers a
warning and gets wrapped in a new lambda per field. These named factories give every field a fresh container.
List fields use `shared_code.util.lists.new_list`.
"""


def empty_dict[K, V]() -> dict[K, V]:
    """Return a new empty dict for an object field default."""
    return {}


__all__ = ["empty_dict"]
