"""Outgoing mail (optional): notifications and address verification. Mail to planning is never
sent from here: colleagues send it themselves (see services/planning.py)."""

import logging
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid

from app.config import Settings

log = logging.getLogger("ruilingen.mail")

# Tests and the console backend append here so sent mail can be inspected.
outbox: list[EmailMessage] = []


def build(settings: Settings, to: str, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = settings.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="ruilingen.app")
    # Tells auto-responders ("out of office") not to answer.
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(body)
    return msg


def _deliver(settings: Settings, msg: EmailMessage) -> None:
    """Hand one mail to the backend; raises when that fails."""
    if settings.mail_backend == "smtp":
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(msg)
    else:
        outbox.append(msg)
        log.info("mail to %s: %s\n%s", msg["To"], msg["Subject"], msg.get_content())


def _log_failure(e: Exception) -> None:
    """The kind of error and the server's code only: SMTP errors quote the address, and logs
    must not contain it."""
    log.error("sending mail failed: %s %s", type(e).__name__, getattr(e, "smtp_code", ""))


def send(settings: Settings, to: str, subject: str, body: str) -> None:
    """Send one mail. Errors are logged, never raised: a failed notification must not
    break the action that triggered it."""
    if not settings.mail_enabled:
        return
    try:
        _deliver(settings, build(settings, to, subject, body))
    except Exception as e:
        _log_failure(e)


def send_checked(settings: Settings, to: str, subject: str, body: str) -> bool:
    """Send one mail now and say whether the mail server accepted it (the test button in
    Profiel). Failures are logged too."""
    if not settings.mail_enabled:
        return False
    try:
        _deliver(settings, build(settings, to, subject, body))
    except Exception as e:
        _log_failure(e)
        return False
    return True
