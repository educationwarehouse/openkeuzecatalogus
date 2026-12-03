"""Browser coverage for outbound links that go through the click-tracking redirect."""

import re
import typing as t
import uuid

import pytest
from playwright.sync_api import Page, expect

from .auth_helpers import _create_verified_user, _login_as_user
from .settings import BASE_URL

SIVON_URL = "https://sivon.nl/over-ons/"


class TrackedLinkProducts(t.TypedDict):
    """Products prepared by the test-only seed endpoint."""

    linked_gid: str
    plain_gid: str


@pytest.fixture
def tracked_link_products(page: Page, clear_auth_session_state: None) -> TrackedLinkProducts:
    """Log in as an admin and prepare one product with external links and one without."""
    email, password = _create_verified_user(page, prefix="browser-links", admin=True)
    _login_as_user(page, email=email, password=password)

    response = page.request.post(f"{BASE_URL}/test_seed_tracked_links")
    assert response.ok, response.text()

    return response.json()


def test_navigation_link_redirects_through_click_tracking(page: Page) -> None:
    """The rendered "Over SIVON" links use one tracked link and redirect to SIVON."""
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(f"{BASE_URL}/faq")

    desktop = page.locator(".okl-navigation__fallback a", has_text="Over SIVON")
    mobile = page.locator(".okl-navigation__drawer a", has_text="Over SIVON")
    expect(desktop).to_have_attribute("href", re.compile(r"^/c/[0-9a-f-]{36}\?from=nav_desktop$"))
    expect(mobile).to_have_attribute("href", re.compile(r"^/c/[0-9a-f-]{36}\?from=nav_mobile$"))
    expect(desktop).to_have_attribute("target", "_blank")

    desktop_href = desktop.get_attribute("href")
    mobile_href = mobile.get_attribute("href")
    assert desktop_href is not None
    assert mobile_href is not None
    assert desktop_href.split("?")[0] == mobile_href.split("?")[0]

    for method in ("GET", "HEAD"):
        response = page.request.fetch(f"{BASE_URL}{desktop_href}", method=method, max_redirects=0)
        assert response.status == 303, method
        assert response.headers["location"] == SIVON_URL, method


def _redirect_target(page: Page, href: str | None) -> str:
    """Follow one tracked href without leaving the app and return where it redirects to."""
    assert href is not None
    response = page.request.get(f"{BASE_URL}{href}", max_redirects=0)
    assert response.status == 303, href

    return response.headers["location"]


def _link_gid(href: str | None) -> str:
    """Return the link gid of a tracked href."""
    assert href is not None
    return href.removeprefix("/c/").split("?")[0]


def test_comparison_gives_every_access_url_its_own_tracked_link(
    page: Page, tracked_link_products: TrackedLinkProducts
) -> None:
    """A list field with two URLs and a text item renders two tracked links, each to its own URL, and the text."""
    linked_gid = tracked_link_products["linked_gid"]
    plain_gid = tracked_link_products["plain_gid"]

    page.goto(f"{BASE_URL}/compare/product/{linked_gid}/{plain_gid}")
    expect(page.locator("main h1")).to_have_text("Vergelijken")

    access_row = page.locator(".comparison-row").filter(
        has=page.locator(".comparison-label", has_text="Specifieke Toegangs-URLs")
    )
    linked_value = access_row.locator(".comparison-value").first
    access_links = linked_value.locator("a.okl-text-action")
    expect(access_links).to_have_count(2)
    for link in access_links.all():
        expect(link).to_have_attribute("href", re.compile(r"^/c/[0-9a-f-]{36}\?from=compare$"))
        expect(link).to_have_attribute("rel", "noopener noreferrer nofollow")
    expect(linked_value.locator("li", has_text="geen link")).to_have_count(1)

    first_href, second_href = (link.get_attribute("href") for link in access_links.all())
    assert _link_gid(first_href) != _link_gid(second_href)
    assert _redirect_target(page, first_href).endswith("/access-a")
    assert _redirect_target(page, second_href).endswith("/access-b")
    expect(access_row.locator(".comparison-value").nth(1).locator("a")).to_have_count(0)

    info_link = (
        page.locator(".comparison-row")
        .filter(has=page.locator(".comparison-label", has_text="Meer Informatie"))
        .locator("a.okl-text-action")
    )
    expect(info_link).to_have_count(1)
    assert _redirect_target(page, info_link.get_attribute("href")).endswith("/info")


def test_detail_button_and_field_list_share_one_tracked_link(
    page: Page, tracked_link_products: TrackedLinkProducts
) -> None:
    """The information button and the field list link one URL with their own placement."""
    page.goto(f"{BASE_URL}/product/{tracked_link_products['linked_gid']}")

    button = page.locator("a.okl-detail-more")
    expect(button).to_contain_text("Meer informatie bij de aanbieder")
    expect(button).to_have_attribute("href", re.compile(r"^/c/[0-9a-f-]{36}\?from=detail_button$"))
    button_href = button.get_attribute("href")
    assert _redirect_target(page, button_href).endswith("/info")

    field_link = page.locator("a[href*='from=detail_fields']", has_text="/info")
    expect(field_link).to_have_count(1)
    assert _link_gid(field_link.get_attribute("href")) == _link_gid(button_href)


def test_robots_txt_keeps_crawlers_off_the_redirect(page: Page) -> None:
    """Crawlers that honour robots.txt stay off tracked links, so their requests are not counted as clicks."""
    response = page.request.get(f"{BASE_URL}/robots.txt")

    assert response.ok
    assert response.headers["content-type"].startswith("text/plain")
    assert "Disallow: /c/" in response.text().splitlines()


def test_unknown_tracked_link_is_not_found(page: Page) -> None:
    """A gid that was never rendered does not redirect anywhere."""
    response = page.request.get(f"{BASE_URL}/c/{uuid.uuid4()}?from=nav_desktop", max_redirects=0)

    assert response.status == 404
