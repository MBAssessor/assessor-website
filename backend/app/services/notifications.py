from __future__ import annotations

from typing import Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.email_service import EmailSendError, send_email
from app.services.notification_templates import render_template


def send_order_email(
    *,
    db: Session,
    request: Request,
    client_id: int | None,
    actor_user_id: int | None,
    template: str,
    mail_to: str,
    order_id: int,
    order_no: Optional[str] = None,
) -> dict:
    """
    Sends email using template + SMTP settings.

    IMPORTANT:
    - Audit events are written by email_service.send_email():
      - email.sent
      - email.failed

    Returns dict: {ok: bool, error?: str}
    """
    payload = render_template(
        template,
        app_base_url=settings.APP_BASE_URL,
        order_id=order_id,
        order_no=order_no,
    )

    subject = payload["subject"]
    text_body = payload["text"]

    # MVP: send text only (HTML can be added later if needed)
    try:
        send_email(
            db=db,
            request=request,
            to_email=mail_to,
            subject=subject,
            body_text=text_body,
            client_id=client_id,
            user_id=actor_user_id,
            template_name=template,
            meta={
                "order_id": order_id,
                "order_no": order_no,
            },
        )
        return {"ok": True}
    except EmailSendError as e:
        return {"ok": False, "error": str(e)}
