"""Database-backed tests for outbound link click tracking."""

import typing as t
import uuid

import pytest
from typedal import TypeDAL

from shared_code.data_model import MethodEd, ProductEd, Supplier, TrackedLink, TrackedLinkClick
from shared_code.modules.auth import AuthAdapter
from shared_code.modules.link_tracking import CatalogLinkTarget, LinkTracking

NO_SITE_LINKS: dict[str, str] = {}


@pytest.fixture()
def link_tracking(db_per_file: TypeDAL) -> LinkTracking:
    """Use the tracking domain against the migrated database."""
    return LinkTracking.with_injected(db=db_per_file, auth_adapter=AuthAdapter.for_service("link-tracking"))


class PublicRecords(t.NamedTuple):
    """A public product with its method and supplier, which redirects only follow for shown URLs."""

    supplier: Supplier
    method: MethodEd
    product: ProductEd


@pytest.fixture()
def public_records(
    migrated_db_per_file: None,
    supplier_factory: t.Callable[..., Supplier],
    method_factory: t.Callable[..., MethodEd],
    product_factory: t.Callable[..., ProductEd],
) -> PublicRecords:
    """Create one public product whose `more_information` holds a link."""
    assert migrated_db_per_file is None

    key = uuid.uuid4().hex
    supplier = supplier_factory(name=f"Links {key}", email_domains=[f"links-{key}.example.test"], allow_existing=False)
    method = method_factory(supplier_gid=supplier.gid, olid=f"links-method-{key}", name="Links Method")
    product = product_factory(
        supplier_gid=supplier.gid,
        method_gid=method.gid,
        olid=f"links-product-{key}",
        name="Links Product",
        more_information="https://example.test/info",
    )

    return PublicRecords(supplier, method, product)


def _target(field_name: str = "more_information", url: str = "https://example.test/info") -> CatalogLinkTarget:
    """Build a catalogue target for a record that no other test uses."""
    return CatalogLinkTarget("product", str(uuid.uuid4()), field_name, url)


def _shown_link(
    link_tracking: LinkTracking,
    db: TypeDAL,
    row: ProductEd | MethodEd | Supplier,
    field_name: str = "more_information",
    url: str = "https://example.test/info",
) -> str:
    """Put a URL in a public record field and return the link gid its page would render."""
    row.update_record(**{field_name: url})
    db.commit()

    if isinstance(row, MethodEd):
        entity_kind = "method"
    elif isinstance(row, ProductEd):
        entity_kind = "product"
    else:
        entity_kind = "supplier"

    target = CatalogLinkTarget(entity_kind, row.gid, field_name, url)
    return link_tracking.catalog_link_gids([target])[target]


def _clicks(link_gid: str) -> list[TrackedLinkClick]:
    """Load the stored clicks for one link in insertion order."""
    return list(TrackedLinkClick.where(TrackedLinkClick.link_gid == link_gid).orderby(TrackedLinkClick.id).collect())


def test_catalog_link_gets_one_stable_gid(link_tracking: LinkTracking) -> None:
    """Rendering the same record field twice reuses the link instead of creating another."""
    target = _target()

    first = link_tracking.catalog_link_gids([target])
    second = link_tracking.catalog_link_gids([target])

    assert first == second
    assert set(first) == {target}
    assert str(uuid.UUID(first[target])) == first[target]

    link = TrackedLink.where(TrackedLink.gid == first[target]).first()
    assert link is not None
    assert (link.entity_kind, link.entity_gid, link.field_name, link.url, link.name) == (
        "product",
        target.entity_gid,
        "more_information",
        "https://example.test/info",
        None,
    )
    assert link.created_at is not None


