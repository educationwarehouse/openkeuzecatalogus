"""Catalogue participation CSV parsing, confirmed imports and public grouping."""

import typing as t
import uuid

import pytest
from typedal import TypeDAL

from shared_code.data_model import MethodEd, ProductEd, Supplier, SupplierEd, SupplierParticipation
from shared_code.modules.suppliers.catalogue import catalogue_participation_groups
from shared_code.modules.suppliers.catalogue_import import (
    MAX_ROWS,
    MAX_UPLOAD_BYTES,
    MAX_VALUE_LENGTH,
    CatalogueImportRow,
    CatalogueImportSelection,
    apply_catalogue_import,
    propose_supplier_matches,
    read_catalogue_csv,
)

HEADER = "officiele_naam,edu_v_naam,status"


def import_row(name: str, status: str = "soon") -> CatalogueImportRow:
    """Build a parsed source row without going through the CSV reader."""
    return CatalogueImportRow(
        name=name,
        import_name=f"Officieel {name}",
        edu_v_name=name,
        edu_v_names=[name],
        aliases=[name],
        suggested_gid="",
        status=status,
        candidates=[],
        delivery_route="Koppelpunt (Excel/CSV)",
        expected_visibility="Zichtbaar",
        leading_source="Koppelpunt",
    )


@pytest.fixture()
def imported_suppliers(db_per_file: TypeDAL) -> t.Iterator[list[str]]:
    """Remove every version of suppliers that an import created or updated."""
    gids: list[str] = []

    yield gids

    if gids:
        SupplierParticipation.where(SupplierParticipation.supplier_gid.belongs(gids)).delete()
        SupplierEd.where(SupplierEd.gid.belongs(gids)).delete()
    db_per_file.commit()


def test_csv_reader_accepts_commas_and_ignores_extra_columns_and_bom() -> None:
    """A UTF-8 export with a byte order mark and unrelated columns yields only the three known values."""
    content = f"﻿opmerking,{HEADER}\nnvt,Uitgeverij A,Uitgever A,Binnenkort gedeeld\n".encode()

    rows = read_catalogue_csv(content)

    assert [(row["import_name"], row["name"], row["status"]) for row in rows] == [
        ("Uitgeverij A", "Uitgever A", "soon")
    ]


def test_csv_reader_accepts_semicolons_from_dutch_excel() -> None:
    """Dutch Excel separates columns with semicolons and may quote names that contain commas."""
    content = 'officiele_naam;edu_v_naam;status\n"Uitgeverij B, Breda";Uitgever B;In gesprek\n'.encode()

    rows = read_catalogue_csv(content)

    assert [(row["import_name"], row["status"]) for row in rows] == [("Uitgeverij B, Breda", "in_conversation")]


def test_csv_reader_reads_optional_delivery_columns_when_present() -> None:
    """The delivery columns are copied as text and default to empty when the sheet leaves them out."""
    header = f"{HEADER},aanleverroute,verwacht_zichtbaar,leidende_bron"
    content = f"{header}\nUitgeverij F,,In gesprek,Eigen endpoint (gepland),Onbekend,\n".encode()

    with_columns = read_catalogue_csv(content)
    without_columns = read_catalogue_csv(f"{HEADER}\nUitgeverij F,,In gesprek\n".encode())

    assert [(row["delivery_route"], row["expected_visibility"], row["leading_source"]) for row in with_columns] == [
        ("Eigen endpoint (gepland)", "Onbekend", "")
    ]
    assert [(row["delivery_route"], row["expected_visibility"], row["leading_source"]) for row in without_columns] == [
        ("", "", "")
    ]


def test_csv_reader_splits_edu_v_name_variants() -> None:
    """A cell listing several Edu-V spellings yields each one once, and the first names a new supplier."""
    content = f"{HEADER}\nEisma,Eisma Edumedia / Eisma edumedia / Eisma Edumedia,Onbekend\n".encode()

    rows = read_catalogue_csv(content)

    assert [(row["name"], row["edu_v_names"], row["aliases"]) for row in rows] == [
        ("Eisma Edumedia", ["Eisma Edumedia", "Eisma edumedia"], ["Eisma Edumedia", "Eisma edumedia", "Eisma"])
    ]


def test_csv_reader_splits_edu_v_names_without_spaces_around_the_slash() -> None:
    """A slash without surrounding spaces still separates names, so each one is matched as its own alias."""
    content = f"{HEADER}\nEisma,Eisma Edumedia/Eisma  /Edumedia,Onbekend\n".encode()

    rows = read_catalogue_csv(content)

    assert [row["edu_v_names"] for row in rows] == [["Eisma Edumedia", "Eisma", "Edumedia"]]


