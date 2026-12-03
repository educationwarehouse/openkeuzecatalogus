"""Preview rows render only their likely suppliers; the full list loads per dropdown."""

from apps.admin.models.supplier_catalogue_import import preloaded_supplier_options

from shared_code.modules.suppliers.catalogue_import import CatalogueImportRow

SUPPLIER_NAMES = {"gid-a": "Uitgever A", "gid-b": "Uitgever B", "gid-c": "Uitgever C"}


def preview_row(suggested_gid: str, candidates: list[str]) -> CatalogueImportRow:
    """Build a preview row with the given matching outcome."""
    return CatalogueImportRow(
        name="Uitgever",
        import_name="Uitgever",
        edu_v_name="Uitgever",
        edu_v_names=["Uitgever"],
        aliases=["Uitgever"],
        suggested_gid=suggested_gid,
        status="unknown",
        candidates=candidates,
        delivery_route="",
        expected_visibility="",
        leading_source="",
    )


def test_ambiguous_matches_are_preloaded_without_a_selection() -> None:
    """Every candidate is offered directly, so the administrator can choose without loading the full list."""
    options = preloaded_supplier_options(preview_row("", ["gid-a", "gid-b"]), SUPPLIER_NAMES)

    assert options == [
        {"gid": "gid-a", "name": "Uitgever A", "selected": False},
        {"gid": "gid-b", "name": "Uitgever B", "selected": False},
    ]


def test_a_choice_outside_the_candidates_survives_a_rejected_confirmation() -> None:
    """A supplier chosen from the full list is kept selected after the preview is shown again."""
    options = preloaded_supplier_options(preview_row("gid-c", ["gid-a"]), SUPPLIER_NAMES)

    assert options == [
        {"gid": "gid-a", "name": "Uitgever A", "selected": False},
        {"gid": "gid-c", "name": "Uitgever C", "selected": True},
    ]


def test_new_skip_and_removed_suppliers_are_not_rendered_as_suppliers() -> None:
    """Special targets have their own options, and suppliers removed since the upload are left out."""
    assert preloaded_supplier_options(preview_row("new", []), SUPPLIER_NAMES) == []
    assert preloaded_supplier_options(preview_row("skip", ["gid-gone"]), SUPPLIER_NAMES) == []
