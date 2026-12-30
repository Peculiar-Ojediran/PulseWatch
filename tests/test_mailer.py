"""Offline tests for the email preview and delivery to the local demo inbox."""

import smtplib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from pulsewatch.ingest import load_workbook
from pulsewatch.mailer import DeliveryLog, compose_email
from pulsewatch.presentation import DISCLAIMER
from pulsewatch.rules import evaluate
from pulsewatch.summarize import Summary, fallback_summary


@pytest.fixture(scope="module")
def alerts():
    sample = Path(__file__).resolve().parents[1] / "data" / "sample.xlsx"
    return [alert for report in evaluate(load_workbook(sample)) for alert in report.alerts]


@pytest.fixture
def smtp():
    with patch("pulsewatch.mailer.smtplib.SMTP", autospec=True) as server:
        server.return_value.send_message.return_value = {}
        yield server


def test_combined_alert_has_one_subject_and_both_reasons(alerts):
    alert = next(alert for alert in alerts if len(alert.reasons) == 2)
    preview = compose_email(alert, fallback_summary(alert))
    assert preview["Subject"] == "Demo alert | P005 | 2026-12-05 | Mood, Sleep"
    assert preview.get_content_type() == "text/plain"
    body = preview.get_content()
    assert body.startswith("Deterministic fallback")
    assert "Mood: baseline 4.00, current 2.00, change -2.00" in body
    assert "Sleep: baseline 7.33 h, current 4.50 h, change -2.83 h" in body
    assert "Previous check-in 2026-12-04: 4.50 h, change -2.83 h" in body
    assert 'Reported symptoms: "Feel low, not eating much"' in body
    assert body.rstrip().endswith(DISCLAIMER)


def test_emergency_message_identifies_source_and_preserves_literal_match(alerts):
    alert = next(alert for alert in alerts if alert.patient_id == "P010")
    summary = Summary("P010 on 2026-12-02. The note matched “Fainted”.", "ai", "Test fixture")
    body = compose_email(alert, summary).get_content()
    assert body.startswith("Validated AI summary\n" + summary.text)
    assert 'Emergency words matched in symptoms: "Fainted"' in body
    assert 'Reported symptoms: "Fainted in the kitchen this morning"' in body


def test_workbook_text_cannot_change_headers_or_smtp_envelope(alerts, smtp, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "external.example")
    alert = replace(
        alerts[0],
        patient_id="PX\r\nBcc: another@example.test",
        symptoms="Example\nTo: another@example.test",
    )
    delivery = DeliveryLog().send(alert, fallback_summary(alert), reviewed=True)
    assert delivery.status == "sent"
    smtp.assert_called_once_with("127.0.0.1", 1025, local_hostname="pulsewatch.test", timeout=5)
    call = smtp.return_value.send_message.call_args
    assert call.kwargs == {
        "from_addr": "alerts@pulsewatch.test",
        "to_addrs": ["care-team@pulsewatch.test"],
    }
    message = BytesParser(policy=policy.default).parsebytes(call.args[0].as_bytes())
    assert message.get_all("To") == ["care-team@pulsewatch.test"]
    assert "Bcc" not in message
    assert "Cc" not in message


def test_sample_reprocessing_and_regeneration_keep_original_sent_preview(alerts, smtp):
    log = DeliveryLog()
    for alert in alerts:
        summary = fallback_summary(alert)
        assert log.get(alert).status == "pending"
        with pytest.raises(ValueError, match="Review"):
            log.send(alert, summary, reviewed=False)
        preview = compose_email(alert, summary)
        delivery = log.send(alert, summary, reviewed=True)
        assert delivery.status == "sent"
        assert delivery.sent_at.utcoffset() == timedelta(0)
        assert delivery.message["Subject"] == preview["Subject"]
        assert delivery.message.get_content() == preview.get_content()
        assert DISCLAIMER in delivery.message.get_content()
        changed = replace(alert, symptoms="Edited synthetic note")
        updated = replace(summary, text="Different wording")
        assert log.send(changed, updated, reviewed=True) == delivery
        assert log.get(changed).alert == alert
        assert log.get(changed).summary == summary
    assert log.sent_count == smtp.return_value.send_message.call_count == 8


@pytest.mark.parametrize("failure", [ConnectionRefusedError(), smtplib.SMTPServerDisconnected()])
def test_failed_send_can_be_retried_without_a_new_message_id(alerts, smtp, failure):
    log = DeliveryLog()
    alert = alerts[0]
    summary = fallback_summary(alert)
    smtp.return_value.send_message.side_effect = [failure, {}]
    first = log.send(alert, summary, reviewed=True)
    assert first.status == "failed"
    assert "Mailpit" in first.error
    assert first.sent_at is None
    assert log.sent_count == 0
    retry = log.send(alert, summary, reviewed=True)
    assert retry.status == "sent"
    assert retry.message["Message-ID"] == first.message["Message-ID"]
    assert log.sent_count == 1


def test_concurrent_reviews_send_once(alerts, smtp):
    log = DeliveryLog()
    alert = alerts[0]
    summary = fallback_summary(alert)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(log.send, alert, summary, reviewed=True) for _ in range(4)]
    assert all(future.result().status == "sent" for future in futures)
    smtp.return_value.send_message.assert_called_once()


def test_interrupted_reset_only_forgets_confirmed_ids(alerts, smtp):
    log = DeliveryLog()
    first, second = alerts[:2]
    sent = [log.send(item, fallback_summary(item), reviewed=True) for item in (first, second)]
    with patch("pulsewatch.mailer.HTTPConnection") as api:
        connection = api.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.side_effect = [b"ok", ConnectionResetError(), b"ok"]
        with pytest.raises(ValueError, match="Mailpit"):
            log.reset()
        assert log.get(first).status == "pending"
        assert log.get(second).status == "sent"
        assert log.sent_count == 1
        log.reset()
        assert log.sent_count == 0
        api.assert_called_with("127.0.0.1", 8025, timeout=5)
        for call, delivery in zip(connection.request.call_args_list, [*sent, sent[-1]], strict=True):
            method, path = call.args
            assert method == "DELETE"
            parsed = urlsplit(path)
            assert parsed.path == "/api/v1/search"
            assert parse_qs(parsed.query) == {"query": [f"message-id:{delivery.message_id}"]}

    new = log.send(first, fallback_summary(first), reviewed=True)
    assert new.message_id != sent[0].message_id
