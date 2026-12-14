from __future__ import annotations

from dataclasses import dataclass

from app.services.declaration_storage import load_declaration
from app.services.submission_store import SubmissionRecord


@dataclass(frozen=True)
class ActionDecision:
    allowed: bool
    status_code: int | None = None
    reason: str | None = None


def _allow() -> ActionDecision:
    return ActionDecision(allowed=True)


def _deny(status_code: int, reason: str) -> ActionDecision:
    return ActionDecision(allowed=False, status_code=status_code, reason=reason)


def decide_generate_xml(submission: SubmissionRecord) -> ActionDecision:
    if submission.status == "cancelled":
        return _deny(409, "Cannot generate XML: submission is cancelled")
    if submission.status == "exported":
        return _deny(409, "Cannot generate XML: submission is already exported")

    stored = load_declaration(submission.order_id)
    if not stored:
        return _deny(422, "Cannot generate XML: declaration data not found")
    if not stored.data_json:
        return _deny(422, "Cannot generate XML: declaration data is empty")

    return _allow()


def decide_export_bundle(submission: SubmissionRecord) -> ActionDecision:
    if submission.status == "cancelled":
        return _deny(409, "Cannot export bundle: submission is cancelled")
    if submission.status == "exported":
        return _deny(409, "Cannot export bundle: submission is already exported")
    if "xml/IE513.xml" not in submission.artifacts:
        return _deny(422, "Cannot export bundle: XML not generated. Call generate_xml first.")
    return _allow()
