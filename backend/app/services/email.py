"""Email delivery boundary. Development prints links to the server log; production
must plug in an SMTP/SES provider here. The outbox list lets tests read sent mail."""
import logging

from app.config import get_settings

log = logging.getLogger("vyaparai.email")
outbox: list[dict] = []


def send_email(to: str, subject: str, body: str) -> None:
    outbox.append({"to": to, "subject": subject, "body": body})
    if get_settings().is_production:
        raise RuntimeError("Configure an email provider in app/services/email.py before production use")
    log.info("DEV EMAIL to=%s subject=%s\n%s", to, subject, body)
