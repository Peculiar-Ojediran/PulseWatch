from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import openpyxl
import pytest
from streamlit.testing.v1 import AppTest

from pulsewatch import alert_view, mailer
from pulsewatch.presentation import DISCLAIMER
from pulsewatch.rules import Alert
from pulsewatch.summarize import fallback_summary
from pulsewatch.workbook_view import SAMPLE


APP = Path(__file__).resolve().parents[1] / "app.py"


def button(app, label):
    return next(widget for widget in app.button if widget.label == label)


@pytest.fixture
def review(monkeypatch):
    monkeypatch.delenv("PULSEWATCH_AI_BASE_URL", raising=False)
    monkeypatch.delenv("PULSEWATCH_AI_MODEL", raising=False)
    smtp = Mock()
    monkeypatch.setattr(mailer.smtplib, "SMTP", smtp)
    log = mailer.DeliveryLog()
    monkeypatch.setattr(alert_view, "delivery_log", lambda: log)
    app = AppTest.from_file(str(APP), default_timeout=15).run()
    app.selectbox(key="patient_picker").set_value("P005").run()
    button(app, "Review alert email").click().run()
    assert not app.exception
    return app, smtp.return_value.send_message


def test_review_follows_alert_and_regeneration_invalidates_confirmation(review):
    app, send = review
    assert len(app.selectbox(key="review_alert").options) == 8
    assert any("P005 | 2026-12-05 | Mood, Sleep" in line.value for line in app.text)
    assert any("Deterministic fallback" in line.value and DISCLAIMER in line.value for line in app.text)
    assert button(app, "Send to Mailpit").disabled
    app.checkbox(key="email_reviewed").check().run()
    assert not button(app, "Send to Mailpit").disabled
    button(app, "Regenerate summary").click().run()
    assert button(app, "Send to Mailpit").disabled

    app.text_area(key="review_note").input("Private draft note").run()
    app.checkbox(key="email_reviewed").check().run()
    button(app, "Next alert").click().run()
    assert not app.exception
    assert any("P005 | 2026-12-06 | Mood" in line.value for line in app.text)
    assert not app.text_area(key="review_note").value
    assert button(app, "Send to Mailpit").disabled
    assert not send.called


def test_reviewed_message_survives_retry_and_reimport_then_resets(review, monkeypatch):
    app, send = review
    send.side_effect = [ConnectionRefusedError(), {}]
    app.text_area(key="review_note").input("Reviewer only").run()
    app.checkbox(key="email_reviewed").check().run()
    button(app, "Send to Mailpit").click().run()
    assert app.error
    button(app, "Retry delivery").click().run()
    assert not app.exception
    assert app.success
    assert send.call_count == 2
    assert "Reviewer only" not in send.call_args.args[0].get_content()
    assert not any(widget.label == "Send to Mailpit" for widget in app.button)
    button(app, "Import workbook").click().run()
    button(app, "Process workbook").click().run()
    app.selectbox(key="patient_picker").set_value("P005").run()
    button(app, "Review alert email").click().run()
    assert not app.exception
    assert app.success
    assert send.call_count == 2

    delete = Mock()
    monkeypatch.setattr(mailer, "_delete_from_mailpit", delete)
    button(app, "Confirm reset").click().run()
    delete.assert_called_once()
    assert button(app, "Send to Mailpit").disabled
    assert not app.success


@pytest.mark.parametrize("changed", [False, True])
def test_delivery_after_module_reload_compares_evidence_by_value(review, changed):
    @dataclass(frozen=True)
    class PreviousAlert(Alert):
        pass

    app, send = review
    current = app.selectbox(key="review_alert").value
    previous = PreviousAlert(**vars(current))
    if changed:
        previous = replace(previous, symptoms="Earlier note")
    alert_view.delivery_log().send(previous, fallback_summary(previous), reviewed=True)
    app.run()
    assert not app.exception
    assert any("different evidence" in item.value for item in app.warning) == changed
    assert bool(app.success) == (not changed)
    assert not any(widget.label == "Send to Mailpit" for widget in app.button)
    send.assert_called_once()


def test_workbook_without_triggers_has_no_send_action(review):
    app, send = review
    book = openpyxl.load_workbook(SAMPLE)
    book["Check-ins"].delete_rows(9, 62)  # Only P001's check-ins remain.
    stream = BytesIO()
    book.save(stream)
    book.close()
    button(app, "Import workbook").click().run()
    app.radio[0].set_value("Upload workbook").run()
    app.file_uploader[0].upload("sample.xlsx", stream.getvalue()).run()
    button(app, "Process workbook").click().run()
    button(app, "Alert review").click().run()
    assert not app.exception
    assert "No check-ins triggered" in app.info[0].value
    assert not app.checkbox
    assert not send.called