def test_csv_reader_names_a_supplier_by_its_official_name_until_the_edu_v_name_is_known() -> None:
    """An empty Edu-V name is accepted, and both names are kept for matching when it is present."""
    content = f"{HEADER}\nUitgeverij C,,In gesprek\nUitgeverij D,Uitgever D,Beschikbaar\n".encode()

    rows = read_catalogue_csv(content)

    assert [(row["name"], row["edu_v_name"], row["aliases"]) for row in rows] == [
        ("Uitgeverij C", "", ["Uitgeverij C"]),
        ("Uitgever D", "Uitgever D", ["Uitgever D", "Uitgeverij D"]),
    ]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "maximaal 5 MB"),
        ("officiele_naam,status\nA,Onbekend\n".encode(), "verplicht"),
        (f"{HEADER}\nA,A,Misschien\n".encode(), "kies Beschikbaar"),
        (f"{HEADER}\nA,A,Onbekend\na,B,Onbekend\n".encode(), "dubbele officiële naam"),
        (f"{HEADER}\nA,,Onbekend\nA,,Onbekend\n".encode(), "dubbele officiële naam"),
        (f"{HEADER}\n,A,Onbekend\n".encode(), "ontbrekende of dubbele officiële naam"),
        (f"{HEADER}\n,,\n".encode(), "geen aanbieders"),
        ("officiele_naam,edu_v_naam,status\nA,A,Onbekend\n".encode("utf-16"), "UTF-8"),
    ],
)
def test_csv_reader_rejects_invalid_files_with_a_readable_reason(content: bytes, message: str) -> None:
    """Every rejected upload explains what the administrator has to correct."""
    with pytest.raises(ValueError, match=message):
        read_catalogue_csv(content)


def test_csv_reader_enforces_the_row_and_size_limits() -> None:
    """Uploads are bounded both by the number of suppliers and by their size in bytes."""
    rows = "".join(f"Aanbieder {index},Aanbieder {index},Onbekend\n" for index in range(MAX_ROWS + 1))

    with pytest.raises(ValueError, match="maximaal 1000"):
        read_catalogue_csv(f"{HEADER}\n{rows}".encode())

    with pytest.raises(ValueError, match="maximaal 5 MB"):
        read_catalogue_csv(b"x" * (MAX_UPLOAD_BYTES + 1))


@pytest.mark.parametrize(
    "column", ["officiele_naam", "edu_v_naam", "aanleverroute", "verwacht_zichtbaar", "leidende_bron"]
)
def test_csv_reader_rejects_a_cell_too_long_for_its_column_with_its_row_number(column: str) -> None:
    """A too-long cell is reported at upload, instead of failing the whole confirmation in PostgreSQL."""
    header = f"{HEADER},aanleverroute,verwacht_zichtbaar,leidende_bron"
    cells = {
        "officiele_naam": "A",
        "edu_v_naam": "B",
        "aanleverroute": "",
        "verwacht_zichtbaar": "",
        "leidende_bron": "",
    }
    fitting = cells | {column: "x" * MAX_VALUE_LENGTH}
    too_long = cells | {column: "y" * (MAX_VALUE_LENGTH + 1)}

    def csv_row(values: dict[str, str]) -> str:
        return ",".join(
            (
                values["officiele_naam"],
                values["edu_v_naam"],
                "Onbekend",
                values["aanleverroute"],
                values["verwacht_zichtbaar"],
                values["leidende_bron"],
            )
        )

    assert read_catalogue_csv(f"{header}\n{csv_row(fitting)}\n".encode())

    with pytest.raises(ValueError, match=f"Rij 3: {column} mag maximaal {MAX_VALUE_LENGTH} tekens"):
        read_catalogue_csv(f"{header}\nC,D,Onbekend,,,\n{csv_row(too_long)}\n".encode())


def test_matches_are_proposed_only_for_unambiguous_names(supplier_factory: t.Callable[..., Supplier]) -> None:
    """One match is preselected, no match proposes a new supplier and several matches need a choice."""
    suffix = uuid.uuid4().hex[:8]
    single = supplier_factory(name=f"Uitgever Één {suffix}", email_domains=[f"one-{suffix}.example.test"])
    twin_a = supplier_factory(name=f"Tweeling {suffix}", email_domains=[f"twin-a-{suffix}.example.test"])
    twin_b = supplier_factory(name=f"tweeling-{suffix}", email_domains=[f"twin-b-{suffix}.example.test"])
    rows = [import_row(f"uitgever een {suffix}"), import_row(f"Tweeling {suffix}"), import_row(f"Nieuw {suffix}")]

    propose_supplier_matches(rows, [single, twin_a, twin_b])

    assert rows[0]["suggested_gid"] == str(single.gid)
    assert rows[1]["suggested_gid"] == ""
    assert set(rows[1]["candidates"]) == {str(twin_a.gid), str(twin_b.gid)}
    assert rows[2]["suggested_gid"] == "new"


