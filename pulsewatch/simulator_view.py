"""Preview one fictional check-in without changing the active review."""

from datetime import date
from decimal import Decimal

import streamlit as st

from .models import METRIC_RANGES, CheckIn
from .patient_view import render_comparison, render_evidence
from .presentation import RULE_LABELS, display
from .rules import BASELINE_SIZE, PatientReport, Thresholds
from .simulation import next_date, simulate


def _set_readings(row: CheckIn | None = None) -> None:
    st.session_state["sim_mood"] = row.mood if row else None
    st.session_state["sim_pain"] = row.pain if row else None
    st.session_state["sim_sleep"] = float(row.sleep) if row and row.sleep is not None else None


def _initialize_checkin(report: PatientReport) -> None:
    _set_readings(report.checkins[-1] if report.checkins else None)
    st.session_state["sim_symptoms"] = ""
    st.session_state["sim_date"] = next_date(report) or date.today()


def _reset(report: PatientReport) -> None:
    _initialize_checkin(report)
    st.session_state["sim_pain_rise"] = float(report.thresholds.pain_rise)
    st.session_state["sim_mood_drop"] = float(report.thresholds.mood_drop)
    st.session_state["sim_sleep_drop"] = float(report.thresholds.sleep_drop)


def _switch_patient(roster: dict[str, PatientReport]) -> None:
    _reset(roster[st.session_state["sim_patient"]])


def _thresholds(defaults: Thresholds) -> Thresholds | None:
    # The browser may first mount these controls several reruns after the page loads.
    with st.popover("Rule thresholds", icon=":material/tune:"):
        st.caption("These levels apply only to the simulation.")
        pain = st.number_input(
            "Pain rise", 0.01, 10.0, value=float(defaults.pain_rise), step=0.5, required=True, key="sim_pain_rise",
        )
        mood = st.number_input(
            "Mood drop", 0.01, 4.0, value=float(defaults.mood_drop), step=0.5, required=True, key="sim_mood_drop",
        )
        sleep = st.number_input(
            "Sleep drop (hours)", 0.01, 24.0, value=float(defaults.sleep_drop),
            step=0.5, required=True, key="sim_sleep_drop",
        )
    if None in (pain, mood, sleep):
        return None
    return Thresholds(Decimal(str(pain)), Decimal(str(mood)), Decimal(str(sleep)))


def _example_symptoms() -> None:
    st.session_state["sim_symptoms"] = "I fainted this morning."


def _example_ratings() -> None:
    st.session_state["sim_mood"] = 1
    st.session_state["sim_pain"] = 10


def _readings(report: PatientReport) -> CheckIn:
    first_day = next_date(report)
    if report.checkins and first_day is None:
        raise ValueError("This patient already has a check-in on the last possible date.")

    with st.container(border=True, gap="small"):
        day, mood, pain, sleep = st.columns([1.4, 1, 1, 1])
        chosen_day = day.date_input(
            "New check-in", value=None, min_value=first_day or date.min,
            max_value=date.max, format="YYYY-MM-DD", required=True, key="sim_date",
        )
        mood_value = mood.number_input(
            "Mood (1–5)", *METRIC_RANGES["Mood"], value=None, placeholder="Missing", key="sim_mood",
        )
        pain_value = pain.number_input(
            "Pain (0–10)", *METRIC_RANGES["Pain"], value=None, placeholder="Missing", key="sim_pain",
        )
        hours = sleep.number_input(
            "Sleep (hours)", 0.0, 24.0, value=None, step=0.25, placeholder="Missing", key="sim_sleep",
        )
        symptoms = st.text_input("Symptoms", placeholder="Optional fictional note", key="sim_symptoms")
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button("Emergency phrase", on_click=_example_symptoms)
            st.button("Mood 1, pain 10", on_click=_example_ratings)
            st.button("Clear readings", on_click=_set_readings)
            st.button("Reset", icon=":material/restart_alt:", on_click=_reset, args=(report,))
    if chosen_day is None:
        raise ValueError("Choose a date for the new check-in.")
    return CheckIn(
        patient_id=report.patient.patient_id, date=chosen_day,
        mood=mood_value, pain=pain_value,
        sleep=Decimal(str(hours)) if hours is not None else None,
        symptoms=symptoms.strip(),
    )


def render_simulator(reports: tuple[PatientReport, ...]) -> None:
    with st.container(gap="xxsmall"):
        st.title("Check-in simulator", anchor=False)
        st.caption("Preview one fictional check-in. Edits apply only to this simulation.")
    if not reports:
        st.info("Import a workbook with at least one patient to try a check-in.")
        return

    roster = {report.patient.patient_id: report for report in reports}
    with st.container(horizontal=True, vertical_alignment="bottom"):
        patient_id = st.selectbox(
            "Patient", list(roster), key="sim_patient", on_change=_switch_patient, args=(roster,),
        )
        report = roster[patient_id]
        if "sim_date" not in st.session_state:
            _initialize_checkin(report)
        thresholds = _thresholds(report.thresholds)

    if report.checkins:
        latest = report.checkins[-1]
        previous_sleep = "missing" if latest.sleep is None else f"{display(latest.sleep)} h"
        st.caption(
            f"Latest check-in · {latest.date}  ·  Mood {display(latest.mood)}  ·  "
            f"Pain {display(latest.pain)}  ·  Sleep {previous_sleep}"
        )

    try:
        row = _readings(report)
        if thresholds is None:
            raise ValueError("Enter all three rule thresholds or reset the simulation.")
        scenario = simulate(report, row, thresholds)
    except ValueError as error:
        st.warning(str(error))
        return
    alert = next((a for a in scenario.alerts if a.date == row.date), None)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Simulated result", anchor=False, width="content")
        if alert:
            labels = ", ".join(RULE_LABELS[reason.rule_id] for reason in alert.reasons)
            st.badge(f"1 alert · {labels}", color="orange")
        else:
            st.badge("No alert", color="gray")
        if thresholds != report.thresholds:
            st.badge("Custom thresholds", color="violet")

    if len(scenario.checkins) <= BASELINE_SIZE:
        st.info("This check-in is part of the baseline. Only the emergency phrase rule is active.")
    else:
        st.caption(
            f"Pain rise ≥ {thresholds.pain_rise:g}  ·  Mood drop ≥ {thresholds.mood_drop:g}  ·  "
            f"Sleep drop ≥ {thresholds.sleep_drop:g} h on two consecutive check-ins"
        )
    render_comparison(scenario, row)
    if alert:
        render_evidence(row, alert, thresholds, allow_review=False)
