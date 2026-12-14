from __future__ import annotations

from dataclasses import dataclass

from app.core.config import settings
from app.services.submission_store import SubmissionRecord


@dataclass(frozen=True)
class PolicyGateResult:
    allowed: bool
    status: str
    reasons: list[str]


def _get_approval_status(submission: SubmissionRecord) -> str:
    payload = submission.payload if isinstance(submission.payload, dict) else {}
    orchestrator = payload.get("orchestrator")
    if not isinstance(orchestrator, dict):
        return "pending" if settings.SUBMISSION_SOFT_APPROVAL_REQUIRED else "not_required"
    value = str(orchestrator.get("approval_status") or "").strip().lower()
    if value in {"pending", "approved", "rejected", "not_required"}:
        return value
    return "pending" if settings.SUBMISSION_SOFT_APPROVAL_REQUIRED else "not_required"


def evaluate_submission_policy(
    submission: SubmissionRecord,
    *,
    action: str,
) -> PolicyGateResult:
    reasons: list[str] = []

    if not settings.SUBMISSION_SOFT_APPROVAL_REQUIRED:
        reasons.append("soft_approval_must_be_enabled")
    if settings.SUBMISSION_AUTOPILOT_ENABLED:
        reasons.append("autopilot_must_be_disabled")

    if action == "export":
        if settings.SUBMISSION_EXPORT_KILL_SWITCH:
            reasons.append("kill_switch_active")
        if "xml/IE513.xml" not in set(submission.artifacts or []):
            reasons.append("xml_missing")
        if "bundle/IE513.xml" not in set(submission.artifacts or []):
            reasons.append("bundle_missing")
        approval_status = _get_approval_status(submission)
        if settings.SUBMISSION_SOFT_APPROVAL_REQUIRED and approval_status != "approved":
            reasons.append("approval_required")

    if reasons:
        return PolicyGateResult(allowed=False, status="fail", reasons=reasons)
    return PolicyGateResult(allowed=True, status="pass", reasons=[])