def test_a_supplier_created_under_its_official_name_matches_once_the_edu_v_name_is_known(
    supplier_factory: t.Callable[..., Supplier],
) -> None:
    """A later CSV with the Edu-V name filled in updates the earlier supplier instead of proposing a duplicate."""
    suffix = uuid.uuid4().hex[:8]
    supplier = supplier_factory(name=f"Uitgeverij E {suffix}", email_domains=[f"e-{suffix}.example.test"])
    rows = read_catalogue_csv(f"{HEADER}\nUitgeverij E {suffix},Uitgever E {suffix},Beschikbaar\n".encode())

    propose_supplier_matches(rows, [supplier])

    assert rows[0]["suggested_gid"] == str(supplier.gid)


def test_names_stored_by_an_earlier_import_still_match_after_a_rename(
    db_per_file: TypeDAL,
    supplier_factory: t.Callable[..., Supplier],
    imported_suppliers: list[str],
) -> None:
    """A supplier renamed in the platform is still found through its imported official name."""
    suffix = uuid.uuid4().hex[:8]
    supplier = supplier_factory(name=f"Hernoemd {suffix}", email_domains=[f"renamed-{suffix}.example.test"])
    imported_suppliers.append(str(supplier.gid))
    participation = SupplierParticipation.insert(
        supplier_gid=str(supplier.gid),
        official_name=f"Uitgeverij G {suffix}",
        edu_v_names=[],
    )
    db_per_file.commit()
    rows = read_catalogue_csv(f"{HEADER}\nUitgeverij G {suffix},,Onbekend\n".encode())

    propose_supplier_matches(rows, [supplier], participations=[participation])

    assert rows[0]["suggested_gid"] == str(supplier.gid)


def test_names_stored_for_an_archived_supplier_are_not_suggested(
    db_per_file: TypeDAL,
    supplier_factory: t.Callable[..., Supplier],
    imported_suppliers: list[str],
) -> None:
    """Archiving keeps the participation row, but its names must not compete with the active supplier."""
    suffix = uuid.uuid4().hex[:8]
    active = supplier_factory(name=f"Actief {suffix}", email_domains=[f"active-{suffix}.example.test"])
    archived_gid = str(uuid.uuid4())
    imported_suppliers.append(archived_gid)
    archived = SupplierParticipation.insert(
        supplier_gid=archived_gid,
        official_name=f"Officieel Actief {suffix}",
        edu_v_names=[f"Actief {suffix}"],
    )
    db_per_file.commit()
    rows = [import_row(f"Actief {suffix}")]

    propose_supplier_matches(rows, [active], participations=[archived])

    assert rows[0]["suggested_gid"] == active.gid
    assert rows[0]["candidates"] == [active.gid]


def test_import_creates_updates_and_skips_while_preserving_supplier_history(
    db_per_file: TypeDAL,
    supplier_factory: t.Callable[..., Supplier],
    imported_suppliers: list[str],
) -> None:
    """A confirmed import adds versions for changed suppliers and leaves unchanged ones alone."""
    suffix = uuid.uuid4().hex[:8]
    changed = supplier_factory(name=f"Gewijzigd {suffix}", email_domains=[f"changed-{suffix}.example.test"])
    same = supplier_factory(name=f"Gelijk {suffix}", email_domains=[f"same-{suffix}.example.test"])
    imported_suppliers.extend([str(changed.gid), str(same.gid)])
    rows = [import_row(changed.name), import_row(same.name), import_row(f"Nieuw {suffix}"), import_row("Overslaan")]
    SupplierParticipation.insert(
        supplier_gid=str(same.gid),
        official_name=rows[1]["import_name"],
        edu_v_names=rows[1]["edu_v_names"],
        delivery_route=rows[1]["delivery_route"],
        expected_visibility=rows[1]["expected_visibility"],
        leading_source=rows[1]["leading_source"],
    )
    selections = [
        CatalogueImportSelection(target=str(changed.gid), status="in_conversation"),
        CatalogueImportSelection(target=str(same.gid), status="unknown"),
        CatalogueImportSelection(target="new", status="soon"),
        CatalogueImportSelection(target="skip", status="soon"),
    ]

    result = apply_catalogue_import(db_per_file, rows, selections, actor="test/catalogue-import")
    db_per_file.commit()
    created = Supplier.where(Supplier.name == f"Nieuw {suffix}").collect().first()
    if created:
        imported_suppliers.append(str(created.gid))

    assert result == {"created": 1, "updated": 1, "unchanged": 1, "skipped": 1}
    assert created is not None
    assert created.catalogue_participation_status == "soon"
    assert Supplier.where(Supplier.gid == changed.gid).collect().first().catalogue_participation_status == (
        "in_conversation"
    )
    assert SupplierEd.where(SupplierEd.gid == changed.gid).count() == 2
    assert SupplierEd.where(SupplierEd.gid == same.gid).count() == 1
    assert SupplierParticipation.where(SupplierParticipation.supplier_gid == created.gid).count() == 1


