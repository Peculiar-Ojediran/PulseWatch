"""Streamlit review of a single patient's check-ins and rule evidence."""

from datetime import date, timedelta
from fractions import Fraction
from html import escape

import plotly.graph_objects as go
import streamlit as st

from .alert_view import open_review
from .models import METRIC_RANGES, CheckIn
from .presentation import RULE_LABELS, display
from .rules import Alert, PatientReport, Thresholds


METRICS = {"mood": "Mood", "pain": "Pain", "sleep": "Sleep (hours)"}
REASON_LABELS = {
    "mood": "Mood drop",
    "pain": "Pain rise",
    "sleep": "Consecutive sleep drop",
    "emergency": "Emergency phrase match",
}


def _result(alert: Alert | None) -> str:
    if alert is None:
        return "No alert"
    return "Alert · " + ", ".join(REASON_LABELS[r.rule_id] for r in alert.reasons)


def _skipped_dates(checkins: tuple[CheckIn, ...]) -> list[str]:
    """Describe gaps between known records without constructing daily records."""
    gaps = []
    for previous, current in zip(checkins, checkins[1:]):
        if (current.date - previous.date).days > 1:
            first = previous.date + timedelta(days=1)
            last = current.date - timedelta(days=1)
            gaps.append(str(first) if first == last else f"{first} to {last}")
    return gaps


def _date_ticks(checkins: tuple[CheckIn, ...]) -> list[date]:
    """Label real check-ins, leaving space between dates on a small chart."""
    if len(checkins) <= 2:
        return [row.date for row in checkins]
    first, last = checkins[0].date, checkins[-1].date
    spacing = (last - first) / 4
    ticks = [first]
    for row in checkins[1:-1]:
        if row.date - ticks[-1] >= spacing and last - row.date >= spacing:
            ticks.append(row.date)
    return [*ticks, last]


def trend_figure(report: PatientReport, metric: str, selected: date | None = None) -> go.Figure:
    alerts = {alert.date: alert for alert in report.alerts}
    dates = []
    values = []
    results = []
    previous: date | None = None
    for row in report.checkins:
        if previous is not None and (row.date - previous).days > 1:
            # A null separator breaks the line across an unobserved interval.
            dates.append(previous + timedelta(days=1))
            values.append(None)
            results.append("No check-in")
        dates.append(row.date)
        value = getattr(row, metric)
        values.append(None if value is None else float(value))
        results.append(_result(alerts.get(row.date)))
        previous = row.date

    figure = go.Figure(go.Scatter(
        x=dates,
        y=values,
        customdata=results,
        mode="lines+markers",
        connectgaps=False,
        cliponaxis=False,
        line={"color": "#147D75", "width": 2.5},
        marker={
            "size": [10 if day in alerts else 7 for day in dates],
            "symbol": ["diamond" if day in alerts else "circle" for day in dates],
            "color": ["#AA620D" if day in alerts else "#147D75" for day in dates],
        },
        hovertemplate="%{x|%Y-%m-%d}<br>" + METRICS[metric] + " %{y:.2f}<br>%{customdata}<extra></extra>",
    ))
    mean = getattr(report.baseline, metric).mean
    if mean is not None:
        figure.add_hline(y=float(mean), line_dash="dash", line_color="#667788", line_width=1.5, layer="below")
    ticks = _date_ticks(report.checkins)
    tick_format = "%b %d<br>%Y" if ticks and ticks[0].year != ticks[-1].year else "%b %d"
    has_answers = any(value is not None for value in values)
    if has_answers and selected is not None and any(row.date == selected for row in report.checkins):
        figure.add_vline(x=selected, line_color="#147D75", line_width=2, layer="below")
    figure.update_layout(
        title={"text": METRICS[metric], "font": {"size": 16}},
        showlegend=False,
        height=205,
        margin={"l": 32, "r": 10, "t": 40, "b": 32},
        xaxis={
            "type": "date", "tickmode": "array", "tickvals": ticks, "tickformat": tick_format,
            "showgrid": False, "automargin": True, "fixedrange": True,
        },
        yaxis={
            "range": METRIC_RANGES[metric.capitalize()], "dtick": {"mood": 1, "pain": 2, "sleep": 6}[metric],
            "gridcolor": "rgba(110,135,145,0.18)", "fixedrange": True,
        },
    )
    if not has_answers:
        figure.update_xaxes(visible=False)
        figure.update_yaxes(visible=False)
        figure.add_annotation(
            x=0.5, y=0.5, xref="paper", yref="paper",
            text=f"No {metric} answers", showarrow=False,
        )
    return figure


