"""Integration coverage for the Excel export of decision-process visions."""

import datetime as dt
import uuid
from collections.abc import Iterator
from io import BytesIO

import pytest
from apps.admin.models.decision_vision_export import build_visions_workbook, find_organisation
from common.models import db
from openpyxl import load_workbook

from shared_code.data_model import DecisionProcess, DecisionTeamEd, DecisionThemeVision, OrganisationEd, TaggedEd
from shared_code.data_model.constants import OrganisationType, Predicate


@pytest.fixture()
def token(admin_app_request_context: None) -> Iterator[str]:
    """Give each test unique organisation names and roll back everything it inserted."""
    try:
        yield f"zq{uuid.uuid4().hex[:8]}"
    finally:
        db.rollback()


def _organisation(name: str, organisation_type: OrganisationType) -> str:
    """Insert a transaction-local organisation and return its gid."""
    row = OrganisationEd.insert(name=name, organisation_type=organisation_type.value, email_domains=[])
    assert row is not None
    return row.gid


def _relate(subject_gid: str, predicate: Predicate, object_gid: str) -> None:
    """Insert a transaction-local organisation relation."""
    TaggedEd.insert(subject_gid=subject_gid, predicate=predicate.value, object_gid=object_gid)


def _process_with_vision(location_gid: str, team_name: str, summary: str, **criteria: list[str]) -> DecisionProcess:
    """Insert a team with Havo criteria and one process with a single theme vision."""
    team = DecisionTeamEd.insert(
        location_gid=location_gid,
        name=team_name,
        courses=["Wiskunde"],
        levels=["Havo"],
        years=["havo 4"],
        last_saved_by="pytest",
    )
    assert team is not None

    process = DecisionProcess.insert(
        team_gid=team.gid,
        schoolyear="2026-2027",
        start_date=dt.date(2026, 9, 1),
        **criteria,
    )
    assert process is not None

    DecisionThemeVision.insert(process_gid=process.gid, theme=str(uuid.uuid4()), summary=summary)
    return process


def _sheet_rows(content: bytes) -> list[dict[str, object]]:
    """Return the first sheet's data rows keyed by column header."""
    worksheet = load_workbook(BytesIO(content)).worksheets[0]
    header, *rows = worksheet.iter_rows(values_only=True)
    return [dict(zip(header, row, strict=True)) for row in rows]


def test_export_falls_back_to_team_criteria_when_process_has_none(token: str) -> None:
    """A process without its own criteria shows its team's, like the web page and the PDF."""
    school_gid = _organisation(f"{token} School", OrganisationType.SCHOOL)
    location_gid = _organisation(f"{token} Vestiging", OrganisationType.LOCATION)
    _relate(school_gid, Predicate.IS_SCHOOL_OF, location_gid)
    _process_with_vision(location_gid, "Erft", "Overgenomen criteria")
    _process_with_vision(location_gid, "Eigen", "Eigen criteria", courses=["Biologie"], levels=["Vwo"], years=["vwo 5"])

    content, _ = build_visions_workbook([f"{token} School"])

    rows = {row["Vakgroep"]: row for row in _sheet_rows(content)}
    assert (rows["Erft"]["Vakgebieden"], rows["Erft"]["Niveaus"], rows["Erft"]["Leerjaren"]) == (
        "Wiskunde",
        "Havo",
        "havo 4",
    )
    assert (rows["Eigen"]["Vakgebieden"], rows["Eigen"]["Niveaus"], rows["Eigen"]["Leerjaren"]) == (
        "Biologie",
        "Vwo",
        "vwo 5",
    )


def test_export_lists_shared_location_under_every_school(token: str) -> None:
    """A location shared by two schools of a board appears under both instead of only the last one."""
    board_gid = _organisation(f"{token} Bestuur", OrganisationType.BOARD)
    first_school_gid = _organisation(f"{token} Alfa", OrganisationType.SCHOOL)
    second_school_gid = _organisation(f"{token} Beta", OrganisationType.SCHOOL)
    location_gid = _organisation(f"{token} Gedeeld", OrganisationType.LOCATION)
    for school_gid in (first_school_gid, second_school_gid):
        _relate(board_gid, Predicate.IS_BOARD_OF, school_gid)
        _relate(school_gid, Predicate.IS_SCHOOL_OF, location_gid)

    _process_with_vision(location_gid, "Gedeeld team", "Gedeelde visie")

    content, summaries = build_visions_workbook([f"{token} Bestuur"])

    assert [row["School"] for row in _sheet_rows(content)] == [f"{token} Alfa", f"{token} Beta"]
    assert summaries[0]["processes"] == 1
    assert summaries[0]["theme_rows"] == 2


def test_find_organisation_treats_like_wildcards_literally(token: str) -> None:
    """An underscore in the requested name only matches an underscore, not any character."""
    _organisation(f"Campus_A {token}", OrganisationType.SCHOOL)
    _organisation(f"CampusXA {token}", OrganisationType.SCHOOL)

    assert find_organisation(f"Campus_A {token}").name == f"Campus_A {token}"

    with pytest.raises(ValueError, match="Geen bestuur of school gevonden"):
        find_organisation(f"Campus% {token}")


def test_export_neutralizes_formulas_in_vision_text(token: str) -> None:
    """Vision text that looks like a spreadsheet formula is exported as plain text."""
    school_gid = _organisation(f"{token} School", OrganisationType.SCHOOL)
    location_gid = _organisation(f"{token} Vestiging", OrganisationType.LOCATION)
    _relate(school_gid, Predicate.IS_SCHOOL_OF, location_gid)
    _process_with_vision(location_gid, "=Team", '=HYPERLINK("https://example.com")')

    content, _ = build_visions_workbook([f"{token} School"])

    [row] = _sheet_rows(content)
    assert row["Vakgroep"] == "'=Team"
    assert row["Visietekst"] == '\'=HYPERLINK("https://example.com")'
