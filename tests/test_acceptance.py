"""Acceptance cases from the supplied design (pp. 4–5) and original workbook."""

from datetime import date
from fractions import Fraction
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook as open_excel

from pulsewatch.ingest import load_workbook
from pulsewatch.rules import evaluate


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample.xlsx"

# Expected from the design, independently of the checks and formulas in the engine.
EXPECTED = {
    ("P003", date(2026, 12, 5)): {"pain"},
    ("P003", date(2026, 12, 6)): {"pain"},
    ("P005", date(2026, 12, 5)): {"mood", "sleep"},
    ("P005", date(2026, 12, 6)): {"mood"},
    ("P007", date(2026, 12, 6)): {"pain"},
    ("P008", date(2026, 12, 6)): {"sleep"},
    ("P009", date(2026, 12, 4)): {"mood"},
    ("P010", date(2026, 12, 2)): {"emergency"},
}


def test_supplied_workbook_matches_all_sample_outcomes():
    dataset = load_workbook(SAMPLE)
    assert not dataset.issues
    assert len(dataset.patients) == 10
    assert len(dataset.checkins) == 69
    reports = evaluate(dataset)

    assert len(reports) == 10
    assert {r.patient.patient_id for r in reports if not r.alerts} == {
        "P001", "P002", "P004", "P006"
    }
    assert sum(bool(r.alerts) for r in reports) == 6
    alerts = [alert for report in reports for alert in report.alerts]
    assert len(alerts) == 8
    assert sum(len(alert.reasons) for alert in alerts) == 9
    assert {
        (alert.patient_id, alert.date): {reason.rule_id for reason in alert.reasons}
        for alert in alerts
    } == EXPECTED


def test_sample_evidence_matches_the_checkins_that_triggered():
    reports = {r.patient.patient_id: r for r in evaluate(load_workbook(SAMPLE))}

    p005 = reports["P005"]
    assert p005.baseline.sleep.mean == Fraction(22, 3)
    combined = next(a for a in p005.alerts if a.date == date(2026, 12, 5))
    reasons = {r.rule_id: r for r in combined.reasons}
    mood = reasons["mood"]
    assert (mood.baseline, mood.current, mood.delta) == (4, 2, -2)
    sleep = reasons["sleep"]
    assert sleep.previous_date == date(2026, 12, 4)
    assert sleep.previous == sleep.current == Fraction(9, 2)
    assert sleep.previous_delta == sleep.delta == Fraction(-17, 6)

    # Dec 5 has no row, so the Dec 6 alert references the Dec 4 check-in.
    skipped_day = reports["P008"].alerts[0].reasons[0]
    assert skipped_day.previous_date == date(2026, 12, 4)
    assert skipped_day.previous == Fraction(9, 2)
    assert skipped_day.baseline == 7
    assert skipped_day.current == 4
    assert reports["P009"].baseline.mood.count == 2

    emergency = reports["P010"].alerts[0]
    assert emergency.reasons[0].matches == ("Fainted",)
    assert emergency.symptoms == "Fainted in the kitchen this morning"


def test_new_fictional_checkin_preserves_baseline_and_prior_alerts():
    """A new symptom-only check-in for a previously non-alerting patient."""
    original = evaluate(load_workbook(SAMPLE))
    workbook = open_excel(SAMPLE)
    workbook["Check-ins"].append(
        ["P001", "2026-12-08", None, None, None, "I FAINTED this morning."]
    )
    updated = BytesIO()
    workbook.save(updated)
    workbook.close()
    updated.seek(0)

    dataset = load_workbook(updated)
    assert not dataset.issues
    assert len(dataset.checkins) == 70
    reports = evaluate(dataset)
    assert {r.patient.patient_id: r.baseline for r in reports} == {
        r.patient.patient_id: r.baseline for r in original
    }
    actual = {
        (a.patient_id, a.date): {reason.rule_id for reason in a.reasons}
        for report in reports
        for a in report.alerts
    }
    assert actual == {**EXPECTED, ("P001", date(2026, 12, 8)): {"emergency"}}
