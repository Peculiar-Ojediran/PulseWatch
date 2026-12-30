from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from pulsewatch.models import CheckIn, Dataset, Patient
from pulsewatch.rules import Thresholds, evaluate
from pulsewatch.simulation import next_date, simulate


PATIENT = Patient("Demo")
BASELINE = tuple(
    CheckIn("Demo", date(2026, 12, day), 4, 2, Decimal("7")) for day in (1, 2, 3)
)
LOW_SLEEP = CheckIn("Demo", date(2026, 12, 4), 4, 2, Decimal("4.5"))
NEW = CheckIn("Demo", date(2026, 12, 6), 2, 5, Decimal("4"), "I FAINTED.")


def test_four_reasons_share_one_alert_across_skipped_day_and_preserve_imported_data():
    history = BASELINE + (LOW_SLEEP,)
    original, = evaluate(Dataset((PATIENT,), history))
    scenario = simulate(original, NEW)
    assert original.alerts == ()
    assert original.checkins == history
    assert scenario.checkins == history + (NEW,)
    assert scenario.baseline == original.baseline
    assert next_date(original) == date(2026, 12, 5)
    alert, = scenario.alerts
    assert (alert.patient_id, alert.date) == ("Demo", date(2026, 12, 6))
    reasons = {reason.rule_id: reason for reason in alert.reasons}
    assert set(reasons) == {"mood", "pain", "sleep", "emergency"}
    assert reasons["mood"].delta == -2
    assert reasons["pain"].delta == 3
    assert reasons["sleep"].previous_date == date(2026, 12, 4)
    assert reasons["sleep"].previous_delta == Fraction(-5, 2)
    assert reasons["emergency"].matches == ("FAINTED",)


def test_missing_sleep_breaks_the_pair_and_blank_metrics_still_allow_emergency():
    original, = evaluate(Dataset((PATIENT,), BASELINE + (LOW_SLEEP,)))
    blank = replace(NEW, mood=None, pain=None, sleep=None)
    first = simulate(original, blank)
    alert, = first.alerts
    assert [reason.rule_id for reason in alert.reasons] == ["emergency"]
    later = simulate(first, replace(LOW_SLEEP, date=date(2026, 12, 7)))
    assert later.alerts == (alert,)
    assert later.baseline == original.baseline


def test_threshold_override_replays_only_the_scenario_and_defaults_to_the_report_settings():
    history = BASELINE + (replace(LOW_SLEEP, pain=4),)
    original, = evaluate(Dataset((PATIENT,), history), Thresholds(pain_rise=2))
    row = replace(NEW, mood=4, pain=4, sleep=None, symptoms="")
    inherited = simulate(original, row)
    assert [a.date.day for a in inherited.alerts] == [4, 6]
    modified = simulate(original, row, Thresholds(pain_rise=3))
    assert modified.alerts == ()
    assert modified.thresholds.pain_rise == 3
    assert [a.date.day for a in original.alerts] == [4]
    assert original.thresholds.pain_rise == 2


def test_empty_history_and_partial_baseline_only_trigger_emergency():
    empty, = evaluate(Dataset((PATIENT,), ()))
    assert next_date(empty) is None
    first = simulate(empty, NEW)
    assert first.baseline.dates == (NEW.date,)
    assert [r.rule_id for r in first.alerts[0].reasons] == ["emergency"]
    partial, = evaluate(Dataset((PATIENT,), BASELINE[:2]))
    third = simulate(partial, NEW)
    assert partial.baseline.mood.mean == 4
    assert third.baseline.mood.mean == Fraction(10, 3)
    assert [r.rule_id for r in third.alerts[0].reasons] == ["emergency"]


def test_next_date_handles_the_end_of_the_calendar():
    history, = evaluate(Dataset((PATIENT,), (replace(LOW_SLEEP, date=date.max),)))
    assert next_date(history) is None
    with pytest.raises(ValueError, match="date"):
        simulate(history, replace(NEW, date=date.max))


@pytest.mark.parametrize(("field", "value"), [
    ("patient_id", "Another"), ("patient_id", ""), ("patient_id", None),
    ("date", LOW_SLEEP.date), ("date", BASELINE[0].date), ("date", None),
    ("date", datetime(2026, 12, 6)), ("date", "2026-12-06"),
    ("mood", 0), ("mood", 6), ("mood", True), ("mood", "4"),
    ("pain", -1), ("pain", 11), ("pain", 2.5), ("pain", Decimal("2.5")),
    ("sleep", False), ("sleep", Decimal("NaN")), ("sleep", Decimal("Infinity")),
    ("sleep", Decimal("-0.1")), ("sleep", Decimal("24.01")), ("sleep", "7"),
    ("symptoms", 33),
])
def test_invalid_scenario_field_is_rejected(field, value):
    original, = evaluate(Dataset((PATIENT,), BASELINE + (LOW_SLEEP,)))
    with pytest.raises(ValueError, match=f"(?i){field.split('_')[0]}"):
        simulate(original, replace(NEW, **{field: value}))
