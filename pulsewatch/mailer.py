"""Plain-text demo alerts and in-memory Mailpit delivery history."""

from __future__ import annotations

import json
import smtplib
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from http.client import HTTPConnection, HTTPException
from threading import Lock
from typing import Literal
from urllib.parse import urlencode
from uuid import uuid4

from .presentation import DISCLAIMER, RULE_LABELS, display
from .rules import Alert, Reason
from .summarize import Summary


HOST = "127.0.0.1"
SMTP_PORT = 1025
API_PORT = 8025
SENDER = "alerts@pulsewatch.test"
RECIPIENT = "care-team@pulsewatch.test"


def _evidence(reason: Reason) -> str:
    label = RULE_LABELS[reason.rule_id]
    if reason.rule_id == "emergency":
        matches = ", ".join(json.dumps(match, ensure_ascii=False) for match in reason.matches)
        return f"{label} matched in symptoms: {matches}"

    unit = " h" if reason.rule_id == "sleep" else ""
    evidence = (
        f"{label}: baseline {display(reason.baseline)}{unit}, "
        f"current {display(reason.current)}{unit}, change {display(reason.delta, signed=True)}{unit}"
    )
    if reason.rule_id == "sleep":
        evidence += (
            f"\n  Previous check-in {reason.previous_date}: {display(reason.previous)} h, "
            f"change {display(reason.previous_delta, signed=True)} h"
        )
    return evidence


def compose_email(alert: Alert, summary: Summary) -> EmailMessage:
    """Build the preview and SMTP content from the same evidence."""
    message = EmailMessage()
    message["From"] = SENDER
    message["To"] = RECIPIENT
    # A workbook cell can span lines. Keep it inside a single subject field.
    patient = " ".join(alert.patient_id.splitlines())
    reasons = ", ".join(RULE_LABELS[reason.rule_id] for reason in alert.reasons)
    message["Subject"] = f"Demo alert | {patient} | {alert.date} | {reasons}"
    source = "Validated AI summary" if summary.source == "ai" else "Deterministic fallback"
    lines = [
        source,
        summary.text,
        "",
        f"Rule evidence | {patient} | {alert.date}",
        *(_evidence(reason) for reason in alert.reasons),
    ]
    if alert.symptoms:
        lines.append("Reported symptoms: " + json.dumps(alert.symptoms, ensure_ascii=False))
    lines.extend(["", DISCLAIMER])
    message.set_content("\n".join(lines), charset="utf-8", cte="quoted-printable")
    return message


@dataclass(frozen=True)
class Delivery:
    status: Literal["pending", "sent", "failed"] = "pending"
    sent_at: datetime | None = None
    error: str = ""
    message: EmailMessage | None = None
    summary: Summary | None = None
    alert: Alert | None = None
    message_id: str = ""


def _delete_from_mailpit(message_id: str) -> None:
    # Use a generated ID filter, never a workbook value or a mailbox-wide delete.
    query = urlencode({"query": f"message-id:{message_id}"})
    with closing(HTTPConnection(HOST, API_PORT, timeout=5)) as connection:
        connection.request("DELETE", f"/api/v1/search?{query}")
        with connection.getresponse() as response:
            if response.status != 200 or response.read().strip() != b"ok":
                raise HTTPException("Mailpit did not confirm deletion.")


class DeliveryLog:
    """Keep one successful send per patient/date across reimports and browser tabs."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, date], Delivery] = {}
        self._lock = Lock()

    def get(self, alert: Alert) -> Delivery:
        with self._lock:
            return self._records.get((alert.patient_id, alert.date), Delivery())

    @property
    def sent_count(self) -> int:
        with self._lock:
            return sum(item.status == "sent" for item in self._records.values())

    def send(self, alert: Alert, summary: Summary, *, reviewed: bool) -> Delivery:
        if reviewed is not True:
            raise ValueError("Review the email preview before sending.")
        key = (alert.patient_id, alert.date)
        with self._lock:
            previous = self._records.get(key)
            if previous and previous.status == "sent":
                return previous

            message = compose_email(alert, summary)
            # Reuse the ID on retry so Mailpit can deduplicate a lost SMTP acknowledgement.
            message_id = previous.message_id if previous else f"{uuid4().hex}@pulsewatch.test"
            message["Message-ID"] = f"<{message_id}>"
            message["Date"] = format_datetime(datetime.now(timezone.utc))
            try:
                server = smtplib.SMTP(HOST, SMTP_PORT, local_hostname="pulsewatch.test", timeout=5)
                with closing(server) as smtp:
                    smtp.send_message(message, from_addr=SENDER, to_addrs=[RECIPIENT])
            except OSError:
                result = Delivery(
                    "failed", alert=alert, message=message, summary=summary, message_id=message_id,
                    error="Delivery failed. Check Mailpit SMTP on 127.0.0.1:1025 and retry.",
                )
            else:
                result = Delivery(
                    "sent", sent_at=datetime.now(timezone.utc),
                    alert=alert, message=message, summary=summary, message_id=message_id,
                )
            self._records[key] = result
            return result

    def reset(self) -> None:
        """Remove only this log's messages. A partial failure can be retried."""
        with self._lock:
            for key, delivery in list(self._records.items()):
                try:
                    _delete_from_mailpit(delivery.message_id)
                except (OSError, HTTPException) as error:
                    raise ValueError(
                        "Reset interrupted. Check Mailpit on 127.0.0.1:8025 and retry."
                    ) from error
                del self._records[key]
