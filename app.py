"""Local Streamlit dashboard for reviewing synthetic patient check-ins."""

from pathlib import Path

import streamlit as st

from pulsewatch.alert_view import render_review
from pulsewatch.ingest import WorkbookError
from pulsewatch.patient_view import render_patient
from pulsewatch.presentation import DISCLAIMER, RULE_LABELS
from pulsewatch.simulator_view import render_simulator
from pulsewatch.workbook_view import (
    SAMPLE,
    ReviewedWorkbook,
    read_workbook,
    render_import,
    render_issues,
)


def navigate(page: str, patient_id: str | None = None) -> None:
    st.session_state["page"] = page
    st.session_state["selected_patient"] = patient_id
    st.session_state.pop("detail_date", None)
    if page == "simulate" and patient_id is not None:
        st.session_state["sim_patient"] = patient_id
    st.session_state["patient_picker"] = patient_id if page == "detail" else None


def open_from_picker() -> None:
    patient_id = st.session_state["patient_picker"]
    if patient_id is not None:
        navigate("detail", patient_id)


def open_from_table() -> None:
    rows = st.session_state["roster"]["selection"]["rows"]
    if rows:
        workbook = st.session_state["workbook"]
        navigate("detail", workbook.reports[rows[0]].patient.patient_id)


def sidebar(workbook: ReviewedWorkbook | None, page: str) -> None:
    with st.sidebar:
        st.header("PulseWatch", icon=":material/monitor_heart:", anchor=False)
        st.space("small")
        st.button(
            "Patient overview", icon=":material/groups:", width="stretch",
            type="primary" if page in ("overview", "detail") else "secondary", disabled=workbook is None,
            on_click=navigate, args=("overview",),
        )
        st.button(
            "Alert review", icon=":material/mail:", width="stretch",
            type="primary" if page == "review" else "secondary", disabled=workbook is None,
            on_click=navigate, args=("review",),
        )
        st.button(
            "Check-in simulator", icon=":material/science:", width="stretch",
            type="primary" if page == "simulate" else "secondary", disabled=workbook is None,
            on_click=navigate, args=("simulate",),
        )
        st.button(
            "Import workbook", icon=":material/upload_file:", width="stretch",
            type="primary" if page == "import" else "secondary",
            on_click=navigate, args=("import",),
        )
        if workbook:
            if page not in ("import", "simulate") and workbook.reports:
                st.selectbox(
                    "Find a patient", [r.patient.patient_id for r in workbook.reports], index=None,
                    placeholder="Search by patient ID", key="patient_picker", on_change=open_from_picker,
                )
            st.divider()
            with st.container(gap="xxsmall"):
                st.caption("Active workbook")
                st.text(workbook.name)


def overview(workbook: ReviewedWorkbook) -> None:
    dataset, reports = workbook.dataset, workbook.reports
    dates = [row.date for row in dataset.checkins]
    span = f" · {min(dates):%b %d, %Y} – {max(dates):%b %d, %Y}" if dates else ""
    with st.container(gap="xxsmall"):
        st.title("Patient overview", anchor=False)
        st.caption(f"{len(dates)} check-ins{span}")

    totals = (
        ("Patients", len(reports), "groups"),
        ("Patients with alerts", sum(bool(r.alerts) for r in reports), "person_alert"),
        ("Alerts", sum(len(r.alerts) for r in reports), "notifications"),
        ("Validation warnings", len(dataset.issues), "fact_check"),
    )
    with st.container(key="totals"):
        for column, (label, value, icon) in zip(st.columns(4), totals):
            column.metric(label, value, icon=f":material/{icon}:", border=True)
    if dataset.issues:
        with st.expander(f"Validation warnings ({len(dataset.issues)})", expanded=True):
            render_issues(dataset.issues)

    if not reports:
        st.info("This workbook has no valid patients to review.")
        return
    with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.subheader("Patient roster", anchor=False, width="content")
        st.caption("Use the checkbox beside a patient ID to open their check-ins.", width="content")
    rows = []
    for report in reports:
        triggered = {reason.rule_id for alert in report.alerts for reason in alert.reasons}
        rows.append({
            "Patient": report.patient.patient_id,
            "Status": "Alert" if report.alerts else "No alerts",
            "Alerts": len(report.alerts),
            "Latest check-in": report.checkins[-1].date if report.checkins else None,
            "Last alert": report.alerts[-1].date if report.alerts else None,
            "Triggered rules": [label for rule, label in RULE_LABELS.items() if rule in triggered],
        })
    st.dataframe(
        rows, key="roster", on_select=open_from_table,
        selection_mode="single-row", hide_index=True,
        height=min(480, (len(rows) + 1) * 37 + 4), row_height=37,
        column_config={
            "Patient": st.column_config.TextColumn(width="small"),
            "Alerts": st.column_config.NumberColumn(width="small"),
            "Latest check-in": st.column_config.DateColumn(format="MMM D, YYYY"),
            "Last alert": st.column_config.DateColumn(format="MMM D, YYYY"),
            "Triggered rules": st.column_config.MultiselectColumn(
                options=list(RULE_LABELS.values()), color=["primary", "primary", "primary", "orange"],
            ),
        },
    )


def main() -> None:
    st.set_page_config(page_title="PulseWatch", page_icon=":material/monitor_heart:", layout="wide")
    st.html(Path(__file__).parent / "pulsewatch" / "dashboard.css")
    if "workbook" not in st.session_state:
        try:
            st.session_state["workbook"] = read_workbook(SAMPLE, SAMPLE.name)
        except WorkbookError:
            st.session_state["workbook"] = None
            st.session_state["page"] = "import"
    workbook = st.session_state["workbook"]
    page = st.session_state.get("page", "overview")
    if page != "review":
        st.session_state.pop("preview_alert", None)
    sidebar(workbook, page)
    if page == "import" or workbook is None:
        render_import()
    elif page == "review":
        render_review(workbook.reports)
        return  # The email preview includes the required disclaimer.
    elif page == "simulate":
        render_simulator(workbook.reports)
    elif page == "detail":
        patient_id = st.session_state["selected_patient"]
        with st.container(horizontal=True, horizontal_alignment="distribute"):
            st.button("Back to overview", icon=":material/arrow_back:", type="tertiary",
                      on_click=navigate, args=("overview",))
            st.button("Simulate check-in", icon=":material/science:", type="tertiary",
                      on_click=navigate, args=("simulate", patient_id))
        report = next(r for r in workbook.reports if r.patient.patient_id == patient_id)
        render_patient(report)
    else:
        overview(workbook)
    st.caption(DISCLAIMER)


if __name__ == "__main__":
    main()