def render_comparison(report: PatientReport, row: CheckIn) -> None:
    for column, (name, label) in zip(st.columns(3), METRICS.items()):
        baseline = getattr(report.baseline, name)
        current = getattr(row, name)
        delta = None if current is None or baseline.mean is None else Fraction(current) - baseline.mean
        usual = display(baseline.mean) if baseline.mean is not None else "Unavailable"
        with column.container(border=True, gap="xxsmall"):
            st.metric(
                label,
                display(current) if current is not None else "Missing",
                delta=f"{display(delta, signed=True)} vs baseline" if delta is not None else None,
                delta_color="off",
            )
            count = baseline.count
            st.caption(f"Baseline {usual} · {count} {'answer' if count == 1 else 'answers'}")


def render_evidence(
    row: CheckIn, alert: Alert | None, thresholds: Thresholds, *, allow_review: bool = True
) -> None:
    if alert is None:
        st.caption("No alert for this check-in.")
    else:
        limits = {
            "mood": f"drop of at least {thresholds.mood_drop}",
            "pain": f"rise of at least {thresholds.pain_rise}",
            "sleep": f"drop of at least {thresholds.sleep_drop} h on two consecutive check-ins",
        }
        with st.container(border=True, gap="xsmall", key="evidence"):
            st.subheader("Alert evidence", anchor=False)
            for reason in alert.reasons:
                if reason.rule_id == "emergency":
                    st.warning(REASON_LABELS["emergency"])
                    st.text("Matched text: " + ", ".join(reason.matches))
                    continue
                unit = " h" if reason.rule_id == "sleep" else ""
                st.write(
                    f"**{REASON_LABELS[reason.rule_id]}**  ·  "
                    f"{display(reason.baseline)}{unit} baseline to {display(reason.current)}{unit} "
                    f"({display(reason.delta, signed=True)}{unit})  ·  "
                    f"Rule requires a {limits[reason.rule_id]}."
                )
                if reason.rule_id == "sleep":
                    st.write(
                        f"Previous check-in {reason.previous_date} · Sleep {display(reason.previous)} h "
                        f"· Change {display(reason.previous_delta, signed=True)} h"
                    )
            if allow_review:
                st.button("Review alert email", icon=":material/mail:", on_click=open_review, args=(alert,))
    if row.symptoms:
        with st.container(gap="xxsmall"):
            st.caption("Reported symptoms")
            st.text(row.symptoms)


def render_patient(report: PatientReport) -> None:
    with st.container(gap="xxsmall"):
        st.html(f"<h1>Patient {escape(report.patient.patient_id)}</h1>")
        if report.patient.about:
            st.text(report.patient.about)
    if not report.checkins:
        st.info("This patient has no check-ins in the workbook.")
        return

    rows = {row.date: row for row in report.checkins}
    dates = list(rows)
    alerts = {alert.date: alert for alert in report.alerts}
    default_date = next(iter(alerts), dates[-1])
    if st.session_state.get("detail_date") not in rows:
        st.session_state["detail_date"] = default_date
    selected = st.selectbox(
        "Check-in date",
        dates,
        key="detail_date",
        format_func=lambda day: f"{day.isoformat()} · {_result(alerts.get(day))}",
    )
    st.caption("Baseline window: " + ", ".join(map(str, report.baseline.dates)))
    if selected in report.baseline.dates:
        st.caption("This check-in contributes to the baseline. The emergency phrase rule applies on these dates.")
    render_comparison(report, rows[selected])
    render_evidence(rows[selected], alerts.get(selected), report.thresholds)

    with st.container(gap="xxsmall"):
        st.subheader("Measurement trends", anchor=False)
        st.caption("Vertical line for the selected date · Dashed baseline · Amber diamonds on alert dates")
    for column, name in zip(st.columns(3), METRICS):
        column.plotly_chart(trend_figure(report, name, selected), width="stretch", config={"displayModeBar": False})

    st.subheader("Check-in history", anchor=False)
    gaps = _skipped_dates(report.checkins)
    if gaps:
        st.caption("Dates with no check-in: " + ", ".join(gaps))
    history = []
    for row in report.checkins:
        entry = {"Date": row.date.isoformat()}
        for name, label in METRICS.items():
            measurement = getattr(row, name)
            entry[label] = display(measurement) if measurement is not None else "Missing"
        alert = alerts.get(row.date)
        entry["Result"] = [RULE_LABELS[r.rule_id] for r in alert.reasons] if alert else ["No alert"]
        entry["Symptoms"] = row.symptoms or "No note"
        history.append(entry)
    st.dataframe(
        history, hide_index=True,
        column_config={
            "Date": st.column_config.TextColumn(width=114),
            "Mood": st.column_config.TextColumn(width="small"),
            "Pain": st.column_config.TextColumn(width="small"),
            "Sleep (hours)": st.column_config.TextColumn(width=111),
            "Result": st.column_config.MultiselectColumn(
                "Alert rules", width=200, options=["No alert", *RULE_LABELS.values()],
                color=["gray", "primary", "primary", "primary", "orange"],
            ),
        },
    )
