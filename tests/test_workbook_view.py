from io import BytesIO
from unittest.mock import patch

import openpyxl
from streamlit.testing.v1 import AppTest

from pulsewatch.rules import evaluate
from pulsewatch.workbook_view import SAMPLE


def import_screen():
    import streamlit as st

    from pulsewatch.workbook_view import SAMPLE, read_workbook, render_import

    if "workbook" not in st.session_state:
        st.session_state["workbook"] = read_workbook(SAMPLE, "previous.xlsx")
        st.session_state["selected_patient"] = "P010"
        st.session_state["detail_date"] = "2026-12-02"
        st.session_state["page"] = "import"
    if st.session_state["page"] == "import":
        render_import()


def test_sample_preview_is_explicit_and_processing_clears_old_selection():
    app = AppTest.from_function(import_screen).run()
    assert not app.exception
    assert app.session_state["workbook"].name == "previous.xlsx"
    assert [(item.label, item.value) for item in app.metric] == [
        ("Patients", "10"), ("Check-ins", "69"), ("Validation issues", "0")
    ]

    app.button[0].click().run()
    assert not app.exception
    assert app.session_state["workbook"].name == SAMPLE.name
    assert app.session_state["page"] == "overview"
    assert "selected_patient" not in app.session_state
    assert "detail_date" not in app.session_state


def test_invalid_upload_and_clearing_preserve_active_workbook():
    app = AppTest.from_function(import_screen).run()
    app.radio[0].set_value("Upload workbook").run()
    assert app.button[0].disabled
    app.file_uploader[0].upload("broken.xlsx", b"invalid").run()
    assert not app.exception
    assert app.error[0].value == "Workbook validation failed"
    assert app.button[0].disabled
    assert app.session_state["workbook"].name == "previous.xlsx"
    app.file_uploader[0].clear().run()
    assert not app.error
    assert app.button[0].disabled
    assert app.session_state["selected_patient"] == "P010"


def test_same_filename_replacement_previews_new_rows_then_evaluates_on_process():
    workbook = openpyxl.load_workbook(SAMPLE)
    workbook["Patients"].append(["P011", "Fictional test patient"])
    workbook["Check-ins"].append(["P011", "2026-12-08", 8, 2, 7, "Fainted"])
    content = BytesIO()
    workbook.save(content)
    workbook.close()

    with patch("pulsewatch.workbook_view.evaluate", wraps=evaluate) as evaluate_call:
        app = AppTest.from_function(import_screen).run()
        app.radio[0].set_value("Upload workbook").run()
        app.file_uploader[0].upload("custom.xlsx", SAMPLE.read_bytes()).run()
        app.file_uploader[0].set_value(("custom.xlsx", content.getvalue(), "application/octet-stream")).run()

        assert not app.exception
        assert [item.value for item in app.metric] == ["11", "70", "1"]
        issue = app.dataframe[0].value.iloc[0]
        assert (issue["Sheet"], issue["Excel row"]) == ("Check-ins", 71)
        assert "Mood" in issue["Issue"]
        assert app.session_state["workbook"].name == "previous.xlsx"
        assert evaluate_call.call_count == 1  # The initially opened workbook.
        app.button[0].click().run()
        assert not app.exception
        assert evaluate_call.call_count == 2

    result = app.session_state["workbook"]
    assert result.name == "custom.xlsx"
    assert result.reports[-1].patient.patient_id == "P011"
    assert result.reports[-1].alerts[0].reasons[0].rule_id == "emergency"
