"""Read-only invoice observations for human grouping review.

An observation is one verified document and one extracted invoice identity. It
does not associate packing/transport files or decide declaration boundaries.
"""

from collections import defaultdict
import re

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.evidence import inspect_sources_in_session


IDENTITIES = ("invoice_number", "proforma_number")
OBSERVATION_FIELDS = frozenset((*IDENTITIES, "date", "currency", "total_amount", "seller", "buyer"))
ANCHOR_CODES = frozenset({"INV", "PROFORMA", "OTHER"})
_IDENTITY = re.compile(r"[\w./ -]{1,100}", re.UNICODE)


def _append_unique(items: list[str], code: str) -> None:
    if code not in items:
        items.append(code)


def _verified_identity(value: object) -> bool:
    # The generic source inventory also accepts numeric/bool metadata. Those
    # values cannot safely establish a document identity for grouping.
    return (isinstance(value, str) and bool(_IDENTITY.fullmatch(value))
            and any(char.isalnum() for char in value) and value == value.strip())


def inspect_grouping_proposal(draft_id: int, actor_user_id: int) -> dict:
    """Describe possible invoice identities without persisting or joining files."""
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        evidence = inspect_sources_in_session(db, draft, docs, client_id)

        available = {item["document_id"]: item["available"] for item in evidence["documents"]}
        by_document: dict[int, list[dict]] = defaultdict(list)
        for candidate in evidence["inventory"]["candidates"]:
            source = candidate.get("source") or {}
            if source.get("kind") == "document" and available.get(source.get("document_id")) is True:
                if candidate.get("field") in OBSERVATION_FIELDS:
                    by_document[source["document_id"]].append(candidate)

        groups, unassigned, issues = [], [], []
        if any(evidence["inventory"]["limits"].values()):
            _append_unique(issues, "source_inventory_truncated")
        if any(warning != "inbound_message_not_linked" for warning in evidence["warnings"]):
            _append_unique(issues, "source_context_unavailable")

        for doc in docs:
            doc_available = available.get(doc.id) is True
            code = (doc.doc_code or "").strip().upper()
            descriptor = {"document_id": doc.id, "filename": doc.filename,
                          "doc_code": code, "available": doc_available}
            if not doc_available:
                unassigned.append({**descriptor, "reason": "source_unavailable"})
                _append_unique(issues, "source_unavailable")
                continue
            if code not in ANCHOR_CODES:
                unassigned.append({**descriptor, "reason": "no_explicit_membership"})
                _append_unique(issues, "document_membership_unverified")
                continue
            observations = [item for item in by_document.get(doc.id, [])
                            if item["field"] not in IDENTITIES or _verified_identity(item["value"])]
            invalid_identity = any(item["field"] in IDENTITIES and not _verified_identity(item["value"])
                                   for item in by_document.get(doc.id, []))
            identities = [item for item in observations if item["field"] in IDENTITIES]
            if invalid_identity:
                _append_unique(issues, "invoice_identity_unverified")
            if not identities:
                reason = "invoice_identity_unverified" if invalid_identity else "invoice_identity_missing"
                unassigned.append({**descriptor, "reason": reason})
                _append_unique(issues, reason)
                continue
            if len(identities) > 1:
                _append_unique(issues, "multiple_invoice_identities_in_one_file")
            if code == "OTHER":
                _append_unique(issues, "logical_document_boundaries_unverified")
            for identity in identities:
                group_issues = []
                if len(identities) > 1:
                    group_issues.append("multiple_invoice_identities_in_one_file")
                if code == "OTHER":
                    group_issues.append("logical_document_boundaries_unverified")
                if invalid_identity:
                    group_issues.append("invoice_identity_unverified")
                groups.append({"id": f"document:{doc.id}:{identity['field']}",
                               "document_id": doc.id, "filename": doc.filename,
                               "identity_field": identity["field"],
                               "identity_value": identity["value"],
                               "observations": observations.copy(), "issues": group_issues})

        # The parser has at most two distinct identity fields for each of at most
        # 30 draft documents. Still cap defensively if that contract changes.
        if len(groups) > 60:
            groups = groups[:60]
            _append_unique(issues, "source_inventory_truncated")

        identities_by_value: dict[str, list[dict]] = defaultdict(list)
        hashes: dict[str, set[int]] = defaultdict(set)
        for doc in docs:
            if available.get(doc.id) is True and doc.sha256:
                hashes[doc.sha256].add(doc.id)
        currencies: set[str] = set()
        for group in groups:
            identities_by_value[str(group["identity_value"]).strip().casefold()].append(group)
            currencies.update(str(item["value"]).strip().upper() for item in group["observations"]
                              if item["field"] == "currency")

        for same_number in identities_by_value.values():
            if len({item["document_id"] for item in same_number}) < 2:
                continue
            _append_unique(issues, "same_number_multiple_sources")
            for group in same_number:
                _append_unique(group["issues"], "same_number_multiple_sources")
            for field in ("date", "currency", "total_amount", "seller", "buyer"):
                values = {str(obs["value"]).strip().casefold()
                          for group in same_number for obs in group["observations"]
                          if obs["field"] == field}
                if len(values) > 1:
                    _append_unique(issues, "conflicting_header_values")
                    for group in same_number:
                        _append_unique(group["issues"], "conflicting_header_values")
                    break
        for same_bytes in hashes.values():
            if len(same_bytes) < 2:
                continue
            _append_unique(issues, "possible_duplicate_bytes")
            for group in groups:
                if group["document_id"] in same_bytes:
                    _append_unique(group["issues"], "possible_duplicate_bytes")
        if len(currencies) > 1:
            _append_unique(issues, "different_currencies_require_review")

        return {"evidence_fingerprint": evidence["evidence_fingerprint"],
                "state": "proposal_requires_review", "confirmed": False,
                "ready_for_submission": False, "groups": groups,
                "unassigned_documents": unassigned, "issues": issues,
                "assumptions": ["one_observation_per_file_identity",
                                "document_membership_unverified",
                                "grouping_policy_requires_human"],
                "complete": False}
