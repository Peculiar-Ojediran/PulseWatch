"""Shared display conventions for the CLI and dashboard."""

from decimal import Decimal
from fractions import Fraction


DISCLAIMER = "Hackathon prototype. Not a medical device. It gives no medical advice and uses made-up data only."
RULE_LABELS = {"pain": "Pain", "mood": "Mood", "sleep": "Sleep", "emergency": "Emergency words"}


def display(value: Fraction | Decimal | int | None, *, signed: bool = False) -> str:
    if value is None:
        return "missing"
    if isinstance(value, Fraction):
        value = Decimal(value.numerator) / Decimal(value.denominator)
    return format(value, "+.2f" if signed else ".2f")
