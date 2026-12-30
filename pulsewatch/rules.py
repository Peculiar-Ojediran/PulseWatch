"""Deterministic alert rules from section 4 of the PulseWatch design."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from .models import CheckIn, Dataset, Patient


BASELINE_SIZE = 3
# Search the original note so each match can be traced to the text the patient entered.
_EMERGENCY_PHRASES = re.compile(
    r"\b(?:chest\s+pain|can['‘’]t\s+breathe|fainted)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class Thresholds:
    """Minimum changes specified by the supplied alert rules (design section 4)."""

    pain_rise: int | Decimal = 3
    mood_drop: int | Decimal = 2
    sleep_drop: int | Decimal = Decimal("2.5")

    def __post_init__(self) -> None:
        for name, maximum in (("pain_rise", 10), ("mood_drop", 4), ("sleep_drop", 24)):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
                raise ValueError(f"{name} must be an integer or Decimal")
            if isinstance(value, Decimal) and not value.is_finite():
                raise ValueError(f"{name} must be finite")
            if not 0 < value <= maximum:
                raise ValueError(f"{name} must be greater than 0 and at most {maximum}")


@dataclass(frozen=True)
class MetricBaseline:
    mean: Fraction | None
    count: int


@dataclass(frozen=True)
class Baseline:
    patient_id: str
    dates: tuple[date, ...]
    mood: MetricBaseline
    pain: MetricBaseline
    sleep: MetricBaseline


@dataclass(frozen=True)
class Reason:
    """Differences use observed value minus baseline, including for drops."""

    rule_id: str
    baseline: Fraction | None = None
    current: Fraction | None = None
    delta: Fraction | None = None
    previous: Fraction | None = None
    previous_delta: Fraction | None = None
    previous_date: date | None = None
    symptoms: str = ""
    matches: tuple[str, ...] = ()


@dataclass(frozen=True)
class Alert:
    patient_id: str
    date: date
    reasons: tuple[Reason, ...]
    symptoms: str


@dataclass(frozen=True)
class PatientReport:
    patient: Patient
    baseline: Baseline
    checkins: tuple[CheckIn, ...]
    alerts: tuple[Alert, ...]
    thresholds: Thresholds = Thresholds()


def _metric_baseline(values: Iterable[int | Decimal | None]) -> MetricBaseline:
    observed = [Fraction(value) for value in values if value is not None]
    mean = sum(observed, Fraction(0)) / len(observed) if observed else None
    return MetricBaseline(mean, len(observed))


def _reasons(
    checkins: tuple[CheckIn, ...], index: int, baseline: Baseline, thresholds: Thresholds
) -> Iterable[Reason]:
    row = checkins[index]
    matches = tuple(match.group() for match in _EMERGENCY_PHRASES.finditer(row.symptoms))
    if matches:
        yield Reason("emergency", symptoms=row.symptoms, matches=matches)

    if index < BASELINE_SIZE:
        return

    if row.pain is not None and baseline.pain.mean is not None:
        current = Fraction(row.pain)
        delta = current - baseline.pain.mean
        if delta >= thresholds.pain_rise:
            yield Reason("pain", baseline.pain.mean, current, delta)

    if row.mood is not None and baseline.mood.mean is not None:
        current = Fraction(row.mood)
        delta = current - baseline.mood.mean
        if -delta >= thresholds.mood_drop:
            yield Reason("mood", baseline.mood.mean, current, delta)

    # The first post-baseline row has no post-baseline predecessor.
    if index == BASELINE_SIZE or baseline.sleep.mean is None or row.sleep is None:
        return
    previous_row = checkins[index - 1]
    if previous_row.sleep is None:
        return
    previous = Fraction(previous_row.sleep)
    current = Fraction(row.sleep)
    previous_delta = previous - baseline.sleep.mean
    delta = current - baseline.sleep.mean
    if -previous_delta >= thresholds.sleep_drop and -delta >= thresholds.sleep_drop:
        yield Reason(
            "sleep", baseline.sleep.mean, current, delta,
            previous=previous, previous_delta=previous_delta, previous_date=previous_row.date,
        )


def evaluate(dataset: Dataset, thresholds: Thresholds = Thresholds()) -> tuple[PatientReport, ...]:
    """Evaluate validated check-ins and return a report for every patient in roster order."""
    grouped: dict[str, list[CheckIn]] = defaultdict(list)
    for row in dataset.checkins:
        grouped[row.patient_id].append(row)

    reports = []
    for patient in dataset.patients:
        checkins = tuple(sorted(grouped[patient.patient_id], key=lambda row: row.date))
        window = checkins[:BASELINE_SIZE]
        baseline = Baseline(
            patient_id=patient.patient_id,
            dates=tuple(row.date for row in window),
            mood=_metric_baseline(row.mood for row in window),
            pain=_metric_baseline(row.pain for row in window),
            sleep=_metric_baseline(row.sleep for row in window),
        )
        alerts = []
        for index, row in enumerate(checkins):
            reasons = tuple(_reasons(checkins, index, baseline, thresholds))
            if reasons:
                alerts.append(Alert(patient.patient_id, row.date, reasons, row.symptoms))
        reports.append(PatientReport(patient, baseline, checkins, tuple(alerts), thresholds))
    return tuple(reports)
