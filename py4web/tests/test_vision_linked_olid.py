"""The vision admin shows what a vision is linked to instead of its bare OLID."""

import uuid

import bs4
from apps.admin.models.widgets import linked_olid_cell
from common.models import db

from shared_code.data_model import MethodEd, ProductEd, SupplierEd


def test_linked_olid_cell_links_to_the_admin_page_of_each_kind(admin_app_request_context: None) -> None:
    """Suppliers open their edit form; imported methods and products open their details page."""
    suffix = uuid.uuid4().hex[:12]
    try:
        supplier = SupplierEd.insert(name=f"Linked supplier {suffix}", olid=f"supplier-{suffix}")
        method = MethodEd.insert(
            supplier_gid=supplier.gid,
            olid=f"method-{suffix}",
            name=f"Linked method {suffix}",
            available="leverbaar",
        )
        product = ProductEd.insert(
            supplier_gid=supplier.gid,
            method_gid=method.gid,
            olid=f"product-{suffix}",
            name=f"Linked product {suffix}",
            available="leverbaar",
        )

        cells = {
            kind: bs4.BeautifulSoup(str(linked_olid_cell(olid)), "html.parser")
            for kind, olid in (
                ("supplier", supplier.olid),
                ("method", method.olid),
                ("product", product.olid),
            )
        }
        missing = bs4.BeautifulSoup(str(linked_olid_cell(f"missing-{suffix}")), "html.parser")
    finally:
        db.rollback()

    assert cells["supplier"].a.text == f"Linked supplier {suffix}"
    assert cells["supplier"].a["href"].endswith(f"/suppliers/edit/{supplier.gid}")
    assert cells["supplier"].text == f"Leverancier: Linked supplier {suffix}"
    assert cells["method"].a["href"].endswith(f"/methods/details/{method.gid}")
    assert cells["method"].text == f"Methode: Linked method {suffix}"
    assert cells["product"].a["href"].endswith(f"/products/details/{product.gid}")
    assert cells["product"].text == f"Product: Linked product {suffix}"
    assert missing.a is None
    assert missing.span.text == "Niet gevonden"
    assert missing.span["title"] == f"missing-{suffix}"
