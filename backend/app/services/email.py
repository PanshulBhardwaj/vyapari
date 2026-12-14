"""Email delivery.

EMAIL_BACKEND=console (default in development) prints messages to the server log.
EMAIL_BACKEND=smtp sends through any SMTP server, e.g. Gmail with an app password
(smtp.gmail.com:587, STARTTLS), Amazon SES, Brevo or Mailgun.
Messages are sent on a background thread so a slow mail server never delays a request.
`outbox` keeps a copy of every message for the test suite.
"""
import html
import logging
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import make_msgid

from app.config import get_settings

log = logging.getLogger("vyaparai.email")
outbox: list[dict] = []


def _render_html(title: str, paragraphs: list[str], button: tuple[str, str] | None) -> str:
    body = "".join(f'<p style="margin:0 0 14px;font-size:15px;line-height:1.5;color:#1f2933">{html.escape(p)}</p>' for p in paragraphs)
    if button:
        label, url = button
        body += (f'<p style="margin:22px 0"><a href="{html.escape(url, quote=True)}" style="background:#0e7490;color:#ffffff;'
                 f'padding:11px 18px;border-radius:8px;text-decoration:none;font-weight:600;font-size:15px">{html.escape(label)}</a></p>'
                 f'<p style="margin:0 0 14px;font-size:12px;color:#6b7280">If the button does not work, paste this link into your browser:<br>{html.escape(url)}</p>')
    return (f'<!doctype html><html><body style="margin:0;padding:24px;background:#f4f6f8;font-family:Arial,sans-serif">'
            f'<div style="max-width:520px;margin:0 auto;background:#ffffff;border-radius:12px;padding:28px">'
            f'<p style="margin:0 0 18px;font-weight:700;font-size:18px;color:#0e7490">VyaparAI</p>'
            f'<h1 style="margin:0 0 16px;font-size:20px;color:#111827">{html.escape(title)}</h1>{body}'
            f'<p style="margin:24px 0 0;font-size:12px;color:#9ca3af">You received this because of activity on your VyaparAI account. '
            f'If it was not you, change your password.</p></div></body></html>')


def _send_smtp(msg: EmailMessage) -> None:
    s = get_settings()
    try:
        if s.smtp_use_ssl:
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, context=ssl.create_default_context(), timeout=20)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)
            if s.smtp_starttls:
                server.starttls(context=ssl.create_default_context())
        with server:
            if s.smtp_username:
                server.login(s.smtp_username, s.smtp_password or "")
            server.send_message(msg)
        log.info("email sent to=%s subject=%s", msg["To"], msg["Subject"])
    except (smtplib.SMTPException, OSError) as e:
        # Never log the message body: it contains single-use links.
        log.error("email to %s failed: %s", msg["To"], type(e).__name__)


def send_email(to: str, subject: str, paragraphs: list[str], button: tuple[str, str] | None = None) -> None:
    s = get_settings()
    text = "\n\n".join(paragraphs) + (f"\n\n{button[0]}: {button[1]}" if button else "")
    outbox.append({"to": to, "subject": subject, "body": text})
    if s.email_backend != "smtp":
        if s.is_production:
            raise RuntimeError("Set EMAIL_BACKEND=smtp and the SMTP_* settings before production use")
        log.info("DEV EMAIL to=%s subject=%s\n%s", to, subject, text)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.email_from, to, subject
    msg["Message-ID"] = make_msgid(domain=(s.email_from.split("@")[-1].strip("> ") or "localhost"))
    msg.set_content(text)
    msg.add_alternative(_render_html(subject, paragraphs, button), subtype="html")
    if s.app_env == "test":
        _send_smtp(msg)
    else:
        threading.Thread(target=_send_smtp, args=(msg,), daemon=True).start()


def link(path: str) -> str:
    return get_settings().app_base_url.rstrip("/") + path
