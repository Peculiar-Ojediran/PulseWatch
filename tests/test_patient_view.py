from datetime import date
from decimal import Decimal

from pulsewatch.models import CheckIn, Dataset, Patient
from pulsewatch.patient_view import _skipped_dates, trend_figure
from pulsewatch.rules import evaluate


def test_chart_distinguishes_missing_answers_and_skipped_dates():
    days = [date(2026, 12, n) for n in (1, 2, 3, 4, 5, 7)]
    rows = tuple(
        CheckIn("PX", day, None, 4, Decimal(hours) if hours is not None else None,
                "Fainted" if index == 0 else "")
        for index, (day, hours) in enumerate(zip(days, ["7", None, "7", "4.5", "4", "4"]))
    )
    report, = evaluate(Dataset((Patient("PX"),), rows))
    figure = trend_figure(report, "sleep")
    trace, = figure.data
    missing_day = date(2026, 12, 6)
    assert list(trace.x) == [*days[:-1], missing_day, days[-1]]
    assert list(trace.y) == [7, None, 7, 4.5, 4, None, 4]
    assert trace.connectgaps is False
    assert trace.customdata[1] == "No alert"  # A recorded check-in with a blank answer.
    assert trace.customdata[-2] == "No check-in"
    assert _skipped_dates(rows) == ["2026-12-06"]
    assert list(trace.marker.symbol) == ["diamond", "circle", "circle", "circle", "diamond", "circle", "diamond"]
    assert trace.customdata[0] == "Alert · Emergency phrase match"
    assert trace.customdata[-1] == "Alert · Consecutive sleep drop"
    baseline_line, = figure.layout.shapes
    assert baseline_line.y0 == baseline_line.y1 == 7
    assert baseline_line.line.dash == "dash"

    mood = trend_figure(report, "mood", selected=days[0])
    assert mood.layout.shapes == ()
    assert all(value is None for value in mood.data[0].y)
    assert mood.layout.annotations[0].text == "No mood answers"


def test_chart_bounds_work_for_long_intervals_without_inventing_daily_measurements():
    rows = (
        CheckIn("PX", date(2000, 1, 1), 3, 1, None),
        CheckIn("PX", date(2026, 12, 31), 4, 0, None),
    )
    report, = evaluate(Dataset((Patient("PX"),), rows))
    trace, = trend_figure(report, "mood").data
    assert list(trace.y) == [3, None, 4]
    assert _skipped_dates(rows) == ["2000-01-02 to 2026-12-30"]


def test_one_checkin_uses_one_date_label_and_the_full_rating_scale():
    day = date(2026, 12, 1)
    row = CheckIn("PX", day, 5, 0, Decimal("24"))
    report, = evaluate(Dataset((Patient("PX"),), (row,)))
    for metric, bounds in (("mood", (1, 5)), ("pain", (0, 10)), ("sleep", (0, 24))):
        figure = trend_figure(report, metric, day)
        assert figure.layout.xaxis.tickvals == (day,)
        assert figure.layout.yaxis.range == bounds
        baseline, selected = figure.layout.shapes
        assert selected.x0 == selected.x1 == day
        assert baseline.y0 == baseline.y1 == getattr(row, metric)


def test_selection_of_a_recorded_blank_does_not_create_a_measurement_or_label_skipped_days():
    first, last = date(2025, 12, 2), date(2026, 12, 2)
    rows = (CheckIn("PX", first, 4, 0, Decimal("7")), CheckIn("PX", last, 1, 0, None))
    report, = evaluate(Dataset((Patient("PX"),), rows))
    figure = trend_figure(report, "sleep", last)
    assert figure.layout.xaxis.tickvals == (first, last)
    assert "%Y" in figure.layout.xaxis.tickformat
    assert figure.data[0].y == (7, None, None)
    assert figure.layout.shapes[-1].x0 == last
    assert figure.layout.shapes[-1].x1 == last
