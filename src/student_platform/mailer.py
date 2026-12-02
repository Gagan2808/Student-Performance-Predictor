"""Outgoing email (password resets).

With SMTP configured, mail is really sent. Without it, development mode writes
the message to ``logs/outbox.log`` so the reset flow can be tested locally;
production never writes reset links anywhere.
"""

from __future__ import annotations

import logging
import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage

from .settings import get_settings

log = logging.getLogger("student_platform.mail")


def send_email(to: str, subject: str, body: str) -> bool:
    settings = get_settings()
    if settings.email_enabled:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
        msg.set_content(body)
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
                if settings.smtp_starttls:
                    smtp.starttls()
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(msg)
            log.info("Email sent: %s", subject)
            return True
        except (OSError, smtplib.SMTPException) as exc:
            log.error("Email sending failed (%s): %s", subject, exc)
            return False

    if settings.is_production:
        log.warning("Email not sent (%s): SMTP is not configured", subject)
        return False

    settings.log_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.log_dir / "outbox.log", "a", encoding="utf-8") as fh:
        fh.write(f"--- {datetime.now(UTC).isoformat(timespec='seconds')}\nTo: {to}\nSubject: {subject}\n\n{body}\n\n")
    log.info("Development mode: email written to logs/outbox.log (%s)", subject)
    return True