def test_import_overwrites_participation_details_without_a_new_supplier_version(
    db_per_file: TypeDAL,
    supplier_factory: t.Callable[..., Supplier],
    imported_suppliers: list[str],
) -> None:
    """A changed delivery route counts as an update but leaves the supplier's version history alone."""
    suffix = uuid.uuid4().hex[:8]
    supplier = supplier_factory(name=f"Route {suffix}", email_domains=[f"route-{suffix}.example.test"])
    imported_suppliers.append(str(supplier.gid))
    row = import_row(supplier.name, status="unknown")
    selections = [CatalogueImportSelection(target=str(supplier.gid), status="unknown")]

    first = apply_catalogue_import(db_per_file, [row], selections, actor="test/catalogue-import")
    repeated = apply_catalogue_import(db_per_file, [row], selections, actor="test/catalogue-import")
    row["delivery_route"] = "Licentiekantoor (Edu-iX)"
    changed = apply_catalogue_import(db_per_file, [row], selections, actor="test/catalogue-import")
    db_per_file.commit()
    participation = SupplierParticipation.where(SupplierParticipation.supplier_gid == supplier.gid).collect().first()

    assert (first["updated"], repeated["unchanged"], changed["updated"]) == (1, 1, 1)
    assert participation is not None
    assert participation.official_name == f"Officieel {supplier.name}"
    assert participation.delivery_route == "Licentiekantoor (Edu-iX)"
    assert SupplierEd.where(SupplierEd.gid == supplier.gid).count() == 1


@pytest.mark.parametrize("duplicate", ("existing", "new"))
def test_import_rejects_two_rows_for_the_same_supplier_without_writing(
    db_per_file: TypeDAL,
    supplier_factory: t.Callable[..., Supplier],
    imported_suppliers: list[str],
    duplicate: str,
) -> None:
    """Linking two source rows to one supplier, or creating one name twice, fails before any version is added."""
    suffix = uuid.uuid4().hex[:8]
    supplier = supplier_factory(name=f"Dubbel {suffix}", email_domains=[f"double-{suffix}.example.test"])
    imported_suppliers.append(str(supplier.gid))
    target = str(supplier.gid) if duplicate == "existing" else "new"
    rows = [import_row(f"Nieuw dubbel {suffix}"), import_row(f"Nieuw dubbel {suffix}")]
    selections = [CatalogueImportSelection(target=target, status="soon") for _row in rows]
    before = SupplierEd.count()

    with pytest.raises(ValueError, match="dezelfde aanbieder|bestaat al"):
        apply_catalogue_import(db_per_file, rows, selections, actor="test/catalogue-import")
    db_per_file.rollback()

    assert SupplierEd.count() == before


def test_public_products_place_a_supplier_under_available_regardless_of_its_status(
    db_per_file: TypeDAL,
    supplier_factory: t.Callable[..., Supplier],
    imported_suppliers: list[str],
    method_factory: t.Callable[..., MethodEd],
    product_factory: t.Callable[..., ProductEd],
) -> None:
    """Actual public products outrank the imported expectation; other statuses keep their own group.

    The supplier cleanup is requested before the method and product factories, so those rows are removed first.
    """
    suffix = uuid.uuid4().hex[:8]
    publishing = supplier_factory(name=f"Publiceert {suffix}", email_domains=[f"publishing-{suffix}.example.test"])
    expecting = supplier_factory(name=f"Verwacht {suffix}", email_domains=[f"expecting-{suffix}.example.test"])
    imported_suppliers.extend([str(publishing.gid), str(expecting.gid)])
    rows = [import_row(publishing.name), import_row(expecting.name)]
    selections = [
        CatalogueImportSelection(target=str(publishing.gid), status="in_conversation"),
        CatalogueImportSelection(target=str(expecting.gid), status="soon"),
    ]
    apply_catalogue_import(db_per_file, rows, selections, actor="test/catalogue-import")
    db_per_file.commit()

    method = method_factory(supplier_gid=publishing.gid, olid=f"participation-{suffix}", name=f"Methode {suffix}")
    product_factory(
        supplier_gid=publishing.gid,
        method_gid=method.gid,
        olid=f"participation-product-{suffix}",
        name=f"Product {suffix}",
    )

    groups = {
        group["key"]: {supplier["gid"] for supplier in group["suppliers"]} for group in catalogue_participation_groups()
    }

    assert str(publishing.gid) in groups["available"]
    assert str(publishing.gid) not in groups["in_conversation"]
    assert str(expecting.gid) in groups["soon"]
