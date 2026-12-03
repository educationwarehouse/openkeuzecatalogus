"""Tracked hrefs rendered for catalogue data and site links."""

import uuid
from urllib.parse import parse_qs, urlsplit

from apps._default.models.catalog_presentation import detail_links, display_catalog_value
from common.constants import SITE_LINKS
from common.models.link_tracking import catalog_link_hrefs, site_link_href_factory, tracked_href

from shared_code.data_model import TrackedLink


def _link_gid(href: str) -> str:
    """Return the link gid from a `/c/<gid>` href."""
    path = urlsplit(href).path
    assert path.startswith("/c/"), href
    return path.removeprefix("/c/")


def _placement(href: str) -> str:
    """Return the `from` value of a tracked href."""
    return parse_qs(urlsplit(href).query)["from"][0]


def test_tracked_href_points_at_the_redirect_route(default_app_request_context: None) -> None:
    """The click route carries the link gid in the path and the placement in `from`."""
    link_gid = str(uuid.uuid4())

    href = tracked_href(link_gid, "compare")

    assert _link_gid(href) == link_gid
    assert _placement(href) == "compare"


def test_catalog_hrefs_track_urls_and_list_items(default_app_request_context: None) -> None:
    """Field values and URLs in list values both get a tracked href; other text stays as it is."""
    record_gid = str(uuid.uuid4())
    hrefs = catalog_link_hrefs(
        "product",
        "detail_fields",
        [
            (record_gid, "sample_copies_link", "https://example.test/sample"),
            (record_gid, "specific_access_urls", ["https://example.test/a", "geen link"]),
            (record_gid, "description", "Geen link"),
        ],
    )

    sample_href = hrefs.href(record_gid, "sample_copies_link", "https://example.test/sample")
    list_html = str(
        display_catalog_value(
            ["https://example.test/a", "geen link"],
            link_href=hrefs.for_field(record_gid, "specific_access_urls"),
        )
    )

    assert _placement(sample_href) == "detail_fields"
    link = TrackedLink.where(TrackedLink.gid == _link_gid(sample_href)).first()
    assert link is not None
    assert (link.entity_gid, link.field_name, link.url) == (
        record_gid,
        "sample_copies_link",
        "https://example.test/sample",
    )

    assert 'href="/c/' in list_html
    assert "geen link" in list_html
    assert hrefs.href(record_gid, "description", "Geen link") == "Geen link"


def test_detail_links_track_the_field_the_button_falls_back_to(default_app_request_context: None) -> None:
    """Without `more_information`, the button links the preview and remembers that field."""
    item = {"gid": str(uuid.uuid4()), "preview_digital_environment": "https://example.test/preview"}
    supplier = {"gid": str(uuid.uuid4()), "logo_url": "https://example.test/logo.png"}

    links = detail_links(item, "method", supplier)
    more_info = links["more_info"]

    assert more_info is not None
    assert more_info["field_name"] == "preview_digital_environment"
    assert more_info["href"] is not None
    assert _placement(more_info["href"]) == "detail_button"

    link = TrackedLink.where(TrackedLink.gid == _link_gid(more_info["href"])).first()
    assert link is not None
    assert link.field_name == "preview_digital_environment"

    # the button and the field list share the link; only the placement differs
    field_href = links["item_fields"].href(item["gid"], "preview_digital_environment", "https://example.test/preview")
    assert _link_gid(field_href) == _link_gid(more_info["href"])
    assert _placement(field_href) == "detail_fields"

    supplier_href = links["supplier_fields"].href(supplier["gid"], "logo_url", "https://example.test/logo.png")
    supplier_link = TrackedLink.where(TrackedLink.gid == _link_gid(supplier_href)).first()
    assert supplier_link is not None
    assert supplier_link.entity_kind == "supplier"


def test_detail_button_keeps_text_without_a_link(default_app_request_context: None) -> None:
    """Text in `more_information` is shown as text and gets no tracked link."""
    item = {
        "gid": str(uuid.uuid4()),
        "more_information": "Neem contact op met de aanbieder",
        "demo_environment_link": "https://example.test/demo",
    }
    supplier = {"gid": str(uuid.uuid4())}

    assert detail_links(item, "product", supplier)["more_info"] == {
        "field_name": "more_information",
        "value": "Neem contact op met de aanbieder",
        "href": None,
    }
    assert detail_links({"gid": item["gid"]}, "product", supplier)["more_info"] is None


def test_site_links_share_one_link_across_placements(default_app_request_context: None) -> None:
    """The desktop and mobile navigation use one link and differ only in placement."""
    site_link_href = site_link_href_factory()

    desktop = site_link_href("nav.over_sivon", "nav_desktop")
    mobile = site_link_href("nav.over_sivon", "nav_mobile")

    assert _link_gid(desktop) == _link_gid(mobile)
    assert (_placement(desktop), _placement(mobile)) == ("nav_desktop", "nav_mobile")

    link = TrackedLink.where(TrackedLink.gid == _link_gid(desktop)).first()
    assert link is not None
    assert (link.name, link.url) == ("nav.over_sivon", SITE_LINKS["nav.over_sivon"])
