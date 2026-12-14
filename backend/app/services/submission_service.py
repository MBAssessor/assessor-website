from __future__ import annotations

from app.models.declaration import Declaration
from app.submission.registry import get_provider


def submit_declaration(declaration: Declaration, dry_run: bool) -> dict[str, object]:
    provider = get_provider()
    result = provider.submit(declaration, dry_run=dry_run)
    return {
        "provider": result.provider,
        "mode": result.mode,
        "ok": bool(result.ok),
        "external_reference": result.external_reference,
        "message": result.message,
        "error_code": result.error_code,
        "details": result.details,
    }
