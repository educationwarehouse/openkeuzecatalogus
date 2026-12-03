"""Regression coverage for admin search results and the search preview."""

import uuid
from collections.abc import Iterator
from pathlib import Path

import bs4
import pytest
from apps.admin.models.search_orgs import PREVIEW_RESULTS_PER_TYPE, SearchTableConfig, global_search_configs
from common.models import db
from common.models.rendering import render_template
from pydal.objects import Row

from shared_code.data_model import SupplierEd

TEMPLATES_PATH = Path(__file__).resolve().parents[1] / "apps" / "admin" / "templates"


@pytest.fixture(
    params=[("School", "parent_board"), ("Vestiging", "parent_school"), ("Vakgroep", "location")],
    ids=["school", "location", "team"],
)
def parent_search_config(
    request: pytest.FixtureRequest, admin_app_request_context: None
) -> tuple[SearchTableConfig, str]:
    """Use each real search configuration whose URL needs a parent relationship."""
    label, parent_key = request.param
    config = next(config for config in global_search_configs() if config.label == label)
    return config, parent_key


@pytest.mark.parametrize("parent_state", ["missing", "null", "present"])
def test_search_templates_preserve_results_with_missing_parents(
    parent_search_config: tuple[SearchTableConfig, str], parent_state: str
) -> None:
    """Both search views retain orphaned results and link healthy results correctly."""
    config, parent_key = parent_search_config
    row = Row(gid="result-gid", name="Regression search result")
    if parent_state == "null":
        row[parent_key] = None
    elif parent_state == "present":
        row[parent_key] = {"gid": "parent-gid"}

    config.rows = [row.as_dict()]
    expected_urls = {
        "School": "/admin/board/parent-gid/schools/select?q=result-gid",
        "Vestiging": "/admin/school/parent-gid/locations/select?q=result-gid",
        "Vakgroep": "/admin/location/parent-gid/teams/select?q=result-gid",
    }

    results_html = render_template(
        "search_results.html",
        templates_path=TEMPLATES_PATH,
        page_results=[],
        results={config.label: config},
        total_results=1,
    )
    preview_html = render_template(
        "search_preview.html",
        templates_path=TEMPLATES_PATH,
        page_results=[],
        results=[(config, row)],
        search_term="Regression",
    )

    results = bs4.BeautifulSoup(results_html, "html5lib")
    preview = bs4.BeautifulSoup(preview_html, "html5lib")
    card = results.select_one(".card")
    preview_item = preview.select_one(".list-group-item")
    assert card is not None
    assert preview_item is not None
    assert "Regression search result" in card.get_text()
    assert "Regression search result" in preview_item.get_text()

    if parent_state == "present":
        result_link = card.select_one("a[href]")
        assert result_link is not None
        assert result_link["href"] == expected_urls[config.label]
        assert preview_item.name == "a"
        assert preview_item["href"] == expected_urls[config.label]
    else:
        assert card.select_one("a[href]") is None
        assert preview_item.name == "div"
        assert not preview_item.has_attr("href")

    assert preview.select_one(".admin-search-preview-more a[href]") is not None


@pytest.fixture()
def supplier_search_config(admin_app_request_context: None) -> Iterator[SearchTableConfig]:
    """Use the real supplier search configuration and roll back suppliers created by the test."""
    try:
        yield next(config for config in global_search_configs() if config.label == "Leverancier")
    finally:
        db.rollback()


def _insert_suppliers(names: list[str]) -> None:
    """Insert transaction-local suppliers with the given names."""
    for name in names:
        SupplierEd.insert(name=name, olid=f"preview-{uuid.uuid4().hex}")


def test_search_preview_leaves_out_weaker_matches(supplier_search_config: SearchTableConfig) -> None:
    """The preview shows only the best match when the other matches are less relevant."""
    token = f"zq{uuid.uuid4().hex[:8]}"
    _insert_suppliers([f"Wings {token}mond", f"{token} College", f"K{token}"])

    rows = supplier_search_config.preview_rows(token)

    assert [row.name for row in rows] == [f"{token} College"]


def test_search_preview_shows_equally_relevant_matches_up_to_the_limit(
    supplier_search_config: SearchTableConfig,
) -> None:
    """Equally relevant matches share the preview, capped at the per-type limit."""
    token = f"zq{uuid.uuid4().hex[:8]}"
    _insert_suppliers([f"{token} Alpha", f"{token} Beta", f"{token} Gamma", f"{token} Delta", f"K{token}"])

    rows = supplier_search_config.preview_rows(token)

    assert len(rows) == PREVIEW_RESULTS_PER_TYPE
    assert {row.name for row in rows} <= {f"{token} Alpha", f"{token} Beta", f"{token} Gamma", f"{token} Delta"}
