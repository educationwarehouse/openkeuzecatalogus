"""Read and apply catalogue participation CSV files after explicit review."""

import csv
import io
import re
import typing as t
import unicodedata
import uuid

from shared_code.data_model import Supplier, SupplierEd, SupplierParticipation, update_effectivedated
from shared_code.data_model.constants.catalog import PARTICIPATION_LABELS
from shared_code.util.lists import uniq

if t.TYPE_CHECKING:
    from shared_code.infra.database import DatabaseContext

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_ROWS = 1000
HEADERS = (
    "officiele_naam",
    "edu_v_naam",
    "status",
)
OPTIONAL_HEADERS = (
    "aanleverroute",
    "verwacht_zichtbaar",
    "leidende_bron",
)
# Edu-V cells are not consistent about spaces around the slash, e.g. `A / B` and `A/B`.
EDU_V_NAME_SEPARATOR = re.compile(r"\s*/\s*")
# SupplierParticipation stores these cells in varchar(255) columns.
MAX_VALUE_LENGTH = 255
IMPORT_STATUSES = {
    "participating": "Beschikbaar",
    "soon": "Binnenkort gedeeld",
    "in_conversation": "In gesprek",
    "unknown": "Onbekend",
}


class CatalogueImportRow(t.TypedDict):
    """Source data and editable proposals for one inventory supplier."""

    name: str
    import_name: str
    edu_v_name: str
    edu_v_names: list[str]
    aliases: list[str]
    suggested_gid: str
    status: str
    candidates: list[str]
    delivery_route: str
    expected_visibility: str
    leading_source: str


class CatalogueImportSelection(t.TypedDict):
    """Administrator's selected target and expectation for one source row."""

    target: str
    status: str


def normalized_supplier_name(value: str) -> str:
    """Match spelling variants without guessing at similar company names.

    The SQL function `normalized_name_v1` applies the same normalisation in views.
    """
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return "".join(character for character in normalized if character.isalnum())


def csv_delimiter(text: str) -> str:
    """Accept Dutch Excel exports, which separate columns with semicolons instead of commas."""
    header = text.split("\n", 1)[0]

    return ";" if header.count(";") > header.count(",") else ","


def read_catalogue_csv(content: bytes) -> list[CatalogueImportRow]:
    """Validate a bounded UTF-8 CSV, ignoring additional columns."""
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Kies een CSV-bestand van maximaal 5 MB.")

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Het bestand moet een UTF-8 CSV-bestand zijn.") from exc

    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=csv_delimiter(text), strict=True)
        return read_inventory_rows(reader)
    except csv.Error as exc:
        message = "Het CSV-bestand is niet leesbaar. Controleer de scheidingstekens en aanhalingstekens."
        raise ValueError(message) from exc


def split_edu_v_names(value: str) -> list[str]:
    """Split an Edu-V cell such as `A / B` or `A/B` into its names."""
    return uniq(name.strip() for name in EDU_V_NAME_SEPARATOR.split(value) if normalized_supplier_name(name))


def optional_value(values_row: list[str], position: int | None) -> str:
    """Read an optional column, which may be absent from the header or cut short in a row."""
    if position is None or position >= len(values_row):
        return ""

    return values_row[position].strip()


def check_value_lengths(row_number: int, values: dict[str, str]) -> None:
    """Reject a cell that would not fit its column, before the confirmation fails on it without a row number."""
    for header, value in values.items():
        if len(value) > MAX_VALUE_LENGTH:
            raise ValueError(f"Rij {row_number}: {header} mag maximaal {MAX_VALUE_LENGTH} tekens bevatten.")


