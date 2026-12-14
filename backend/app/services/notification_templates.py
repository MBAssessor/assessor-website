from __future__ import annotations

from typing import Optional


def _safe_join(base: str, path: str) -> str:
    base = (base or "").rstrip("/")
    path = (path or "").lstrip("/")
    if not base:
        return f"/{path}"
    return f"{base}/{path}"


def render_template(
    template: str,
    *,
    app_base_url: str,
    order_id: int,
    order_no: Optional[str] = None,
) -> dict:
    """
    MVP templates: simple strings, no Jinja.
    Returns dict: {subject, text, html}
    """
    order_label = order_no or f"#{order_id}"
    order_url = _safe_join(app_base_url, f"orders/{order_id}")

    if template == "order_received":
        subject = f"Order received {order_label}"
        text = (
            f"We received your order {order_label}.\n"
            f"You can follow status here: {order_url}\n"
        )
        html = (
            f"<p>We received your order <b>{order_label}</b>.</p>"
            f"<p>Follow status here: <a href='{order_url}'>{order_url}</a></p>"
        )
        return {"subject": subject, "text": text, "html": html}

    if template == "customs_request":
        subject = f"Customs request for order {order_label}"
        text = (
            f"Customs has requested additional information for order {order_label}.\n"
            f"Please review and respond in the portal: {order_url}\n"
        )
        html = (
            f"<p>Customs has requested additional information for order <b>{order_label}</b>.</p>"
            f"<p>Please review and respond in the portal: <a href='{order_url}'>{order_url}</a></p>"
        )
        return {"subject": subject, "text": text, "html": html}

    if template == "ex1_received":
        subject = f"EX1 received for order {order_label}"
        text = (
            f"EX1 document was received for order {order_label}.\n"
            f"See details in the portal: {order_url}\n"
        )
        html = (
            f"<p>EX1 document was received for order <b>{order_label}</b>.</p>"
            f"<p>See details in the portal: <a href='{order_url}'>{order_url}</a></p>"
        )
        return {"subject": subject, "text": text, "html": html}

    raise ValueError(f"Unknown template: {template}")
