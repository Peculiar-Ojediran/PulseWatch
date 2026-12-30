"""Workbook selection, validation preview, and the active review for a session."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import streamlit as st

from .ingest import WorkbookError, load_workbook
from .models import Dataset, Issue
from .rules import PatientReport, evaluate


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample.xlsx"


@dataclass(frozen=True)
class ReviewedWorkbook:
    name: str
    dataset: Dataset
    reports: tuple[PatientReport, ...]

    @classmethod
    def process(cls, name: str, dataset: Dataset) -> "ReviewedWorkbook":
        return cls(name, dataset, evaluate(dataset))


def read_workbook(source: bytes | Path, name: str) -> ReviewedWorkbook:
    dataset = load_workbook(BytesIO(source) if isinstance(source, bytes) else source)
    return ReviewedWorkbook.process(name, dataset)


def render_issues(issues: tuple[Issue, ...]) -> None:
    """Show source row numbers and messages as text cells."""
    if issues:
        st.dataframe(
            [{"Sheet": issue.sheet, "Excel row": issue.row, "Issue": issue.message} for issue in issues],
            hide_index=True,
        )


def _preview(content: bytes) -> Dataset:
    # Keep one preview in this browser session. A replacement can have the same filename.
    previous = st.session_state.get("import_preview")
    if previous is not None and previous[0] == content:
        return previous[1]
    dataset = load_workbook(BytesIO(content))
    st.session_state["import_preview"] = (content, dataset)
    return dataset


def render_import() -> None:
    st.title("Import workbook")
    source = st.radio(
        "Workbook source",
        ["Sample workbook", "Upload workbook"],
        horizontal=True,
        key="import_source",
    )
    dataset = None
    name = SAMPLE.name
    content = None
    if source == "Sample workbook":
        try:
            content = SAMPLE.read_bytes()
        except OSError:
            st.error("The sample workbook could not be opened. You can upload a synthetic workbook.")
    else:
        upload = st.file_uploader("Synthetic check-in workbook", type=["xlsx"], key="import_upload")
        if upload is not None:
            name, content = upload.name, upload.getvalue()

    if content is not None:
        with st.container(border=True):
            st.subheader("Workbook preview")
            st.text(name)
            try:
                dataset = _preview(content)
            except WorkbookError as error:
                st.error("Workbook validation failed")
                st.text(str(error))
            else:
                patients, checkins, issues = st.columns(3)
                patients.metric("Patients", len(dataset.patients))
                checkins.metric("Check-ins", len(dataset.checkins))
                issues.metric("Validation issues", len(dataset.issues))
                render_issues(dataset.issues)
                if not dataset.patients:
                    st.info("This workbook has no valid patients to review.")
                elif not dataset.checkins:
                    st.info("This workbook has no valid check-ins to review.")

    if st.button("Process workbook", type="primary", disabled=dataset is None):
        st.session_state["workbook"] = ReviewedWorkbook.process(name, dataset)
        for key in ("import_preview", "selected_patient", "patient_picker", "detail_date", "review_alert", "drafts"):
            st.session_state.pop(key, None)
        st.session_state["page"] = "overview"
        st.rerun()
