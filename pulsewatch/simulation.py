"""Evaluate one later fictional check-in against a copy of a patient's history."""

from datetime import date, timedelta
from decimal import Decimal

from .models import METRIC_RANGES, CheckIn, Dataset
from .rules import PatientReport, Thresholds, evaluate


def next_date(report: PatientReport) -> date | None:
    """Suggest the day after the last check-in when it exists and is representable."""
    if not report.checkins or report.checkins[-1].date == date.max:
        return None
    return report.checkins[-1].date + timedelta(days=1)


def _validate_checkin(report: PatientReport, checkin: CheckIn) -> None:
    if checkin.patient_id != report.patient.patient_id:
        raise ValueError("Patient ID must match the selected patient.")
    if type(checkin.date) is not date:
        raise ValueError("Choose a valid check-in date.")
    if report.checkins and checkin.date <= report.checkins[-1].date:
        raise ValueError("The simulation date must follow the latest check-in.")
    if not isinstance(checkin.symptoms, str):
        raise ValueError("Symptoms must be text.")

    for field, (low, high) in METRIC_RANGES.items():
        value = getattr(checkin, field.lower())
        if value is None:
            continue
        # bool is an int subclass. Only sleep also permits a finite decimal.
        valid_type = type(value) is int or (
            field == "Sleep" and isinstance(value, Decimal) and value.is_finite()
        )
        if not valid_type or not low <= value <= high:
            kind = "a number" if field == "Sleep" else "an integer"
            raise ValueError(f"{field} must be {kind} from {low} to {high}, or blank.")


def simulate(
    report: PatientReport, checkin: CheckIn, thresholds: Thresholds | None = None
) -> PatientReport:
    """Re-evaluate the selected patient's entire scenario, including any rule overrides."""
    if not isinstance(checkin, CheckIn):
        raise ValueError("The simulation requires a check-in.")
    _validate_checkin(report, checkin)
    if thresholds is None:
        thresholds = report.thresholds
    if not isinstance(thresholds, Thresholds):
        raise ValueError("Use validated simulation thresholds.")
    scenario = Dataset((report.patient,), report.checkins + (checkin,))
    return evaluate(scenario, thresholds)[0]