def read_inventory_rows(values: t.Iterator[list[str]]) -> list[CatalogueImportRow]:
    """Extract the required and optional columns and reject duplicate supplier identities.

    The Edu-V name may be empty while a supplier has not shared it yet; the official
    name then serves as the supplier name. Otherwise the first listed Edu-V name does.
    """
    headers = [value.strip() for value in next(values, [])]
    if any(headers.count(header) != 1 for header in HEADERS):
        raise ValueError(
            "De kolommen officiele_naam, edu_v_naam en status zijn verplicht en mogen niet dubbel voorkomen."
        )

    positions = [headers.index(header) for header in HEADERS]
    optional_positions = {header: headers.index(header) if header in headers else None for header in OPTIONAL_HEADERS}
    statuses = {label.casefold(): key for key, label in IMPORT_STATUSES.items()}
    rows: list[CatalogueImportRow] = []
    seen: set[str] = set()

    for row_number, values_row in enumerate(values, start=2):
        if not any(value.strip() for value in values_row):
            continue

        if len(rows) >= MAX_ROWS:
            raise ValueError("Het bestand mag maximaal 1000 aanbieders bevatten.")
        if len(values_row) <= max(positions):
            raise ValueError(f"Rij {row_number}: een verplichte kolom ontbreekt.")

        import_name, edu_v_name, source_status = (values_row[position].strip() for position in positions)
        key = normalized_supplier_name(import_name)
        if not key or key in seen:
            raise ValueError(f"Rij {row_number}: ontbrekende of dubbele officiële naam.")

        status = statuses.get(source_status.casefold())
        if status is None:
            raise ValueError(
                f"Rij {row_number}: kies Beschikbaar, Binnenkort gedeeld, In gesprek of Onbekend als status."
            )

        optional_values = {
            header: optional_value(values_row, optional_positions[header]) for header in OPTIONAL_HEADERS
        }
        check_value_lengths(row_number, {"officiele_naam": import_name, "edu_v_naam": edu_v_name} | optional_values)

        edu_v_names = split_edu_v_names(edu_v_name)
        name = edu_v_names[0] if edu_v_names else import_name
        aliases = uniq((name, *edu_v_names, import_name))

        seen.add(key)
        rows.append(
            CatalogueImportRow(
                name=name,
                import_name=import_name,
                edu_v_name=edu_v_name,
                edu_v_names=edu_v_names,
                aliases=aliases,
                suggested_gid="",
                status=status,
                candidates=[],
                delivery_route=optional_values["aanleverroute"],
                expected_visibility=optional_values["verwacht_zichtbaar"],
                leading_source=optional_values["leidende_bron"],
            )
        )

    if not rows:
        raise ValueError("Het bestand bevat geen aanbieders.")
    return rows


def known_supplier_names(
    suppliers: t.Iterable[Supplier],
    participations: t.Iterable[SupplierParticipation],
) -> t.Iterator[tuple[str, str]]:
    """Yield `(gid, name)` for every name an active supplier is known by.

    Archiving a supplier keeps its participation row, so names stored for a supplier that is
    no longer active are skipped; otherwise they would be suggested as a match.
    """
    active_gids = set[str]()
    for supplier in suppliers:
        active_gids.add(supplier.gid)
        for name in (supplier.name, supplier.endpoint_publisher):
            if name:
                yield supplier.gid, name

    for participation in participations:
        if participation.supplier_gid not in active_gids:
            continue

        for name in (participation.official_name, *(participation.edu_v_names or [])):
            if name:
                yield participation.supplier_gid, name


def propose_supplier_matches(
    rows: list[CatalogueImportRow],
    suppliers: t.Iterable[Supplier],
    participations: t.Iterable[SupplierParticipation] = (),
) -> None:
    """Match the Edu-V and official names against platform, publisher and previously imported names.

    Matching on the official name too finds a supplier that an earlier import created
    under its official name, before its Edu-V name was known. The names that earlier
    imports stored still find a supplier after someone renames it in the admin.
    """
    by_name: dict[str, set[str]] = {}
    for gid, name in known_supplier_names(suppliers, participations):
        by_name.setdefault(normalized_supplier_name(name), set()).add(gid)

    for row in rows:
        matches = set().union(*(by_name.get(normalized_supplier_name(name), set()) for name in row["aliases"]))

        row["candidates"] = sorted(matches)
        if len(matches) == 1:
            row["suggested_gid"] = next(iter(matches))
        elif not matches:
            row["suggested_gid"] = "new"


