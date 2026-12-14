"""Pure proposed wording from explicitly selected, UNVERIFIED description claims.

This is an editorial candidate only. It does not authenticate evidence, approve
facts, assess sufficiency, change a draft, or provide a declaration handoff.
"""

import hashlib
import json
import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.preparation.description_facts import (
    PROPERTIES,
    evaluate_description_fact_claims,
)


COMPOSITION_VERSION = 1
MAX_PROPOSED_CHARACTERS = 512
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_LABELS = {
    "article": "Article",
    "model": "Model",
    "material": "Material",
    "composition": "Composition",
    "purpose": "Purpose",
    "packaging": "Packaging",
}


def _safe_text(value):
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise ValueError("unsafe_text") from exc
    if not value.strip() or any(unicodedata.category(char)[0] == "C" or
                                unicodedata.category(char) in {"Zl", "Zp"} for char in value):
        raise ValueError("unsafe_text")
    return value


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")


class FactSelection(_Strict):
    fact_id: str = Field(strict=True, min_length=64, max_length=64)
    reason: str = Field(strict=True, min_length=1, max_length=256)

    @field_validator("fact_id")
    @classmethod
    def valid_fact_id(cls, value):
        if not _SHA256.fullmatch(value):
            raise ValueError("invalid_fact_id")
        return value

    @field_validator("reason")
    @classmethod
    def safe_reason(cls, value):
        return _safe_text(value)


class CompositionRequest(_Strict):
    expected_policy_result_fingerprint: str = Field(strict=True, min_length=64, max_length=64)
    selections: list[FactSelection] = Field(max_length=200)

    @field_validator("expected_policy_result_fingerprint")
    @classmethod
    def valid_fingerprint(cls, value):
        if not _SHA256.fullmatch(value):
            raise ValueError("invalid_policy_fingerprint")
        return value

    @field_validator("selections", mode="before")
    @classmethod
    def literal_list(cls, value):
        if type(value) is not list:
            raise ValueError("selections_list_required")
        return value


def compose_description_claims(facts_payload, *, expected_policy_result_fingerprint,
                               selections):
    """Return a bounded candidate or blockers, always with the entire policy report.

    Every call evaluates the raw claims afresh. The expected fingerprint guards
    the caller's policy view; caller-supplied policy reports are never trusted.
    """
    policy = evaluate_description_fact_claims(facts_payload)
    request = CompositionRequest.model_validate({
        "expected_policy_result_fingerprint": expected_policy_result_fingerprint,
        "selections": selections,
    })
    if request.expected_policy_result_fingerprint != policy["result_fingerprint"]:
        raise ValueError("stale_policy_result_fingerprint")

    by_id = {candidate["fact_id"]: candidate for candidate in policy["candidates"]}
    selected = {}
    seen_ids = set()
    for selection in request.selections:
        fact_id = selection.fact_id
        if fact_id in seen_ids:
            raise ValueError("duplicate_fact_selection")
        seen_ids.add(fact_id)
        fact = by_id.get(fact_id)
        if fact is None:
            raise ValueError("unknown_fact_selection")
        if fact["policy_state"] != "candidate_requires_review":
            raise ValueError("excluded_fact_selection")
        key = (fact["property"], fact["attribute"])
        if key in selected:
            raise ValueError("duplicate_property_selection")
        # The policy permits a few display-confusing Unicode controls in a
        # literal/attribute; composition rejects them before presenting text.
        _safe_text(fact["literal"])
        if fact["attribute"] is not None:
            _safe_text(fact["attribute"])
        selected[key] = (fact, selection.reason)

    original_names = [
        {"fact_id": fact["fact_id"], "literal": fact["literal"],
         "source": fact["source"], "policy_state": fact["policy_state"],
         "policy_reasons": fact["policy_reasons"]}
        for fact in policy["candidates"]
        if fact["property"] == "name"
    ]

    blockers = []
    if ("name", None) not in selected:
        blockers.append("explicit_name_selection_required")
    for slot in policy["properties"]:
        if slot["state"] == "differing_literals_require_review":
            blockers.append("differing_literals:" + slot["property"] +
                            (":" + slot["attribute"] if slot["attribute"] is not None else ""))

    ordered = sorted(selected.items(), key=lambda entry: (
        PROPERTIES.index(entry[0][0]), entry[0][1] or ""))
    provenance = []
    pieces = []
    for (prop, attribute), (fact, reason) in ordered:
        literal = fact["literal"]
        if prop == "name":
            piece = literal
        elif prop == "specification":
            piece = "Specification (" + attribute + "): " + literal
        else:
            piece = _LABELS[prop] + ": " + literal
        pieces.append(piece)
        provenance.append({"property": prop, "attribute": attribute,
                           "fact_id": fact["fact_id"], "literal": literal,
                           "source": fact["source"],
                           "selection_reason": reason})

    wording = "; ".join(pieces) if not blockers else None
    if wording is not None and len(wording) > MAX_PROPOSED_CHARACTERS:
        blockers.append("proposed_wording_too_long")
        wording = None

    result = {
        "contract_version": 1,
        "composition_version": COMPOSITION_VERSION,
        "scope": "unverified_proposed_description_wording",
        "policy_report": policy,
        "policy_input_fingerprint": policy["input_fingerprint"],
        "policy_result_fingerprint": policy["result_fingerprint"],
        "selections": [{"fact_id": fact["fact_id"], "reason": reason}
                       for _, (fact, reason) in ordered],
        "original_name_claims": original_names,
        "proposed_wording": wording,
        "proposed_property_provenance": provenance,
        "blockers": blockers,
        "approved_final_text": None,
        "source_evidence_verified": False,
        "description_sufficiency_assessed": False,
        "complete": False,
        "approved": False,
        "changed": False,
        "eligible_for_mapping": False,
        "business_rules_checked": False,
        "ready_for_submission": False,
        "handoff_available": False,
    }
    result["composition_fingerprint"] = _digest(result)
    return result
