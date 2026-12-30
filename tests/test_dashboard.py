from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest


APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def dashboard():
    app = AppTest.from_file(str(APP), default_timeout=15).run()
    assert not app.exception
    return app


def test_overview_opens_with_sample_totals(dashboard):
    assert {metric.label: metric.value for metric in dashboard.metric} == {
        "Patients": "10",
        "Patients with alerts": "6",
        "Alerts": "8",
        "Validation warnings": "0",
    }
    roster = dashboard.dataframe[0].value.set_index("Patient")
    expected_alerts = [0, 0, 2, 0, 2, 0, 1, 1, 1, 1]
    for number, count in enumerate(expected_alerts, start=1):
        row = roster.loc[f"P{number:03}"]
        assert row["Alerts"] == count
        assert row["Status"] == ("Alert" if count else "No alerts")
    assert len(roster) == 10
    assert "Emergency words" in roster.loc["P010", "Triggered rules"]


def test_patient_picker_shows_every_checkin_from_the_workbook(dashboard):
    book = load_workbook(APP.parent / "data" / "sample.xlsx", read_only=True)
    by_patient = defaultdict(list)
    try:
        for patient, day, mood, pain, sleep, symptoms in book["Check-ins"].iter_rows(
            min_row=2, values_only=True
        ):
            by_patient[patient].append((day, mood, pain, sleep, symptoms))
    finally:
        book.close()

    for patient, records in by_patient.items():
        dashboard.selectbox(key="patient_picker").set_value(patient).run()
        assert not dashboard.exception
        history = next(grid.value for grid in dashboard.dataframe if "Symptoms" in grid.value)
        assert list(history["Date"]) == [row[0] for row in records]
        for actual, expected in zip(history.to_dict("records"), records, strict=True):
            for column, measurement in zip(("Mood", "Pain", "Sleep (hours)"), expected[1:4], strict=True):
                if measurement is None:
                    assert actual[column] == "Missing"
                else:
                    assert Decimal(str(actual[column])) == Decimal(str(measurement))
            if expected[4]:
                assert actual["Symptoms"] == expected[4]
        evidence = [item.value for item in dashboard.markdown]
        if patient == "P005":
            assert dashboard.selectbox(key="detail_date").value == date(2026, 12, 5)
            assert any("Mood drop" in line for line in evidence)
            assert any("Consecutive sleep drop" in line for line in evidence)
            assert any("Previous check-in 2026-12-04" in line and "-2.83 h" in line for line in evidence)
        elif patient == "P008":
            assert dashboard.selectbox(key="detail_date").value == date(2026, 12, 6)
            assert any("Previous check-in 2026-12-04" in line and "-2.50 h" in line for line in evidence)
            assert any("Dates with no check-in: 2026-12-05" in item.value for item in dashboard.caption)
        elif patient == "P010":
            assert dashboard.selectbox(key="detail_date").value == date(2026, 12, 2)
            assert any("Emergency phrase match" in item.value for item in dashboard.warning)
            assert any("Matched text: Fainted" in item.value for item in dashboard.text)


def test_back_and_import_return_to_patient_overview(dashboard):
    dashboard.selectbox(key="patient_picker").set_value("P005").run()
    back = next(button for button in dashboard.button if button.label == "Back to overview")
    back.click().run()
    assert not dashboard.exception
    assert any(metric.label == "Patients" and metric.value == "10" for metric in dashboard.metric)
    import_workbook = next(button for button in dashboard.button if button.label == "Import workbook")
    import_workbook.click().run()
    process = next(button for button in dashboard.button if button.label == "Process workbook")
    process.click().run()
    assert not dashboard.exception
    assert any(metric.label == "Alerts" and metric.value == "8" for metric in dashboard.metric)


def test_changing_checkin_and_reopening_a_patient_resets_the_evidence(dashboard):
    dashboard.selectbox(key="patient_picker").set_value("P005").run()
    dashboard.selectbox(key="detail_date").set_value(date(2026, 12, 7)).run()
    assert not dashboard.exception
    assert [metric.value for metric in dashboard.metric] == ["3.00", "1.00", "6.50"]
    assert any(text.value == "No alert for this check-in." for text in dashboard.caption)
    assert not any("Alert evidence" in title.value for title in dashboard.subheader)

    dashboard.selectbox(key="patient_picker").set_value("P010").run()
    assert dashboard.selectbox(key="detail_date").value == date(2026, 12, 2)
    assert any("Fainted" in text.value for text in dashboard.text)
    next(button for button in dashboard.button if button.label == "Back to overview").click().run()
    assert dashboard.selectbox(key="patient_picker").value is None

    dashboard.selectbox(key="patient_picker").set_value("P005").run()
    assert dashboard.selectbox(key="detail_date").value == date(2026, 12, 5)
    assert [metric.value for metric in dashboard.metric] == ["2.00", "1.00", "4.50"]
