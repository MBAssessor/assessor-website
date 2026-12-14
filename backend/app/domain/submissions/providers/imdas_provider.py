from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import settings


@dataclass(frozen=True)
class ValidationReport:
    ok: bool
    errors: list[str]
    warnings: list[str]
    status_code: int
    raw_response: str


class ImdasEmVartaiProvider:
    """
    iMDAS validate-only provider.
    This class intentionally exposes only validate() for Phase 20.1.
    """

    provider_key = "imdas"
    REMOTE_BLOCKED_REASON = "requires EM-VARTAI test registration + application cert"

    def validate(
        self,
        xml_bytes: bytes | str,
        *,
        schema_profile: str = "ie513",
        correlation_id: str | None = None,
    ) -> ValidationReport:
        xml_text = xml_bytes.decode("utf-8", errors="replace") if isinstance(xml_bytes, bytes) else str(xml_bytes)

        local_report = self._validate_local(xml_text, schema_profile=schema_profile)
        if not local_report.ok:
            return local_report

        mode = (settings.IMDAS_MODE or "mock").strip().lower()
        if mode in {"mock", "local"}:
            return self._validate_local_report(
                local_report=local_report,
                mode=mode,
                correlation_id=correlation_id,
            )
        return self._validate_remote_blocked()

    def _validate_local_report(
        self,
        *,
        local_report: ValidationReport,
        mode: str,
        correlation_id: str | None,
    ) -> ValidationReport:
        return ValidationReport(
            ok=True,
            errors=local_report.errors,
            warnings=local_report.warnings,
            status_code=200,
            raw_response=json.dumps(
                {
                    "mode": mode,
                    "correlation_id": correlation_id,
                    "result": "ok",
                },
                ensure_ascii=False,
            ),
        )

    def _validate_remote_blocked(self) -> ValidationReport:
        raise ValueError(self.REMOTE_BLOCKED_REASON)

    def _validate_local(self, xml_text: str, *, schema_profile: str) -> ValidationReport:
        errors: list[str] = []
        warnings: list[str] = []
        try:
            root = ET.fromstring(xml_text)
        except Exception as exc:
            return ValidationReport(
                ok=False,
                errors=[f"xml_parse_error:{type(exc).__name__}"],
                warnings=[],
                status_code=422,
                raw_response="",
            )

        xsd_path = self._xsd_path(schema_profile)
        if not xsd_path.exists():
            warnings.append(f"xsd_missing:{xsd_path}")
            return ValidationReport(ok=True, errors=errors, warnings=warnings, status_code=200, raw_response="")

        xsd_text = xsd_path.read_text(encoding="utf-8", errors="replace")
        root_tag = root.tag.split("}", 1)[-1]
        declared_names = set(re.findall(r'name\s*=\s*"([A-Za-z0-9_\-:]+)"', xsd_text))
        if declared_names and root_tag not in declared_names:
            errors.append(f"xsd_root_mismatch:{root_tag}")

        return ValidationReport(
            ok=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            status_code=200 if len(errors) == 0 else 422,
            raw_response="",
        )

    def _xsd_path(self, schema_profile: str) -> Path:
        base = Path(settings.IMDAS_XSD_SNAPSHOT_DIR).resolve()
        profile = (schema_profile or "ie513").strip().lower()
        return base / f"{profile}.xsd"

    def _parse_response(self, raw: str) -> dict[str, Any]:
        text = (raw or "").strip()
        if not text:
            return {"ok": True, "errors": [], "warnings": []}
        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                return {"ok": True, "errors": [], "warnings": []}
            ok = bool(data.get("ok", True))
            errors_raw = data.get("errors") if isinstance(data.get("errors"), list) else []
            warnings_raw = data.get("warnings") if isinstance(data.get("warnings"), list) else []
            errors = [str(v) for v in errors_raw if isinstance(v, str)]
            warnings = [str(v) for v in warnings_raw if isinstance(v, str)]
            return {"ok": ok and not errors, "errors": errors, "warnings": warnings}
        except Exception:
            return {"ok": True, "errors": [], "warnings": []}


# Backward-compatible alias for earlier references.
ImdasSubmissionProvider = ImdasEmVartaiProvider
