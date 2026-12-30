from datetime import date
from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from pulsewatch import alert_view, mailer
from pulsewatch.models import Dataset
from pulsewatch.presentation import DISCLAIMER
from pulsewatch.workbook_view import ReviewedWorkbook


APP = Path(__file__).resolve().parents[1] / "app.py"


def click(app, label):
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception


@pytest.fixture
def dashboard():
    app = AppTest.from_file(str(APP), default_timeout=15).run()
    assert not app.exception
    return app


def test_emergency_with_missing_answers_is_a_preview_only(dashboard, monkeypatch):
    generate, smtp = Mock(), Mock()
    monkeypatch.setattr(alert_view, "summarize", generate)
    monkeypatch.setattr(mailer.smtplib, "SMTP", smtp)
    original = dashboard.session_state["workbook"]
    click(dashboard, "Check-in simulator")
    assert dashboard.date_input(key="sim_date").value == date(2026, 12, 8)
    click(dashboard, "Clear readings")
    assert [metric.value for metric in dashboard.metric] == ["Missing"] * 3
    click(dashboard, "Emergency phrase")
    assert any("Matched text: fainted" in item.value for item in dashboard.text)
    assert not any(button.label == "Review alert email" for button in dashboard.button)
    assert any(item.value == DISCLAIMER for item in dashboard.caption)
    click(dashboard, "Patient overview")
    assert dashboard.session_state["workbook"] == original
    assert [metric.value for metric in dashboard.metric] == ["10", "6", "8", "0"]
    assert len(original.dataset.checkins) == 69
    generate.assert_not_called()
    smtp.assert_not_called()


def test_threshold_change_is_live_and_reset_restores_the_imported_readings(dashboard):
    click(dashboard, "Check-in simulator")
    dashboard.number_input(key="sim_pain").set_value(5).run()
    assert dashboard.metric[1].delta == "+2.33 vs baseline"
    assert not any(item.value == "Alert evidence" for item in dashboard.subheader)
    dashboard.number_input(key="sim_pain_rise").set_value(2.0).run()
    assert any("Pain rise" in item.value and "+2.33" in item.value for item in dashboard.markdown)
    assert dashboard.session_state["workbook"].reports[0].thresholds.pain_rise == 3
    click(dashboard, "Reset")
    assert dashboard.number_input(key="sim_pain_rise").value == 3
    assert [metric.value for metric in dashboard.metric] == ["5.00", "1.00", "7.50"]
    assert not any(item.value == "Alert evidence" for item in dashboard.subheader)


def test_patient_shortcut_and_switch_clear_the_previous_scenario(dashboard):
    dashboard.selectbox(key="patient_picker").set_value("P005").run()
    click(dashboard, "Simulate check-in")
    assert dashboard.selectbox(key="sim_patient").value == "P005"
    click(dashboard, "Mood 1, pain 10")
    assert any("Mood drop" in item.value and "-3.00" in item.value for item in dashboard.markdown)
    assert any("Pain rise" in item.value and "+9.00" in item.value for item in dashboard.markdown)
    click(dashboard, "Emergency phrase")
    dashboard.date_input(key="sim_date").set_value(date(2026, 12, 10)).run()
    dashboard.number_input(key="sim_sleep_drop").set_value(0.5).run()
    assert any("Previous check-in 2026-12-07" in item.value for item in dashboard.markdown)
    dashboard.selectbox(key="sim_patient").set_value("P008").run()
    assert not dashboard.exception
    assert dashboard.text_input(key="sim_symptoms").value == ""
    assert dashboard.number_input(key="sim_sleep_drop").value == 2.5
    assert dashboard.date_input(key="sim_date").value == date(2026, 12, 8)
    assert [metric.value for metric in dashboard.metric] == ["3.00", "1.00", "6.00"]
    # The imported Dec 6 alert must not be presented as the new check-in's result.
    assert not any(item.value == "Alert evidence" for item in dashboard.subheader)


@pytest.mark.parametrize("history_size", [0, 2])
def test_incomplete_history_only_allows_emergency_alerts(dashboard, history_size):
    first = dashboard.session_state["workbook"].reports[0]
    sample = Dataset((first.patient,), first.checkins[:history_size])
    dashboard.session_state["workbook"] = ReviewedWorkbook.process("short.xlsx", sample)
    click(dashboard, "Check-in simulator")
    assert dashboard.date_input(key="sim_date").value == (date(2026, 12, 3) if history_size else date.today())
    click(dashboard, "Mood 1, pain 10")
    assert any("part of the baseline" in item.value for item in dashboard.info)
    assert not any(item.value == "Alert evidence" for item in dashboard.subheader)
    click(dashboard, "Emergency phrase")
    assert any("Matched text: fainted" in item.value for item in dashboard.text)
    assert dashboard.session_state["workbook"].dataset == sample