def validate_import_selections(
    rows: list[CatalogueImportRow],
    selections: list[CatalogueImportSelection],
    suppliers: dict[str, Supplier],
) -> None:
    """Reject ambiguous, stale or duplicate targets before creating any versions."""
    if len(rows) != len(selections):
        raise ValueError("De importselectie is onvolledig. Upload het bestand opnieuw.")

    used_targets: set[str] = set()
    new_names: set[str] = set()
    existing_names = {normalized_supplier_name(supplier.name) for supplier in suppliers.values()}
    for row, selection in zip(rows, selections, strict=True):
        target = selection["target"]
        if target == "skip":
            continue

        if selection["status"] not in PARTICIPATION_LABELS:
            raise ValueError(f"Ongeldige status voor {row['name']}.")

        if target == "new":
            name = normalized_supplier_name(row["name"])
            if name in existing_names or name in new_names:
                raise ValueError(f"{row['name']} bestaat al. Kies de bestaande aanbieder.")
            new_names.add(name)
        elif target not in suppliers:
            raise ValueError(f"Kies een bestaande of nieuwe aanbieder voor {row['name']}.")
        elif target in used_targets:
            raise ValueError("Meerdere CSV-regels zijn aan dezelfde aanbieder gekoppeld. Sla een dubbele regel over.")
        else:
            used_targets.add(target)


def save_participation(
    row: CatalogueImportRow,
    supplier_gid: str,
    existing: SupplierParticipation | None,
    actor: str,
) -> bool:
    """Write the sheet's values for one supplier and report whether anything changed."""
    values = {
        "official_name": row["import_name"],
        "edu_v_names": row["edu_v_names"],
        "delivery_route": row["delivery_route"],
        "expected_visibility": row["expected_visibility"],
        "leading_source": row["leading_source"],
    }

    if existing is None:
        SupplierParticipation.insert(supplier_gid=supplier_gid, imported_by=actor, **values)
        return True
    if all(existing[field] == value for field, value in values.items()):
        return False

    SupplierParticipation.where(SupplierParticipation.id == existing.id).update(imported_by=actor, **values)
    return True


def apply_catalogue_import(
    db: DatabaseContext,
    rows: list[CatalogueImportRow],
    selections: list[CatalogueImportSelection],
    actor: str,
) -> dict[str, int]:
    """Insert effective-dated versions and overwrite participation details.

    Other supplier fields and supplier history are preserved.
    """
    suppliers = Supplier.collect().group_by_value(Supplier.gid, one_result=True)
    participations = SupplierParticipation.collect().group_by_value(SupplierParticipation.supplier_gid, one_result=True)
    validate_import_selections(rows, selections, suppliers)
    result = {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0}

    for row, selection in zip(rows, selections, strict=True):
        target = selection["target"]
        if target == "skip":
            result["skipped"] += 1
            continue

        values = {
            "catalogue_participation_status": selection["status"],
        }
        if target == "new":
            created = SupplierEd.insert(name=row["name"], endpoint_type="none", last_saved_by=actor, **values)
            save_participation(row, created.gid, None, actor)
            result["created"] += 1
        else:
            supplier = suppliers[target]
            participation_changed = save_participation(row, target, participations.get(target), actor)
            supplier_changed = any(supplier[field] != value for field, value in values.items())

            if supplier_changed:
                update_effectivedated(
                    db,
                    SupplierEd,
                    SupplierEd.gid == uuid.UUID(target),
                    new_values=values,
                    prio=supplier.prio,
                    last_saved_by=actor,
                )

            if supplier_changed or participation_changed:
                result["updated"] += 1
            else:
                result["unchanged"] += 1

    return result
