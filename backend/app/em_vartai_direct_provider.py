from __future__ import annotations

from typing import Callable


AuditHook = Callable[[str, dict], None]


class EmVartaiDirectProvider:
    provider_key = "em_vartai_direct"

    def _emit(self, audit: AuditHook | None, event_type: str, meta: dict | None = None) -> None:
        if audit is not None:
            audit(event_type, meta or {})

    def submit(
        self,
        xml_bytes: bytes,
        *,
        correlation_hint: str | None = None,
        audit: AuditHook | None = None,
    ) -> None:
        self._emit(audit, "EMV_SESSION_REQUESTED", {"correlation_hint": correlation_hint})
        self._emit(
            audit,
            "EMV_SUBMIT_BLOCKED",
            {"reason": "test_onboarding_required", "provider": self.provider_key},
        )
        raise ValueError("EM-VARTAI direct submit blocked: test onboarding required")

    def validate(
        self,
        xml_text: str,
        *,
        schema_profile: str | None = None,
        audit: AuditHook | None = None,
    ) -> None:
        self._emit(audit, "EMV_VALIDATE_REQUESTED", {"schema_profile": schema_profile})
        self._emit(
            audit,
            "EMV_VALIDATE_BLOCKED",
            {"reason": "test_onboarding_required", "provider": self.provider_key},
        )
        raise ValueError("EM-VARTAI direct validate blocked: test onboarding required")
