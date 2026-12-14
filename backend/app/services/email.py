import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Optional


@dataclass
class EmailSendResult:
    ok: bool
    error: Optional[str] = None


def send_email_smtp(
    *,
    smtp_host: str,
    smtp_port: int,
    smtp_user: Optional[str],
    smtp_password: Optional[str],
    mail_from: str,
    mail_to: str,
    subject: str,
    text_body: str,
    html_body: Optional[str] = None,
) -> EmailSendResult:
    """
    MVP email sender: SMTP + STARTTLS.
    - No async.
    - Raises nothing; returns ok/error string.
    """
    try:
        smtp_host = (smtp_host or "").strip()
        mail_from = (mail_from or "").strip()
        if not smtp_host:
            return EmailSendResult(ok=False, error="SMTP_HOST is not configured")
        if not mail_from:
            return EmailSendResult(ok=False, error="SMTP_FROM is not configured")

        msg = EmailMessage()
        msg["From"] = mail_from
        msg["To"] = mail_to
        msg["Subject"] = subject
        msg.set_content(text_body)

        if html_body:
            msg.add_alternative(html_body, subtype="html")

        context = ssl.create_default_context()

        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()

            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)

            server.send_message(msg)

        return EmailSendResult(ok=True)
    except Exception as e:
        return EmailSendResult(ok=False, error=str(e))
