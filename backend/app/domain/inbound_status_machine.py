from typing import Any

INBOUND_STATUSES = {
    "new",
    "waiting_client",
    "linked",
    "closed",
    # Legacy statuses (kept for backward compatibility)
    "unassigned",
    "processed",
    "failed",
}

ALLOWED_TRANSITIONS = {
    "new": {"waiting_client", "linked", "closed"},
    "waiting_client": {"linked", "closed"},
    "linked": {"closed"},
    "closed": set(),
    # Legacy transitions
    "unassigned": {"new", "closed"},
    "processed": {"closed"},
    "failed": {"closed"},
}


def validate_transition(from_status: str, to_status: str, inbound: Any) -> bool:
    if to_status == from_status:
        return True
    if from_status not in ALLOWED_TRANSITIONS:
        return False
    if to_status not in INBOUND_STATUSES:
        return False
    if to_status not in ALLOWED_TRANSITIONS[from_status]:
        return False
    if to_status == "linked" and not getattr(inbound, "order_id", None):
        return False
    return True
