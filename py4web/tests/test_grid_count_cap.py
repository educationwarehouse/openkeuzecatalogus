"""Tests for capped and uncounted paging in the shared grid."""

import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager

import pytest
from common.models.grid_support.grid import GridTranslator
from common.models.grid_support.py4web_grid import Grid
from common.models.grid_support.styles import EddieGridStyle

from shared_code.data_model import Signal

type RequestQuery = Callable[[Mapping[str, str]], AbstractContextManager[None]]


def _insert_signals(amount: int) -> str:
    """Insert signals sharing a unique name and return that name."""
    name = f"grid-count-cap-{uuid.uuid4()}"
    for _ in range(amount):
        Signal.insert(name=name, source="pytest")

    return name


def _grid(name: str, count_cap: int, count_matches: bool = True) -> Grid:
    """Build a two-rows-per-page grid over the signals with the given name."""
    return Grid(
        path="select",
        query=Signal.name == name,
        columns=[Signal.id, Signal.name],
        orderby=Signal.id,
        rows_per_page=2,
        count_cap=count_cap,
        count_matches=count_matches,
        grid_class_style=EddieGridStyle(),
        T=GridTranslator(),
    )


def test_count_above_cap_shows_lower_bound_and_next_link(
    admin_app_request_context: None,
    request_query: RequestQuery,
) -> None:
    """A count above the cap switches to previous/next navigation."""
    name = _insert_signals(5)

    with request_query({"page": "1"}):
        grid = _grid(name, count_cap=3)

    assert grid.count_is_capped
    assert grid.total_number_of_rows == 3
    assert grid.has_next_page
    assert grid.rows is not None
    assert len(grid.rows) == 2

    pager = str(grid._make_table_pager())
    assert "Volgende" in pager
    assert "Vorige" not in pager


def test_capped_middle_page_links_both_ways(
    admin_app_request_context: None,
    request_query: RequestQuery,
) -> None:
    """A page between the first and last capped page offers both directions."""
    name = _insert_signals(5)

    with request_query({"page": "2"}):
        grid = _grid(name, count_cap=3)

    assert grid.current_page_number == 2
    assert grid.page_start == 2
    assert grid.page_end == 4
    assert grid.has_next_page

    pager = str(grid._make_table_pager())
    assert "Vorige" in pager
    assert "Volgende" in pager


def test_capped_page_past_the_end_falls_back_to_first_page(
    admin_app_request_context: None,
    request_query: RequestQuery,
) -> None:
    """Requesting a page beyond the matches returns the first page instead of nothing."""
    name = _insert_signals(5)

    with request_query({"page": "10"}):
        grid = _grid(name, count_cap=3)

    assert grid.current_page_number == 1
    assert grid.page_start == 0
    assert grid.rows is not None
    assert len(grid.rows) == 2


def test_count_below_cap_keeps_numbered_pages(
    admin_app_request_context: None,
    request_query: RequestQuery,
) -> None:
    """Counts under the cap behave like exact counts."""
    name = _insert_signals(3)

    with request_query({"page": "2"}):
        grid = _grid(name, count_cap=10)

    assert not grid.count_is_capped
    assert grid.total_number_of_rows == 3
    assert grid.number_of_pages == 2
    assert not grid.has_next_page
    assert grid.rows is not None
    assert len(grid.rows) == 1


def test_uncounted_grid_derives_next_page_from_extra_row(
    admin_app_request_context: None,
    request_query: RequestQuery,
) -> None:
    """Without a count, the extra fetched row decides whether a next page exists."""
    name = _insert_signals(3)

    with request_query({"page": "1"}):
        first_page = _grid(name, count_cap=1000, count_matches=False)

    assert first_page.has_next_page
    assert first_page.count_is_capped
    assert first_page.total_number_of_rows == 2

    with request_query({"page": "2"}):
        last_page = _grid(name, count_cap=1000, count_matches=False)

    assert not last_page.has_next_page
    assert not last_page.count_is_capped
    assert last_page.total_number_of_rows == 3
    assert last_page.number_of_pages == 2


def test_uncounted_grid_without_matches_has_no_pages(
    admin_app_request_context: None,
    request_query: RequestQuery,
) -> None:
    """An uncounted search without matches reports no pages."""
    with request_query({"page": "1"}):
        grid = _grid(f"grid-count-cap-{uuid.uuid4()}", count_cap=1000, count_matches=False)

    assert grid.number_of_pages == 0
    assert not grid.rows
    assert not grid.has_next_page


@pytest.mark.parametrize("count_cap", [0, -1, True])
def test_invalid_count_cap_is_rejected(admin_app_request_context: None, count_cap: int) -> None:
    """Only positive integers are accepted as a count cap."""
    with pytest.raises(ValueError, match="count_cap"):
        Grid(path="select", query=Signal.id > 0, count_cap=count_cap)
