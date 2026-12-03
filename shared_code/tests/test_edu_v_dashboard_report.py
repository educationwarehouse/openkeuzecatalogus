"""Supplier names on the error rows of the Edu-V dashboard view."""

import datetime as dt
import typing as t
import uuid

from typedal import TypeDAL

from shared_code.data_model import ImporterRun, ImporterRunEvent, Supplier, SupplierParticipation


def test_error_rows_name_only_an_unambiguous_active_supplier(
    migrated_db_per_file: None,
    db_per_file: TypeDAL,
    supplier_factory: t.Callable[..., Supplier],
) -> None:
    """Each failed row appears once, named after the one active supplier that claims its publisher."""
    assert migrated_db_per_file is None

    suffix = uuid.uuid4().hex[:8]
    unique = supplier_factory(name=f"Uniek {suffix}", email_domains=[f"unique-{suffix}.example.test"])
    shared_a = supplier_factory(name=f"Gedeeld A {suffix}", email_domains=[f"shared-a-{suffix}.example.test"])
    shared_b = supplier_factory(name=f"Gedeeld B {suffix}", email_domains=[f"shared-b-{suffix}.example.test"])
    archived_gid = str(uuid.uuid4())

    participations = [
        # Two spellings of one name on the same supplier still name that supplier.
        (unique.gid, [f"uniek-{suffix}", f"Uniek {suffix}"]),
        (shared_a.gid, [f"gedeeld-{suffix}"]),
        (shared_b.gid, [f"gedeeld-{suffix}"]),
        # An archived supplier keeps its participation row, but is no longer in supplier_model.
        (archived_gid, [f"uniek-{suffix}", f"gearchiveerd-{suffix}"]),
    ]
    for supplier_gid, edu_v_names in participations:
        SupplierParticipation.insert(supplier_gid=supplier_gid, edu_v_names=edu_v_names)

    run = ImporterRun.insert(
        source="pytest",
        supplier_name=f"Dashboard run {suffix}",
        job_key=f"edu-v-dashboard-{suffix}",
        started_at=dt.datetime(2026, 11, 16, 10, 0, 0),
        payload_json={},
    )
    assert run is not None

    publishers = {
        f"uniek-{suffix}": unique.name,
        # Publishers match the way the importer matches names: ignoring case, accents, spaces and punctuation.
        f" ÜNIEK {suffix}": unique.name,
        f"gedeeld-{suffix}": f"gedeeld-{suffix}",
        f"Gedeeld {suffix}": f"Gedeeld {suffix}",
        f"gearchiveerd-{suffix}": f"gearchiveerd-{suffix}",
    }
    for index, publisher in enumerate(publishers):
        ImporterRunEvent.insert(
            run_gid=run.gid,
            event_type="error",
            metric="row_validation_failed",
            entity_type="product",
            details={
                "error_details": {
                    "row_index": index,
                    "messages": ["Ongeldig"],
                    "source_row": {"productId": f"{publisher}-product", "publisher": publisher},
                },
            },
        )
    db_per_file.commit()

    rows = db_per_file.executesql(
        """
        SELECT product_id, supplier_name
          FROM eduv_dashboard_report_v1
         WHERE product_id = ANY (%(product_ids)s);
        """,
        placeholders={"product_ids": [f"{publisher}-product" for publisher in publishers]},
    )

    assert sorted(rows) == sorted((f"{publisher}-product", name) for publisher, name in publishers.items())
