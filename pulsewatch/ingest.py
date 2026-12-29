"""Read the synthetic workbook. Rule descriptions are kept for display only."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from os import PathLike
from typing import BinaryIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

from .models import CheckIn, Dataset, Issue, Patient


class WorkbookError(ValueError):
    """The file cannot be read as a workbook with the required structure."""


_HEADERS = {
    "Patients": {
        "Patient": ("patient", "patient id"),
        "About them": ("about them",),
    },
    "Check-ins": {
        "Patient": ("patient", "patient id"),
        "Date": ("date", "check in date"),
        "Mood": ("mood",),
        "Pain": ("pain",),
        "Sleep": ("sleep", "sleep hours"),
        "Symptoms": ("symptoms",),
    },
    "Alerts": {
        "Alert": ("alert", "rule"),
        "When to send it": ("when to send it", "description"),
    },
}
_RULE_NAMES = ("Pain", "Mood", "Sleep", "Emergency words")
_METRIC_RANGES = {"Mood": (1, 5), "Pain": (0, 10), "Sleep": (0, 24)}


def _label(value: object) -> str:
    return re.sub(r"[\W_]+", " ", str(value).casefold()).strip()


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _rows(sheet, schema: str, issues: list[Issue]) -> Iterator[tuple[int, dict]]:
    rows = enumerate(sheet.iter_rows(), start=1)
    headers = next((cells for _, cells in rows if any(not _blank(c.value) for c in cells)), ())
    aliases = {alias: key for key, names in _HEADERS[schema].items() for alias in names}
    columns = {}
    for index, cell in enumerate(headers):
        # Parentheses contain units or scales, e.g. "Mood (1 to 5)".
        label = re.split(r"[\[(]", str(cell.value), maxsplit=1)[0]
        field = aliases.get(_label(label))
        if field:
            if field in columns:
                raise WorkbookError(f"{sheet.title} has duplicate '{field}' columns.")
            columns[field] = index
    missing = [field for field in _HEADERS[schema] if field not in columns and field != "About them"]
    if missing:
        raise WorkbookError(f"{sheet.title} is missing columns: {', '.join(missing)}.")

    for number, cells in rows:
        if all(_blank(c.value) for c in cells):
            continue
        values = {}
        for field, index in columns.items():
            cell = cells[index] if index < len(cells) else None
            if cell is not None and cell.data_type in {"e", "f"}:
                issues.append(Issue(sheet.title, number, f"{field} contains an Excel error or formula; value unavailable."))
                values[field] = None
            else:
                values[field] = cell.value if cell is not None else None
        yield number, values


def _patient_id(value: object, sheet: str, row: int, issues: list[Issue]) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    issues.append(Issue(sheet, row, "Patient must be a nonblank text ID."))
    return None


def _optional_text(value: object, field: str, sheet: str, row: int, issues: list[Issue]) -> str:
    if isinstance(value, str):
        return value.strip()
    if value is not None:
        issues.append(Issue(sheet, row, f"{field} must be text; value unavailable."))
    return ""


def _patients(sheet, issues: list[Issue]) -> dict[str, Patient]:
    patients = {}
    for number, row in _rows(sheet, "Patients", issues):
        patient_id = _patient_id(row["Patient"], sheet.title, number, issues)
        if patient_id is None:
            continue
        about = _optional_text(row.get("About them"), "About them", sheet.title, number, issues)
        previous = patients.get(patient_id)
        if previous is not None:
            message = f"Duplicate patient ID '{patient_id}'."
            if previous.about != about:
                about = ""
                message += " Conflicting background withheld."
            issues.append(Issue(sheet.title, number, message))
        patients[patient_id] = Patient(patient_id, about)
    return patients


def _date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    return None


def _metric(value: object, field: str, sheet: str, row: int, issues: list[Issue]) -> int | Decimal | None:
    if _blank(value):
        return None
    low, high = _METRIC_RANGES[field]
    try:
        numeric = Decimal(str(value).strip())
        if numeric.is_finite() and low <= numeric <= high:
            if field == "Sleep":
                return numeric
            if numeric == numeric.to_integral_value():
                return int(numeric)
    except InvalidOperation:
        pass
    kind = "a number" if field == "Sleep" else "an integer"
    issues.append(Issue(sheet, row, f"{field} must be {kind} from {low} to {high}; value unavailable."))
    return None


def _deduplicate(entries: list[tuple[int, CheckIn]], sheet: str, issues: list[Issue]) -> CheckIn:
    """Keep agreed fields and withhold conflicts, preserving the actual check-in date."""
    _, first = entries[0]
    if len(entries) == 1:
        return first
    key = f"{first.patient_id} on {first.date.isoformat()}"
    withheld = {
        field: "" if field == "symptoms" else None
        for field in ("mood", "pain", "sleep", "symptoms")
        if len({getattr(checkin, field) for _, checkin in entries}) > 1
    }
    if withheld:
        message = f"Conflicting check-ins for {key}; withheld: {', '.join(withheld)}."
        issues.extend(Issue(sheet, row, message) for row, _ in entries)
        return replace(first, **withheld)
    issues.extend(Issue(sheet, row, f"Duplicate check-in for {key} ignored.") for row, _ in entries[1:])
    return first


def _checkins(sheet, patients: dict[str, Patient], issues: list[Issue]) -> tuple[CheckIn, ...]:
    by_key = defaultdict(list)
    for number, row in _rows(sheet, "Check-ins", issues):
        patient_id = _patient_id(row["Patient"], sheet.title, number, issues)
        day = _date(row["Date"])
        if day is None:
            issues.append(Issue(sheet.title, number, "Invalid Date; use an Excel date or YYYY-MM-DD."))
        if patient_id is not None and patient_id not in patients:
            issues.append(Issue(sheet.title, number, f"Unknown patient ID '{patient_id}'."))
        if patient_id not in patients or day is None:
            continue
        ratings = {
            field.lower(): _metric(row[field], field, sheet.title, number, issues)
            for field in _METRIC_RANGES
        }
        symptoms = _optional_text(row["Symptoms"], "Symptoms", sheet.title, number, issues)
        record = CheckIn(patient_id=patient_id, date=day, symptoms=symptoms, **ratings)
        by_key[patient_id, day].append((number, record))
    return tuple(_deduplicate(by_key[key], sheet.title, issues) for key in sorted(by_key))


def _definitions(sheet, issues: list[Issue]) -> tuple[tuple[str, str], ...]:
    definitions = []
    names = set()
    for number, row in _rows(sheet, "Alerts", issues):
        name, description = row["Alert"], row["When to send it"]
        if any(not isinstance(value, str) or not value.strip() for value in (name, description)):
            issues.append(Issue(sheet.title, number, "Alert and When to send it must both contain text."))
            continue
        normalized = _label(name)
        if normalized in names:
            issues.append(Issue(sheet.title, number, f"Duplicate alert definition: {name}."))
        names.add(normalized)
        definitions.append((name.strip(), description.strip()))
    for name in _RULE_NAMES:
        if _label(name) not in names:
            issues.append(Issue(sheet.title, 1, f"Missing '{name}' rule description."))
    return tuple(definitions)


def load_workbook(source: str | PathLike | BinaryIO) -> Dataset:
    """Load an XLSX file or seekable binary stream, with row-level validation issues.

    Invalid patient/date keys cannot identify a check-in and are excluded. A valid
    key is retained even when individual metric answers are blank or malformed.
    Conflicting duplicates lose only disputed fields, so a known check-in still
    occupies its place in the first three dates and in consecutive sleep comparisons.
    """
    try:
        workbook = openpyxl.load_workbook(source, read_only=True, keep_links=False)
        try:
            sheets = {}
            for schema in _HEADERS:
                matches = [name for name in workbook.sheetnames if _label(name) == _label(schema)]
                if len(matches) != 1:
                    raise WorkbookError(f"Expected one '{schema}' worksheet, found {len(matches)}.")
                sheets[schema] = workbook[matches[0]]
            issues: list[Issue] = []
            patients = _patients(sheets["Patients"], issues)
            checkins = _checkins(sheets["Check-ins"], patients, issues)
            definitions = _definitions(sheets["Alerts"], issues)
            return Dataset(tuple(patients.values()), checkins, definitions, tuple(issues))
        finally:
            workbook.close()
    except WorkbookError:
        raise
    except (OSError, InvalidFileException, BadZipFile, KeyError, ParseError, ValueError, EOFError) as exc:
        raise WorkbookError(f"Could not read XLSX workbook: {exc}") from exc
