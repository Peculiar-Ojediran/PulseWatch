"""Validated spreadsheet records shared by the importer and alert engine."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


METRIC_RANGES = {"Mood": (1, 5), "Pain": (0, 10), "Sleep": (0, 24)}


@dataclass(frozen=True)
class Patient:
    patient_id: str
    about: str = ""


@dataclass(frozen=True)
class CheckIn:
    patient_id: str
    date: date
    mood: int | None
    pain: int | None
    sleep: Decimal | None
    symptoms: str = ""


@dataclass(frozen=True)
class Issue:
    sheet: str
    row: int
    message: str


@dataclass(frozen=True)
class Dataset:
    patients: tuple[Patient, ...]
    checkins: tuple[CheckIn, ...]
    rule_definitions: tuple[tuple[str, ...], ...] = ()
    issues: tuple[Issue, ...] = ()
