"""Review a single generated email and send it to the local demo inbox."""

from dataclasses import asdict, dataclass

import streamlit as st

from .mailer import API_PORT, HOST, DeliveryLog, compose_email
from .presentation import DISCLAIMER, RULE_LABELS
from .rules import Alert, PatientReport
from .summarize import Summary, summarize


@dataclass
class Draft:
    summary: Summary
    note: str = ""


@st.cache_resource
def delivery_log() -> DeliveryLog:
    # All tabs of this local demo share one Mailpit inbox. Drafts stay in the tab.
    return DeliveryLog()


def open_review(alert: Alert) -> None:
    st.session_state["page"] = "review"
    st.session_state["patient_picker"] = None
    st.session_state["review_alert"] = alert


def _reset_controls(log: DeliveryLog) -> None:
    count = log.sent_count
    if not count:
        return
    with st.expander("Reset test deliveries"):
        st.write(f"Remove {count} tracked {'email' if count == 1 else 'emails'} from Mailpit. "
                 "This allows repeat delivery across workbooks and tabs on this server.")
        if st.button("Confirm reset", icon=":material/delete:"):
            try:
                log.reset()
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state.pop("preview_alert", None)
                st.rerun()


def _preview(alert: Alert, log: DeliveryLog) -> None:
    delivery = log.get(alert)
    sent = delivery.status == "sent"
    # A Streamlit source reload can recreate the Alert class while retaining the delivery log.
    if sent and asdict(delivery.alert) != asdict(alert):
        st.warning(
            "An email was already sent for this patient and date with different evidence. "
            "Review the original in Mailpit before resetting test deliveries."
        )
        st.caption(DISCLAIMER)
        return

    drafts: dict[Alert, Draft] = st.session_state.setdefault("drafts", {})
    if alert not in drafts:
        if sent:
            drafts[alert] = Draft(delivery.summary)
        else:
            with st.spinner("Preparing the summary and checking it against the alert…"):
                drafts[alert] = Draft(summarize(alert))
    draft = drafts[alert]

    if st.session_state.get("preview_alert") != alert:
        st.session_state["preview_alert"] = alert
        st.session_state["email_reviewed"] = False
        st.session_state["review_note"] = draft.note

    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.subheader("Sent email" if sent else "Email preview", anchor=False, width="content")
        status_color = {"pending": "gray", "sent": "green", "failed": "orange"}
        st.badge(delivery.status.capitalize(), color=status_color[delivery.status])
        if not sent and st.button("Regenerate summary", icon=":material/refresh:"):
            st.session_state["email_reviewed"] = False
            with st.spinner("Checking a new summary…"):
                draft.summary = summarize(alert)

    message = delivery.message if sent else compose_email(alert, draft.summary)
    if not sent and draft.summary.source == "fallback":
        st.warning(draft.summary.detail)
    with st.container(border=True, gap="xsmall", key="email_preview"):
        st.text(str(message["Subject"]))
        st.text(f"To {message['To']}", width="stretch")
        st.text(message.get_content().strip())

    if sent:
        st.success(f"Sent to Mailpit on {delivery.sent_at:%Y-%m-%d at %H:%M:%S UTC}.")
    else:
        if delivery.status == "failed":
            st.error(delivery.error)
        reviewed = st.checkbox("I reviewed this email against the check-in evidence.", key="email_reviewed")
        if st.button(
            "Retry delivery" if delivery.status == "failed" else "Send to Mailpit",
            type="primary", icon=":material/send:", disabled=not reviewed,
        ):
            log.send(alert, draft.summary, reviewed=reviewed)
            st.rerun()
    with st.expander("Review note"):
        draft.note = st.text_area("Private to this tab and excluded from the email", key="review_note")


def render_review(reports: tuple[PatientReport, ...]) -> None:
    log = delivery_log()
    alerts = [alert for report in reports for alert in report.alerts]
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.title("Alert review", anchor=False, width="content")
        st.link_button("Open test inbox", f"http://{HOST}:{API_PORT}", icon=":material/open_in_new:")
    if not alerts:
        st.info("No check-ins triggered an alert in this workbook.")
        _reset_controls(log)
        st.caption(DISCLAIMER)
        return

    statuses = {alert: log.get(alert).status for alert in alerts}
    sent = sum(status == "sent" for status in statuses.values())
    failed = sum(status == "failed" for status in statuses.values())
    st.caption(f"{len(alerts)} alerts  ·  {len(alerts) - sent - failed} pending  ·  {sent} sent  ·  {failed} failed")

    def label(alert: Alert) -> str:
        rules = ", ".join(RULE_LABELS[r.rule_id] for r in alert.reasons)
        return f"{alert.patient_id}  ·  {alert.date}  ·  {rules}"

    if st.session_state.get("review_alert") not in statuses:
        st.session_state["review_alert"] = next((a for a in alerts if statuses[a] != "sent"), alerts[0])
    with st.container(horizontal=True, vertical_alignment="bottom"):
        selected = st.selectbox("Alert", alerts, format_func=label, key="review_alert")
        index = alerts.index(selected)
        st.button(
            "Next alert", icon=":material/arrow_forward:", icon_position="right",
            on_click=open_review, args=(alerts[(index + 1) % len(alerts)],), disabled=len(alerts) == 1,
        )
    _preview(selected, log)
    _reset_controls(log)
