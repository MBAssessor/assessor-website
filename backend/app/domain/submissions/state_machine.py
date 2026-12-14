from __future__ import annotations

from dataclasses import dataclass
import json

MANUAL_TEST_KEY = 'record_ie515_test_v1'
MANUAL_TEST_KEYS = frozenset({'record_ie515_test_v1', 'bap_one_xml_v1'})


class ManualTestOnly(ValueError):
    def __init__(self):
        super().__init__('BAP_ONE_XML_MANUAL_ONLY')


def is_manual_test(row) -> bool:
    owner = row.get('record_submission_id') if isinstance(row, dict) else getattr(row, 'record_submission_id', None)
    if owner is not None:
        return True
    value = row.get('last_result_json') if isinstance(row, dict) else getattr(row, 'last_result_json', None)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return any(key in value for key in MANUAL_TEST_KEYS)
    return isinstance(value, dict) and any(key in value for key in MANUAL_TEST_KEYS)


def require_ordinary_submission(row) -> None:
    if is_manual_test(row):
        raise ManualTestOnly()


# Canonical order submission lifecycle (Phase 17.1).
CANONICAL_STATUSES = {
    "draft",
    "queued",
    "sending",
    "submitted",
    "awaiting_response",
    "accepted",
    "rejected",
    "failed",
}

TERMINAL_STATUSES = {"accepted", "rejected", "failed"}

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"queued"},
    "queued": {"sending"},
    "sending": {"submitted", "queued", "failed"},
    "submitted": {"awaiting_response", "accepted", "rejected", "failed"},
    "awaiting_response": {"accepted", "rejected", "failed"},
    "accepted": set(),
    "rejected": set(),
    "failed": set(),
}


@dataclass(frozen=True)
class TransitionDecision:
    allowed: bool
    code: str


class SubmissionStateMachineError(ValueError):
    def __init__(self, code: str, from_status: str, to_status: str):
        super().__init__(code)
        self.code = code
        self.from_status = from_status
        self.to_status = to_status


def can_transition(from_status: str, to_status: str) -> bool:
    from_s = (from_status or "").strip()
    to_s = (to_status or "").strip()
    if not from_s or not to_s:
        return False
    if from_s not in CANONICAL_STATUSES or to_s not in CANONICAL_STATUSES:
        return False
    if from_s == to_s:
        return True
    return to_s in ALLOWED_TRANSITIONS.get(from_s, set())


def validate_transition(from_status: str, to_status: str) -> None:
    from_s = (from_status or "").strip()
    to_s = (to_status or "").strip()
    if not from_s or not to_s:
        raise SubmissionStateMachineError("status_required", from_s, to_s)
    if from_s not in CANONICAL_STATUSES:
        raise SubmissionStateMachineError("invalid_from_status", from_s, to_s)
    if to_s not in CANONICAL_STATUSES:
        raise SubmissionStateMachineError("invalid_to_status", from_s, to_s)
    if from_s == to_s:
        return
    if to_s not in ALLOWED_TRANSITIONS.get(from_s, set()):
        raise SubmissionStateMachineError("invalid_transition", from_s, to_s)


def should_retry(*, retry_count: int, max_retries: int) -> bool:
    return int(retry_count) < int(max_retries)


def compute_backoff_seconds(*, retry_count: int, base_seconds: int = 30, max_seconds: int = 900) -> int:
    base = max(int(base_seconds), 1)
    cap = max(int(max_seconds), base)
    # retry_count=0 -> base, retry_count=1 -> base*2, ...
    delay = base * (2 ** max(int(retry_count), 0))
    return min(delay, cap)


def next_status_for_attempt(
    *,
    current_status: str,
    provider_ok: bool,
    retry_count: int,
    max_retries: int,
) -> tuple[str, int | None]:
    """
    Determine status transition for a send attempt.

    Returns:
    - (to_status, next_retry_seconds)
    - next_retry_seconds is None for non-retry transitions.
    """
    cur = (current_status or "").strip()
    if cur != "sending":
        raise SubmissionStateMachineError("attempt_requires_sending", cur, "")

    if provider_ok:
        return "submitted", None

    if should_retry(retry_count=retry_count, max_retries=max_retries):
        backoff = compute_backoff_seconds(retry_count=retry_count)
        return "queued", backoff
    return "failed", None