def test_changed_url_gets_a_new_link_and_the_old_one_stops_redirecting(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """The old link stops redirecting once its URL is replaced; its earlier clicks keep their URL."""
    product = public_records.product

    old_gid = _shown_link(link_tracking, db_per_file, product, url="https://example.test/old")
    assert link_tracking.record_click(old_gid, "detail_fields", NO_SITE_LINKS) == "https://example.test/old"

    new_gid = _shown_link(link_tracking, db_per_file, product, url="https://example.test/new")

    assert old_gid != new_gid
    assert link_tracking.record_click(old_gid, "detail_fields", NO_SITE_LINKS) is None
    assert link_tracking.destination(old_gid, NO_SITE_LINKS) is None
    assert link_tracking.record_click(new_gid, "detail_fields", NO_SITE_LINKS) == "https://example.test/new"
    assert len(_clicks(old_gid)) == 1


def test_link_stops_redirecting_when_the_record_is_no_longer_public(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """A record taken out of the public catalogue no longer sends visitors to its URLs."""
    product = public_records.product
    link_gid = _shown_link(link_tracking, db_per_file, product)

    product.update_record(available="verwijderd")
    db_per_file.commit()

    assert link_tracking.record_click(link_gid, "detail_button", NO_SITE_LINKS) is None
    assert link_tracking.destination(link_gid, NO_SITE_LINKS) is None
    assert _clicks(link_gid) == []


def test_link_to_a_record_that_does_not_exist_is_not_redirected(link_tracking: LinkTracking) -> None:
    """A link whose record does not exist does not redirect."""
    target = _target()
    link_gid = link_tracking.catalog_link_gids([target])[target]

    assert link_tracking.record_click(link_gid, "detail_fields", NO_SITE_LINKS) is None
    assert _clicks(link_gid) == []


def test_each_url_of_a_list_field_redirects_while_shown(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """Each URL in a list field redirects."""
    product = public_records.product
    product.update_record(specific_access_urls=["https://example.test/a", "geen link", "https://example.test/b"])
    db_per_file.commit()

    targets = [
        CatalogLinkTarget("product", product.gid, "specific_access_urls", url)
        for url in ("https://example.test/a", "https://example.test/b")
    ]
    gids = link_tracking.catalog_link_gids(targets)

    assert [link_tracking.destination(gids[target], NO_SITE_LINKS) for target in targets] == [
        "https://example.test/a",
        "https://example.test/b",
    ]


def test_supplier_link_redirects_while_the_supplier_has_public_items(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """A supplier link redirects only while the supplier has a public product or method."""
    link_gid = _shown_link(
        link_tracking, db_per_file, public_records.supplier, field_name="logo_url", url="https://example.test/logo"
    )

    assert link_tracking.destination(link_gid, NO_SITE_LINKS) == "https://example.test/logo"

    public_records.product.update_record(available="verwijderd")
    public_records.method.update_record(available="verwijderd")
    db_per_file.commit()

    assert link_tracking.destination(link_gid, NO_SITE_LINKS) is None


def test_same_url_in_other_fields_or_records_gets_separate_links(link_tracking: LinkTracking) -> None:
    """A link belongs to one field of one record, so statistics can be split per field."""
    target = _target(field_name="sample_copies_link")
    other_field = CatalogLinkTarget(target.entity_kind, target.entity_gid, "demo_environment_link", target.url)
    other_record = _target(field_name="sample_copies_link")

    gids = link_tracking.catalog_link_gids([target, other_field, other_record])

    assert len(set(gids.values())) == 3


@pytest.mark.parametrize(
    "target",
    [
        CatalogLinkTarget("product", str(uuid.uuid4()), "more_information", "Bel de aanbieder"),
        CatalogLinkTarget("product", str(uuid.uuid4()), "more_information", "javascript:alert(1)"),
        CatalogLinkTarget("product", str(uuid.uuid4()), "more_information", " https://example.test/padded"),
        CatalogLinkTarget("product", "not-a-gid", "more_information", "https://example.test/untracked-bad-gid"),
        CatalogLinkTarget("product", str(uuid.uuid4()), "", "https://example.test/untracked-no-field"),
        CatalogLinkTarget(
            t.cast(t.Any, "organisation"), str(uuid.uuid4()), "website", "https://example.test/untracked-organisation"
        ),
        # a header-breaking line break, and a represented list holding several URLs
        CatalogLinkTarget("product", str(uuid.uuid4()), "more_information", "https://example.test/a\r\nX-Evil: 1"),
        CatalogLinkTarget(
            "product", str(uuid.uuid4()), "specific_access_urls", "https://example.test/a, https://example.test/b"
        ),
    ],
)
def test_untrackable_targets_are_left_out(link_tracking: LinkTracking, target: CatalogLinkTarget) -> None:
    """Values that are not a record's absolute HTTP(S) URL render without tracking."""
    assert link_tracking.catalog_link_gids([target]) == {}
    assert TrackedLink.where(TrackedLink.url == target.url).count() == 0


def test_site_links_get_one_stable_gid_each(link_tracking: LinkTracking) -> None:
    """Named site links are created on first render and reused afterwards."""
    first_name = f"tests.{uuid.uuid4().hex}"
    second_name = f"tests.{uuid.uuid4().hex}"
    links = {first_name: "https://example.test/site", second_name: "https://example.test/other"}

    first = link_tracking.site_link_gids(links)
    second = link_tracking.site_link_gids(links)

    assert first == second
    assert set(first) == {first_name, second_name}
    assert first[first_name] != first[second_name]

    link = TrackedLink.where(TrackedLink.gid == first[first_name]).first()
    assert link is not None
    assert (link.name, link.url, link.entity_kind, link.entity_gid, link.field_name) == (
        first_name,
        "https://example.test/site",
        None,
        None,
        None,
    )


def test_changed_site_link_url_gets_a_new_link(link_tracking: LinkTracking) -> None:
    """A site link keeps its old gid for the old URL, like catalogue links."""
    name = f"tests.{uuid.uuid4().hex}"

    old = link_tracking.site_link_gids({name: "https://example.test/old"})[name]
    new = link_tracking.site_link_gids({name: "https://example.test/new"})[name]
    current = {name: "https://example.test/new"}

    assert old != new
    assert link_tracking.destination(old, current) is None
    assert link_tracking.destination(new, current) == "https://example.test/new"


def test_removed_site_link_stops_redirecting(link_tracking: LinkTracking) -> None:
    """A site link missing from `SITE_LINKS` does not redirect."""
    name = f"tests.{uuid.uuid4().hex}"
    link_gid = link_tracking.site_link_gids({name: "https://example.test/site"})[name]

    assert link_tracking.record_click(link_gid, "nav_desktop", NO_SITE_LINKS) is None
    assert _clicks(link_gid) == []


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("", "https://example.test/site"),
        ("x" * 121, "https://example.test/site"),
        ("tests.relative", "/faq"),
        ("tests.line-break", "https://example.test/a\nb"),
    ],
)
def test_untrackable_site_links_are_refused(link_tracking: LinkTracking, name: str, url: str) -> None:
    """Site links need a short name and a safe absolute HTTP(S) URL."""
    assert link_tracking.site_link_gids({name: url}) == {}


def test_click_stores_placement_without_personal_data(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """A click keeps only the link, the time, the placement and the fallback flag."""
    link_gid = _shown_link(link_tracking, db_per_file, public_records.product)

    assert link_tracking.record_click(link_gid, "compare", NO_SITE_LINKS) == "https://example.test/info"

    [click] = _clicks(link_gid)
    assert click.placement == "compare"
    assert click.fallback is False
    assert click.clicked_at is not None
    assert set(TrackedLinkClick.fields) == {"id", "gid", "link_gid", "clicked_at", "placement", "fallback"}


def test_unknown_placement_is_stored_empty_and_still_redirects(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """A tampered `from` value never blocks the visitor."""
    link_gid = _shown_link(link_tracking, db_per_file, public_records.product)

    assert link_tracking.record_click(link_gid, "somewhere_else", NO_SITE_LINKS) == "https://example.test/info"
    assert link_tracking.record_click(link_gid, None, NO_SITE_LINKS) == "https://example.test/info"

    assert [click.placement for click in _clicks(link_gid)] == [None, None]


def test_repeated_placement_is_stored_empty_and_still_redirects(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """`?from=a&from=b` arrives as a list, which is not a known placement."""
    link_gid = _shown_link(link_tracking, db_per_file, public_records.product)

    assert (
        link_tracking.record_click(link_gid, ["nav_desktop", "compare"], NO_SITE_LINKS) == "https://example.test/info"
    )

    assert [click.placement for click in _clicks(link_gid)] == [None]


def test_many_new_links_are_created_in_one_call(link_tracking: LinkTracking) -> None:
    """A cold results page creates every missing link at once and returns all their gids."""
    targets = [
        _target(field_name="demo_environment_link", url=f"https://example.test/demo/{index}") for index in range(25)
    ]

    gids = link_tracking.catalog_link_gids(targets)

    assert set(gids) == set(targets)
    assert len(set(gids.values())) == 25


def test_destination_does_not_count_a_click(
    link_tracking: LinkTracking, db_per_file: TypeDAL, public_records: PublicRecords
) -> None:
    """HEAD requests resolve the destination without storing a click."""
    link_gid = _shown_link(link_tracking, db_per_file, public_records.product)

    assert link_tracking.destination(link_gid, NO_SITE_LINKS) == "https://example.test/info"
    assert _clicks(link_gid) == []


def test_stored_unsafe_url_is_not_redirected(link_tracking: LinkTracking, db_per_file: TypeDAL) -> None:
    """A row that predates validation cannot break the redirect header or record a click."""
    row = TrackedLink.insert(
        url="https://example.test/a\r\nX-Evil: 1",
        entity_kind="product",
        entity_gid=str(uuid.uuid4()),
        field_name="more_information",
    )
    db_per_file.commit()

    assert link_tracking.record_click(row.gid, "detail_button", NO_SITE_LINKS) is None
    assert _clicks(row.gid) == []


@pytest.mark.parametrize(
    ("record_kind", "field_name", "placement", "fallback"),
    [
        ("product", "more_information", "detail_button", False),
        ("method", "preview_digital_environment", "detail_button", True),
        ("product", "demo_environment_link", "detail_button", True),
        ("product", "demo_environment_link", "catalog_results", False),
        ("product", "sample_copies_link", "detail_button", False),
    ],
)
def test_detail_button_fallbacks_are_flagged(
    link_tracking: LinkTracking,
    db_per_file: TypeDAL,
    public_records: PublicRecords,
    record_kind: str,
    field_name: str,
    placement: str,
    fallback: bool,
) -> None:
    """Only the detail button can fall back from `more_information` to a preview or demo."""
    if record_kind == "method":
        row: ProductEd | MethodEd = public_records.method
    else:
        row = public_records.product

    link_gid = _shown_link(link_tracking, db_per_file, row, field_name=field_name)

    link_tracking.record_click(link_gid, placement, NO_SITE_LINKS)

    assert [click.fallback for click in _clicks(link_gid)] == [fallback]


def test_site_link_is_never_a_detail_button_fallback(link_tracking: LinkTracking) -> None:
    """A site link requested with `from=detail_button` has no record field to fall back from."""
    name = f"tests.{uuid.uuid4().hex}"
    site_links = {name: "https://example.test/site"}
    link_gid = link_tracking.site_link_gids(site_links)[name]

    link_tracking.record_click(link_gid, "detail_button", site_links)

    assert [click.fallback for click in _clicks(link_gid)] == [False]


def test_unknown_link_is_not_redirected(link_tracking: LinkTracking) -> None:
    """Only stored links redirect, so the route cannot be used as an open redirect."""
    unknown_gid = str(uuid.uuid4())

    assert link_tracking.record_click("not-a-gid", "compare", NO_SITE_LINKS) is None
    assert link_tracking.record_click(unknown_gid, "compare", NO_SITE_LINKS) is None
    assert TrackedLinkClick.where(TrackedLinkClick.link_gid == unknown_gid).count() == 0
