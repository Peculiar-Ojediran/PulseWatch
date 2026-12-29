from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

import openpyxl
import pytest

from pulsewatch.ingest import WorkbookError, load_workbook
from pulsewatch.models import CheckIn, Patient


@pytest.fixture
def workbook():
    book = openpyxl.Workbook()
    patients = book.active
    patients.title = "Patients"
    patients.append(["Patient", "About them"])
    patients.append(["P001", "Fictional background"])
    patients.append(["P002", None])
    checkins = book.create_sheet("Check-ins")
    checkins.append(["Patient", "Date", "Mood (1 to 5)", "Pain (0 to 10)", "Sleep (hours)", "Symptoms"])
    alerts = book.create_sheet("Alerts")
    alerts.append(["Alert", "When to send it"])
    for name in ("Pain", "Mood", "Sleep", "Emergency words"):
        alerts.append([name, f"{name} description for this test"])
    return book


def read(book):
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    return load_workbook(stream)


def test_grouped_actual_records_and_exact_values(workbook, tmp_path):
    rows = workbook["Check-ins"]
    rows.append(["P002", "2026-04-01", 1, 10, 24, "Note"])
    rows.append(["P001", datetime(2026, 4, 3), 5, 0, 7.125, "After a gap"])
    rows.append(["P001", "2026-04-01", None, None, 0, "  "])
    path = tmp_path / "fictional.xlsx"
    workbook.save(path)
    data = load_workbook(path)
    assert data.patients == (Patient("P001", "Fictional background"), Patient("P002", ""))
    assert data.checkins == (
        CheckIn("P001", date(2026, 4, 1), None, None, Decimal("0"), ""),
        CheckIn("P001", date(2026, 4, 3), 5, 0, Decimal("7.125"), "After a gap"),
        CheckIn("P002", date(2026, 4, 1), 1, 10, Decimal("24"), "Note"),
    )
    assert data.rule_definitions[0] == ("Pain", "Pain description for this test")
    assert len(data.rule_definitions) == 4
    assert not data.issues


def test_headers_depend_on_names_and_accept_units(workbook):
    sheet = workbook["Check-ins"]
    sheet.title = "CHECK INS"
    sheet.delete_rows(1)
    sheet.append([" Sleep [hours] ", "PATIENT ID", "Pain", "DATE", "Symptoms", " Mood "])
    sheet.append(["7.25", "P002", 5, "2026-01-01", "Sore", 3])
    data = read(workbook)
    assert data.checkins == (CheckIn("P002", date(2026, 1, 1), 3, 5, Decimal("7.25"), "Sore"),)
    assert not data.issues


@pytest.mark.parametrize("missing_sheet", ["Patients", "Check-ins", "Alerts"])
def test_missing_sheet_is_a_structural_error(workbook, missing_sheet):
    del workbook[missing_sheet]
    with pytest.raises(WorkbookError, match=missing_sheet):
        read(workbook)


@pytest.mark.parametrize(
    ("sheet", "address", "new_header", "error"),
    [
        ("Check-ins", "F1", "Other", "missing columns: Symptoms"),
        ("Patients", "B1", "Patient ID", "duplicate 'Patient'"),
        ("Alerts", "B1", "Other", "missing columns: When to send it"),
    ],
)
def test_bad_column_structure(workbook, sheet, address, new_header, error):
    workbook[sheet][address] = new_header
    with pytest.raises(WorkbookError, match=error):
        read(workbook)


def test_bad_file_is_an_import_error():
    with pytest.raises(WorkbookError, match="XLSX"):
        load_workbook(BytesIO(b"this is not an Excel workbook"))


def test_invalid_keys_are_reported_without_losing_other_rows(workbook):
    rows = workbook["Check-ins"]
    rows.append(["P001", "2026-02-29", 3, 5, 7, None])
    rows.append(["P003", "2026-03-01", 2, 6, 7.5, None])
    rows.append([" ", "2026-03-01", 2, 6, 7.5, None])
    rows.append(["P001", date(2026, 3, 3), 4, 0, 8, None])
    data = read(workbook)
    assert data.checkins == (CheckIn("P001", date(2026, 3, 3), 4, 0, Decimal("8"), ""),)
    issues = {(i.sheet, i.row): i.message for i in data.issues}
    assert "Invalid Date" in issues["Check-ins", 2]
    assert "Unknown patient" in issues["Check-ins", 3]
    assert "nonblank text ID" in issues["Check-ins", 4]


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("Mood", 0),
        ("Mood", 6),
        ("Mood", True),
        ("Pain", -1),
        ("Pain", 11),
        ("Pain", 3.5),
        ("Sleep", 24.1),
        ("Sleep", "NaN"),
        ("Sleep", "seven"),
    ],
)
def test_invalid_metric_is_unavailable_but_other_fields_survive(workbook, field, invalid):
    values = {"Mood": 1, "Pain": 0, "Sleep": 0}
    values[field] = invalid
    workbook["Check-ins"].append(["P002", "2026-06-01", *values.values(), "chest pain"])
    data = read(workbook)
    record, = data.checkins
    values[field] = None
    assert (record.mood, record.pain, record.sleep) == tuple(values.values())
    assert record.symptoms == "chest pain"
    issue, = data.issues
    assert (issue.sheet, issue.row) == ("Check-ins", 2)
    assert field in issue.message


def test_formula_and_excel_error_are_reported_and_not_used_as_evidence(workbook):
    rows = workbook["Check-ins"]
    rows.append(["P002", "2026-06-01", "#VALUE!", 1, 7, '="chest pain"'])
    data = read(workbook)
    record, = data.checkins
    assert record.mood is None
    assert record.symptoms == ""
    assert len(data.issues) == 2
    assert all("Excel error or formula" in issue.message for issue in data.issues)


def test_exact_and_conflicting_duplicates_are_reported(workbook):
    rows = workbook["Check-ins"]
    for _ in range(2):
        rows.append(["P001", "2026-01-03", 3, 0, 7, None])
    rows.append(["P001", "2026-01-04", 2, 0, 6, "Fainted"])
    rows.append(["P001", "2026-01-04", 2, 0, 3, "Fainted"])
    rows.append(["P001", "2026-01-04", 2, 0, 6, "Fainted"])
    data = read(workbook)
    assert data.checkins == (
        CheckIn("P001", date(2026, 1, 3), 3, 0, Decimal("7"), ""),
        CheckIn("P001", date(2026, 1, 4), 2, 0, None, "Fainted"),
    )
    issues = {i.row: i.message for i in data.issues}
    assert "Duplicate check-in" in issues[3]
    assert set(issues) == {3, 4, 5, 6}
    assert all("withheld: sleep" in issues[r] for r in (4, 5, 6))


def test_invalid_roster_and_rule_rows_are_locatable(workbook):
    patients = workbook["Patients"]
    patients.append(["P001", "Conflicting description"])
    patients.append([None, "Missing ID"])
    workbook["Alerts"]["B2"] = None
    data = read(workbook)
    assert data.patients[0] == Patient("P001", "")
    assert len(data.patients) == 2
    assert len(data.rule_definitions) == 3
    issues = {(i.sheet, i.row): i.message for i in data.issues}
    assert "Conflicting background" in issues["Patients", 4]
    assert "nonblank text ID" in issues["Patients", 5]
    assert "both contain text" in issues["Alerts", 2]
    assert "Missing 'Pain'" in issues["Alerts", 1]
