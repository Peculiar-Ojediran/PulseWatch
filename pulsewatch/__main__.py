"""Read a synthetic workbook and inspect the deterministic alert evidence."""

import argparse
import sys
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

from .ingest import load_workbook
from .rules import PatientReport, Thresholds, evaluate


DISCLAIMER = "Hackathon prototype. Not a medical device. It gives no medical advice and uses made-up data only."


def display(value: Fraction | Decimal | int | None, *, signed: bool = False) -> str:
    if value is None:
        return "missing"
    if isinstance(value, Fraction):
        value = Decimal(value.numerator) / Decimal(value.denominator)
    return format(value, "+.2f" if signed else ".2f")


def show_detail(report: PatientReport) -> None:
    baseline = report.baseline
    dates = ", ".join(map(str, baseline.dates)) or "none"
    print(f"\n{report.patient.patient_id} | Baseline check-ins: {dates}")
    metrics = ("mood", "pain", "sleep")
    for name in metrics:
        metric = getattr(baseline, name)
        print(f"  {name.capitalize()}: {display(metric.mean)} (n={metric.count})")

    alerts = {alert.date: alert for alert in report.alerts}
    print("\nDate        Mood    Pain    Sleep (h)    Result")
    for row in report.checkins:
        alert = alerts.get(row.date)
        status = ", ".join(reason.rule_id for reason in alert.reasons) if alert else "No alert"
        print(f"{row.date}  {display(row.mood):<7} {display(row.pain):<7} "
              f"{display(row.sleep):<12} {status}")
        if row.date not in baseline.dates:
            changes = []
            for name in metrics:
                value = getattr(row, name)
                mean = getattr(baseline, name).mean
                change = None if value is None or mean is None else Fraction(value) - mean
                changes.append(f"{name} {display(change, signed=True)}")
            print("  Change from baseline: " + ", ".join(changes))
        if alert:
            if alert.symptoms:
                print(f"  Symptom note: {alert.symptoms!r}")
            for reason in alert.reasons:
                if reason.rule_id == "emergency":
                    print("  Matched in symptoms: " + ", ".join(map(repr, reason.matches)))
                else:
                    print(f"  {reason.rule_id.capitalize()}: baseline {display(reason.baseline)}, "
                          f"current {display(reason.current)}, change {display(reason.delta, signed=True)}")
                if reason.rule_id == "sleep":
                    print(f"  Previous check-in {reason.previous_date}: sleep {display(reason.previous)} h, "
                          f"change {display(reason.previous_delta, signed=True)} h")


def decimal_argument(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError("expected a number") from error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path, help="path to a synthetic .xlsx workbook")
    parser.add_argument("--patient", metavar="ID", help="show all check-ins and evidence for this patient")
    defaults = Thresholds()
    parser.add_argument("--pain-rise", type=decimal_argument, default=defaults.pain_rise)
    parser.add_argument("--mood-drop", type=decimal_argument, default=defaults.mood_drop)
    parser.add_argument("--sleep-drop", type=decimal_argument, default=defaults.sleep_drop)
    args = parser.parse_args(argv)
    try:
        thresholds = Thresholds(pain_rise=args.pain_rise, mood_drop=args.mood_drop, sleep_drop=args.sleep_drop)
        dataset = load_workbook(args.workbook)
    except (OSError, ValueError) as error:
        parser.exit(2, f"pulsewatch: {error}\n")

    reports = evaluate(dataset, thresholds)
    print(DISCLAIMER)
    print(f"\n{args.workbook.name} | {len(reports)} patients | {len(dataset.checkins)} check-ins")
    print(f"Thresholds: pain rise {thresholds.pain_rise}, mood drop {thresholds.mood_drop}, "
          f"sleep drop {thresholds.sleep_drop} hours on two successive post-baseline check-ins")
    print(f"Validation issues: {len(dataset.issues)}")
    for issue in dataset.issues:
        print(f"  {issue.sheet} row {issue.row}: {issue.message}", file=sys.stderr)

    all_alerts = [alert for report in reports for alert in report.alerts]
    affected = sum(bool(report.alerts) for report in reports)
    reasons = sum(len(alert.reasons) for alert in all_alerts)
    print(f"{len(all_alerts)} alerts across {affected} patients | {reasons} rule triggers\n")
    print("Patient  Latest check-in  Status")
    for report in reports:
        latest = str(report.checkins[-1].date) if report.checkins else "none"
        status = f"Alerts ({len(report.alerts)})" if report.alerts else "No alerts"
        print(f"{report.patient.patient_id:<8} {latest:<16} {status}")
    if args.patient:
        selected = next((report for report in reports if report.patient.patient_id == args.patient), None)
        if selected is None:
            parser.exit(2, f"pulsewatch: unknown patient {args.patient!r}\n")
        show_detail(selected)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
