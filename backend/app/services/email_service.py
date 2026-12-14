import smtplib
import ssl
from email.message import EmailMessage
from typing import Any, Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.audit import log_event


class EmailSendError(Exception):
    """Raised when SMTP send fails."""


def _build_message(
    to_email: str,
    subject: str,
    body_text: str,
    from_email: Optional[str] = None,
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = from_email or settings.SMTP_FROM or settings.SMTP_USER
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)
    return msg


def send_email(
    db: Session,
    request: Request,
    *,
    to_email: str,
    subject: str,
    body_text: str,
    client_id: int | None,
    user_id: int | None,
    template_name: str | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    """
    MVP email sender (SMTP + audit).

    Audit events:
    - email.sent
    - email.failed

    Notes:
    - Requires FastAPI Request to record ip/user_agent in audit log.
    - Uses STARTTLS on port 587 by default.
    """

    # Basic config validation (fail fast, with audit)
    if not settings.SMTP_HOST or not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        err = "SMTP is not configured (SMTP_HOST/SMTP_USER/SMTP_PASSWORD missing)."
        meta_dict = {
            "to": to_email,
            "subject": subject,
            "template": template_name,
            "error": err,
        }
        if meta:
            meta_dict["meta"] = meta

        log_event(
            db=db,
            event_type="email.failed",
            client_id=client_id,
            user_id=user_id,
            request=request,
            meta_dict=meta_dict,
        )
        raise EmailSendError(err)

    msg = _build_message(to_email=to_email, subject=subject, body_text=body_text)

    # STARTTLS (recommended for port 587)
    context = ssl.create_default_context()

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)

        meta_dict = {
            "to": to_email,
            "subject": subject,
            "template": template_name,
            "smtp_host": settings.SMTP_HOST,
            "smtp_port": settings.SMTP_PORT,
        }
        if meta:
            meta_dict["meta"] = meta

        log_event(
            db=db,
            event_type="email.sent",
            client_id=client_id,
            user_id=user_id,
            request=request,
            meta_dict=meta_dict,
        )

    except Exception as e:
        meta_dict = {
            "to": to_email,
            "subject": subject,
            "template": template_name,
            "smtp_host": settings.SMTP_HOST,
            "smtp_port": settings.SMTP_PORT,
            "error": str(e),
        }
        if meta:
            meta_dict["meta"] = meta

        log_event(
            db=db,
            event_type="email.failed",
            client_id=client_id,
            user_id=user_id,
            request=request,
            meta_dict=meta_dict,
        )
        raise EmailSendError(str(e)) from e
