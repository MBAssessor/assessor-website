from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
import xml.etree.ElementTree as ET
import re

from app.services.arch01summary_reader import find_validate_for_mrn, get_arch01summary_root_default
from app.services.avilda_gateway import upload_xml_to_avilda_sync
from app.services.tradlog2_reader import find_ie599_for_lrn, find_ie599_for_mrn, get_tradlog2_root_default


AuditHook = Callable[[str, dict], None]


@dataclass(frozen=True)
class AvildaSubmissionRef:
    uploaded_at: str
    sha256: str
    mrn: str | None
    correlation_hint: str | None
    storage_path: str
    upload_ok: bool
    upload_status_code: int


@dataclass(frozen=True)
class RemoteValidationReport:
    ok: bool
    errors: list[str]
    status: str | None
    report_date: str | None
    source_file: str
    file_sha256: str


@dataclass(frozen=True)
class Tradlog2Status:
    found: bool
    source_file: str
    file_sha256: str
    message_type: str


class AvildaProvider:
    provider_key = "avilda"

    def __init__(
        self,
        *,
        staging_dir: str | None = None,
        arch_root: str | None = None,
        tradlog2_root: str | None = None,
        upload_base_url: str | None = None,
    ) -> None:
        self._staging_dir = Path(
            staging_dir
            or os.getenv("AVILDA_STAGING_DIR")
            or r"\\SERVER-AS\Avilda\Muitine.Server\sqlserver\storage"
        )
        self._arch_root = arch_root or os.getenv("ARCH01SUMMARY_ROOT") or get_arch01summary_root_default()
        self._tradlog2_root = tradlog2_root or os.getenv("TRADLOG2_ROOT") or get_tradlog2_root_default()
        self._upload_base_url = upload_base_url or os.getenv("AVILDA_UPLOAD_BASE_URL") or "http://server-as:8085"

    def submit(
        self,
        xml_bytes: bytes,
        *,
        correlation_hint: str | None = None,
        audit: AuditHook | None = None,
    ) -> AvildaSubmissionRef:
        sha = hashlib.sha256(xml_bytes).hexdigest()
        uploaded_at = datetime.now(timezone.utc).isoformat()
        base_name = f"{correlation_hint}_{sha}.xml" if correlation_hint else f"{sha}.xml"
        local_path = self._staging_dir / base_name

        self._emit(
            audit,
            "AVILDA_UPLOAD_REQUESTED",
            {"sha256": sha, "uploaded_at": uploaded_at, "correlation_hint": correlation_hint},
        )

        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(xml_bytes)

        try:
            upload_result = upload_xml_to_avilda_sync(
                xml_bytes=xml_bytes,
                filename="declaration.xml",
                base_url=self._upload_base_url,
            )
        except Exception as exc:
            self._emit(
                audit,
                "AVILDA_UPLOAD_FAILED",
                {"sha256": sha, "reason": f"{type(exc).__name__}", "local_path": str(local_path)},
            )
            raise

        event = "AVILDA_UPLOAD_OK" if upload_result.ok else "AVILDA_UPLOAD_FAILED"
        self._emit(
            audit,
            event,
            {
                "sha256": sha,
                "status_code": int(upload_result.status_code),
                "local_path": str(local_path),
            },
        )

        return AvildaSubmissionRef(
            uploaded_at=uploaded_at,
            sha256=sha,
            mrn=None,
            correlation_hint=correlation_hint,
            storage_path=str(local_path),
            upload_ok=bool(upload_result.ok),
            upload_status_code=int(upload_result.status_code),
        )

    def poll_validate(
        self,
        mrn: str,
        *,
        date_hint: str | None = None,
        audit: AuditHook | None = None,
    ) -> RemoteValidationReport | None:
        dates = self._candidate_dates(date_hint)
        self._emit(audit, "AVILDA_VALIDATE_SEARCHED", {"mrn": mrn, "dates": dates, "root": self._arch_root})
        for yymmdd in dates:
            matches = find_validate_for_mrn(
                arch01_root=self._arch_root,
                mrn=mrn,
                yymmdd=yymmdd,
                limit=50,
                fallback_all=True,
            )
            if not matches:
                continue
            picked = sorted(matches, key=lambda m: m.filename, reverse=True)[0]
            report = self._parse_validate_xml(picked.file_path)
            self._emit(
                audit,
                "AVILDA_VALIDATE_FOUND",
                {"mrn": mrn, "filename": picked.filename, "file_sha256": picked.sha256, "date_hint": yymmdd},
            )
            return RemoteValidationReport(
                ok=report["ok"],
                errors=report["errors"],
                status=report["status"],
                report_date=report["date"],
                source_file=str(picked.file_path),
                file_sha256=picked.sha256,
            )
        self._emit(audit, "AVILDA_VALIDATE_NOT_FOUND", {"mrn": mrn, "dates": dates, "root": self._arch_root})
        return None

    def poll_tradlog2(
        self,
        mrn: str,
        *,
        date_hint: str | None = None,
        audit: AuditHook | None = None,
    ) -> Tradlog2Status | None:
        dates = self._candidate_dates(date_hint)
        self._emit(audit, "AVILDA_TRADLOG2_SEARCHED", {"mrn": mrn, "dates": dates, "root": self._tradlog2_root})
        for yymmdd in dates:
            matches = find_ie599_for_mrn(
                tradlog2_root=self._tradlog2_root,
                mrn=mrn,
                yymmdd=yymmdd,
                limit=50,
            )
            if not matches:
                continue
            picked = sorted(matches, key=lambda m: m.filename, reverse=True)[0]
            self._emit(
                audit,
                "AVILDA_TRADLOG2_FOUND",
                {"mrn": mrn, "filename": picked.filename, "file_sha256": picked.sha256, "date_hint": yymmdd},
            )
            return Tradlog2Status(
                found=True,
                source_file=str(picked.file_path),
                file_sha256=picked.sha256,
                message_type=("IE599" if "IE599" in picked.filename.upper() else "UNKNOWN"),
            )
        self._emit(audit, "AVILDA_TRADLOG2_NOT_FOUND", {"mrn": mrn, "dates": dates, "root": self._tradlog2_root})
        return None

    def derive_mrn_from_lrn(
        self,
        lrn: str,
        *,
        date_hint: str | None = None,
        audit: AuditHook | None = None,
    ) -> tuple[str, Tradlog2Status] | None:
        dates = self._candidate_dates(date_hint)
        self._emit(audit, "AVILDA_TRADLOG2_SEARCHED", {"lrn": lrn, "dates": dates, "root": self._tradlog2_root})
        for yymmdd in dates:
            matches = find_ie599_for_lrn(
                tradlog2_root=self._tradlog2_root,
                lrn=lrn,
                yymmdd=yymmdd,
                limit=50,
            )
            if not matches:
                continue
            picked = sorted(matches, key=lambda m: m.filename, reverse=True)[0]
            _, derived_mrn = self._extract_identifiers_from_xml(picked.file_path)
            if not derived_mrn:
                continue
            self._emit(
                audit,
                "AVILDA_TRADLOG2_FOUND",
                {"lrn": lrn, "mrn": derived_mrn, "filename": picked.filename, "file_sha256": picked.sha256, "date_hint": yymmdd},
            )
            status = Tradlog2Status(
                found=True,
                source_file=str(picked.file_path),
                file_sha256=picked.sha256,
                message_type=("IE599" if "IE599" in picked.filename.upper() else "UNKNOWN"),
            )
            return derived_mrn, status
        self._emit(audit, "AVILDA_TRADLOG2_NOT_FOUND", {"lrn": lrn, "dates": dates, "root": self._tradlog2_root})
        return None

    def _candidate_dates(self, date_hint: str | None) -> list[str]:
        if date_hint and len(date_hint) == 6 and date_hint.isdigit():
            return [date_hint]
        today = datetime.now(timezone.utc).date()
        out: list[str] = []
        for i in range(0, 14):
            d = today - timedelta(days=i)
            out.append(d.strftime("%y%m%d"))
        return out

    def _emit(self, audit: AuditHook | None, event_type: str, meta: dict) -> None:
        if audit is not None:
            audit(event_type, meta)

    def _parse_validate_xml(self, path: Path) -> dict:
        try:
            xml_text = path.read_text(encoding="utf-8", errors="replace")
            root = ET.fromstring(xml_text)
        except Exception as exc:
            return {
                "ok": False,
                "status": None,
                "date": None,
                "errors": [f"validate_parse_error:{type(exc).__name__}"],
            }

        status = root.attrib.get("Status")
        report_date = root.attrib.get("Date")
        errors: list[str] = []
        for err in list(root):
            if not err.tag.endswith("Error"):
                continue
            message = None
            for ch in list(err):
                if ch.tag.endswith("message"):
                    message = (ch.text or "").strip()
                    break
            if message:
                errors.append(message)
            else:
                err_type = (err.attrib.get("type") or "").strip()
                pointer = (err.attrib.get("pointer") or "").strip()
                if err_type or pointer:
                    errors.append(f"{err_type}:{pointer}")
        ok = (status or "").strip().lower() in {"ok", "success"} and not errors
        return {"ok": ok, "status": status, "date": report_date, "errors": errors}

    def _extract_identifiers_from_xml(self, path: Path) -> tuple[str | None, str | None]:
        try:
            xml_text = path.read_text(encoding="utf-8", errors="ignore")
            root = ET.fromstring(xml_text)
            lrn: str | None = None
            mrn: str | None = None
            for elem in root.iter():
                tag = elem.tag.rsplit("}", 1)[-1].lower()
                text = (elem.text or "").strip()
                if tag == "lrn" and text:
                    lrn = text
                elif tag == "mrn" and text:
                    mrn = text
            if lrn or mrn:
                return lrn, mrn
        except Exception:
            pass

        try:
            raw = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return None, None
        lrn_match = re.search(r"<\s*lrn\s*>([^<]+)<\s*/\s*lrn\s*>", raw, flags=re.IGNORECASE)
        mrn_match = re.search(r"<\s*mrn\s*>([^<]+)<\s*/\s*mrn\s*>", raw, flags=re.IGNORECASE)
        lrn = lrn_match.group(1).strip() if lrn_match else None
        mrn = mrn_match.group(1).strip() if mrn_match else None
        return lrn, mrn
