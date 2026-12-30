from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from pulsewatch.models import CheckIn, Dataset, Patient
from pulsewatch.rules import Thresholds, evaluate


def day(number):
    return date(2026, 12, number)


def checkin(number, *, patient="A", mood=None, pain=None, sleep=None, symptoms=""):
    return CheckIn(
        patient, day(number), mood, pain, None if sleep is None else Decimal(sleep), symptoms
    )


def dataset(*checkins, patients=("A",)):
    return Dataset(tuple(Patient(name) for name in patients), checkins, (), ())


def triggers(report):
    return {alert.date: {reason.rule_id for reason in alert.reasons} for alert in report.alerts}


def test_baseline_uses_first_three_actual_dates_and_counts_each_metric_per_patient():
    rows = dataset(
        checkin(14, mood=1, pain=10, sleep=2),
        checkin(5, pain=4),
        checkin(1, patient="B", mood=5, pain=9),
        checkin(3, mood=4, pain=0),
        checkin(10, mood=1, pain=3),
        patients=("B", "A", "C"),
    )
    other, report, empty = evaluate(rows)
    assert [r.patient.patient_id for r in (other, report, empty)] == ["B", "A", "C"]
    assert other.baseline.mood.mean == 5
    assert other.alerts == ()
    assert report.baseline.dates == (day(3), day(5), day(10))
    assert (report.baseline.mood.mean, report.baseline.mood.count) == (Fraction(5, 2), 2)
    assert (report.baseline.pain.mean, report.baseline.pain.count) == (Fraction(7, 3), 3)
    assert (report.baseline.sleep.mean, report.baseline.sleep.count) == (None, 0)
    assert [r.date for r in report.checkins] == [day(3), day(5), day(10), day(14)]
    assert triggers(report) == {day(14): {"pain"}}
    assert empty.baseline.dates == empty.checkins == empty.alerts == ()


def test_pain_and_mood_trigger_at_exact_threshold_and_repeat_on_next_triggering_date():
    rows = dataset(
        *(checkin(i, mood=4, pain=2) for i in (1, 2, 3)),
        checkin(4, mood=2, pain=5, symptoms="Tired"),
        checkin(5, mood=2),
    )
    report, = evaluate(rows)
    assert triggers(report) == {day(4): {"pain", "mood"}, day(5): {"mood"}}
    assert len(report.alerts) == 2
    alert = report.alerts[0]
    assert (alert.patient_id, alert.symptoms) == ("A", "Tired")
    assert {
        r.rule_id: (r.baseline, r.current, r.delta) for r in alert.reasons
    } == {"pain": (2, 5, 3), "mood": (4, 2, -2)}


def test_small_changes_and_reversed_direction_do_not_trigger():
    rows = dataset(
        checkin(1, mood=4, pain=2), checkin(2, mood=4, pain=2), checkin(3, mood=3, pain=3),
        checkin(4, mood=2, pain=5),  # Mood drop 5/3, pain rise 8/3.
        checkin(5, mood=5, pain=0),
    )
    assert evaluate(rows)[0].alerts == ()


def test_sleep_requires_two_post_baseline_records_and_never_skips_a_recorded_blank():
    rows = dataset(
        checkin(1, sleep="8.5"), checkin(2, sleep="8.5"), checkin(3, sleep=4),
        checkin(4, sleep="4.5"), checkin(6, sleep=4),
        checkin(7), checkin(8, sleep=4), checkin(9, sleep="4.5"), checkin(10, sleep="4.5"),
    )
    report, = evaluate(rows)
    assert triggers(report) == {day(6): {"sleep"}, day(9): {"sleep"}, day(10): {"sleep"}}
    reason, = report.alerts[0].reasons
    assert (reason.baseline, reason.current, reason.delta) == (7, 4, -3)
    assert (reason.previous_date, reason.previous, reason.previous_delta) == (
        day(4), Fraction(9, 2), Fraction(-5, 2)
    )


@pytest.mark.parametrize(("sleep", "expected"), [
    ("4.8333333333333333333333333333333333334", set()),
    ("4.8333333333333333333333333333333333333", {day(5)}),
])
def test_sleep_threshold_uses_exact_recurring_mean_without_prior_rounding(sleep, expected):
    rows = dataset(
        checkin(1, sleep=7), checkin(2, sleep=7), checkin(3, sleep=8),
        checkin(4, sleep=sleep), checkin(5, sleep=sleep),
    )
    report, = evaluate(rows)
    assert report.baseline.sleep.mean == Fraction(22, 3)
    assert {a.date for a in report.alerts} == expected


@pytest.mark.parametrize(("note", "matches"), [
    ("No CHEST\t  PAIN reported.", ("CHEST\t  PAIN",)),
    ("CAN’T   BREATHE", ("CAN’T   BREATHE",)),
    ("Can't\nbreathe. Then FAINTED.", ("Can't\nbreathe", "FAINTED")),
    ("felt faint and short of breath", ()),
    ("a chest painting", ()),
])
def test_emergency_matches_exact_excerpts_even_with_only_one_baseline_record(note, matches):
    report, = evaluate(dataset(checkin(1, symptoms=note)))
    if matches:
        alert, = report.alerts
        reason, = alert.reasons
        assert (alert.date, reason.rule_id, reason.symptoms, reason.matches) == (
            day(1), "emergency", note, matches
        )
    else:
        assert report.alerts == ()


def test_new_synthetic_checkin_adds_one_four_reason_alert_without_changing_baseline():
    base = [checkin(i, pain=1, mood=4, sleep=7) for i in (1, 2, 3)]
    base.append(checkin(4, sleep="4.5"))
    new = checkin(6, pain=4, mood=2, sleep="4.5", symptoms="I fainted.")
    before, = evaluate(dataset(*base))
    after, = evaluate(dataset(*base, new))
    assert before.baseline == after.baseline
    assert before.alerts == ()
    alert, = after.alerts
    assert alert.date == day(6)
    assert sorted(r.rule_id for r in alert.reasons) == ["emergency", "mood", "pain", "sleep"]
    assert after == evaluate(dataset(new, *reversed(base)))[0]


def test_threshold_configuration_changes_only_the_requested_rule():
    rows = dataset(*(checkin(i, mood=4, pain=2) for i in (1, 2, 3)), checkin(4, mood=2, pain=4))
    assert triggers(evaluate(rows)[0]) == {day(4): {"mood"}}
    report, = evaluate(rows, Thresholds(pain_rise=2))
    assert triggers(report) == {day(4): {"mood", "pain"}}
    assert report.thresholds.pain_rise == 2


@pytest.mark.parametrize("fields", [
    {"pain_rise": 0}, {"mood_drop": 5}, {"sleep_drop": Decimal("NaN")},
    {"pain_rise": True}, {"sleep_drop": -1}, {"sleep_drop": Decimal("Infinity")},
])
def test_invalid_thresholds_are_rejected(fields):
    with pytest.raises(ValueError, match=next(iter(fields))):
        Thresholds(**fields)
