"""The shared grid accepts already-rendered header elements, as its element type promises."""

import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager

from common.models.grid_support.actions import GridHeaderButton
from common.models.grid_support.grid import GridTranslator
from common.models.grid_support.py4web_grid import Grid
from common.models.grid_support.styles import EddieGridStyle

from shared_code.data_model import Signal

type RequestQuery = Callable[[Mapping[str, str]], AbstractContextManager[None]]


def test_grid_renders_prebuilt_header_buttons(
    admin_app_request_context: None,
    request_query: RequestQuery,
) -> None:
    """Admin product drill-downs (bundle, method, related) pass rendered buttons with their own onclick."""
    name = f"grid-header-{uuid.uuid4()}"
    Signal.insert(name=name, source="pytest")
    button = GridHeaderButton("Wis filter bundelonderdelen: Testbundel", "/admin/products/select")()
    button["_onclick"] = "this.href = this.href;"

    with request_query({}):
        grid = Grid(
            path="select",
            query=Signal.name == name,
            columns=[Signal.id, Signal.name],
            header_elements=[button],
            grid_class_style=EddieGridStyle(),
            T=GridTranslator(),
        )
        html = str(grid.render())

    assert "Wis filter bundelonderdelen: Testbundel" in html
    assert "this.href = this.href;" in html
