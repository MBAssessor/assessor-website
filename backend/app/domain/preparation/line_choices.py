"""Append-only human notation choices for verified invoice numeric cells.

The journal records a review decision only. It never maps, totals, or writes
declaration values, and it never grants submission readiness.
"""

from datetime import datetime, timezone
import hashlib
import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import invoice_lines


LEDGER_KEY = "_preparation_line_choices_v1"
SCOPE = "invoice_line_numeric_notation_choices"
MAX_ENTRIES = 200
MAX_LEDGER_BYTES = 1_000_000
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_NOTATIONS = frozenset({"integer_exact", "decimal_dot", "decimal_comma"})
_NUMERIC = frozenset({"quantity", "unit_price", "line_amount", "net_weight", "gross_weight"})
_INTEGER = re.compile(r"[0-9]{1,16}\Z")
_DOT = re.compile(r"[0-9]{1,16}\.[0-9]{1,6}\Z")
_COMMA = re.compile(r"[0-9]{1,16},[0-9]{1,6}\Z")
_RECEIPT_KEYS = frozenset({
    "contract_version", "scope", "revision", "request_id", "request_intent_sha256",
    "receipt_sha256", "draft_id", "client_id", "actor_id", "recorded_at",
    "line_evidence_fingerprint", "request", "choices",
})
_CHOICE_KEYS = frozenset({
    "candidate_id", "observation_id", "field", "raw_value", "column",
    "cell_kind", "source", "notation", "decimal_value", "reason", "context",
})


def _safe_text(value):
    return (type(value) is str and value.encode("utf-8", errors="strict") is not None
            and all(ord(char) >= 32 and not 0x7f <= ord(char) <= 0x9f for char in value))


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LineChoiceSelectionIn(_Input):
    candidate_id: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    observation_id: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    notation: str = Field(strict=True)
    reason: str = Field(min_length=3, max_length=1000, strict=True)

    @field_validator("notation")
    @classmethod
    def valid_notation(cls, value):
        if value not in _NOTATIONS:
            raise ValueError("notation_invalid")
        return value

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, value):
        try:
            if not _safe_text(value):
                raise ValueError("reason_invalid")
        except UnicodeError as exc:
            raise ValueError("reason_invalid") from exc
        return value


class LineChoicesIn(_Input):
    request_id: str = Field(strict=True)
    expected_revision: int = Field(ge=0, strict=True)
    expected_line_evidence_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    selections: list[LineChoiceSelectionIn] = Field(min_length=1, max_length=20)
    reviewed_values: bool = Field(strict=True)

    @field_validator("request_id")
    @classmethod
    def canonical_uuid(cls, value):
        try:
            if str(UUID(value)) != value:
                raise ValueError("request_id_invalid")
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("request_id_invalid") from exc
        return value

    @field_validator("selections", mode="before")
    @classmethod
    def real_list(cls, value):
        if type(value) is not list:
            raise ValueError("selections_invalid")
        return value

    @model_validator(mode="after")
    def explicit_unique_review(self):
        if self.reviewed_values is not True:
            raise ValueError("reviewed_values_required")
        keys = [(item.candidate_id, item.observation_id) for item in self.selections]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate_selection")
        return self


def _hash(value):
    return type(value) is str and bool(_SHA.fullmatch(value))


def _valid_choice(choice, selection):
    if type(choice) is not dict:
        return False
    keys = _CHOICE_KEYS | ({"coordinate"} if "coordinate" in choice else set())
    if set(choice) != keys or type(choice.get("source")) is not dict:
        return False
    if (choice.get("candidate_id") != selection["candidate_id"]
            or choice.get("observation_id") != selection["observation_id"]
            or choice.get("notation") != selection["notation"]
            or choice.get("reason") != selection["reason"]
            or type(choice.get("field")) is not str or choice["field"] not in _NUMERIC
            or type(choice.get("column")) is not int or not 1 <= choice["column"] <= 40
            or choice.get("cell_kind") != "literal"
            or type(choice.get("raw_value")) is not str or len(choice["raw_value"]) > 1_000
            or type(choice.get("decimal_value")) is not str
            or not isinstance(choice.get("context"), dict)
            or set(choice["context"]) != {"unit", "currency", "mass_unit"}):
        return False
    raw, notation, decimal = choice["raw_value"], choice["notation"], choice["decimal_value"]
    exact = (_INTEGER.fullmatch(raw) and notation == "integer_exact" and decimal == raw
             or _DOT.fullmatch(raw) and notation == "decimal_dot" and decimal == raw
             or _COMMA.fullmatch(raw) and notation == "decimal_comma" and decimal == raw.replace(",", "."))
    source = choice["source"]
    if (not exact or set(source) != {"document_id", "original_sha256", "artifact_sha256", "location"}
            or type(source["document_id"]) is not int or source["document_id"] <= 0
            or not _hash(source["original_sha256"]) or not _hash(source["artifact_sha256"])
            or type(source["location"]) is not dict
            or type(source["location"].get("row")) is not int
            or not 1 <= source["location"]["row"] <= 1_048_576):
        return False
    if "coordinate" in choice and (type(choice["coordinate"]) is not str
                                   or len(choice["coordinate"]) > 10):
        return False
    return all(value is None or type(value) is str and len(value) <= 1_000
               for value in choice["context"].values())


def _valid_receipt(item, draft_id, client_id, expected_revision):
    if type(item) is not dict or set(item) != _RECEIPT_KEYS:
        return False
    request = item.get("request")
    try:
        parsed = LineChoicesIn.model_validate(request)
        normalized = parsed.model_dump(mode="json")
        timestamp = datetime.fromisoformat(item["recorded_at"])
        encoded = packages._json({key: value for key, value in item.items() if key != "receipt_sha256"}).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError, KeyError):
        return False
    if (item["contract_version"] != 1 or item["scope"] != SCOPE
            or type(item["revision"]) is not int or item["revision"] != expected_revision
            or item["request_id"] != parsed.request_id
            or type(item["draft_id"]) is not int or item["draft_id"] != draft_id
            or type(item["client_id"]) is not int or item["client_id"] != client_id
            or type(item["actor_id"]) is not int or item["actor_id"] <= 0
            or timestamp.tzinfo is None or timestamp.utcoffset() is None
            or not _hash(item["request_intent_sha256"])
            or not _hash(item["receipt_sha256"])
            or not _hash(item["line_evidence_fingerprint"])
            or item["line_evidence_fingerprint"] != parsed.expected_line_evidence_fingerprint
            or parsed.expected_revision != expected_revision - 1
            or item["request_intent_sha256"] != _intent(draft_id, client_id, item["actor_id"], normalized)
            or item["receipt_sha256"] != hashlib.sha256(encoded).hexdigest()
            or type(item["choices"]) is not list
            or len(item["choices"]) != len(normalized["selections"])):
        return False
    try:
        return all(_valid_choice(choice, selection)
                   for choice, selection in zip(item["choices"], normalized["selections"]))
    except (TypeError, ValueError, KeyError, UnicodeError, RecursionError):
        return False


def _intent(draft_id, client_id, actor_id, request):
    return packages._digest({"draft_id": draft_id, "client_id": client_id,
                             "actor_id": actor_id, "request": request})


def _ledger(draft, client_id):
    data = draft.extracted_data
    if type(data) is not dict:
        raise packages.DeclarationAttachmentConflictError("line_choices_ledger_invalid")
    ledger = data.get(LEDGER_KEY, {"contract_version": 1, "revision": 0, "entries": []})
    if (type(ledger) is not dict or set(ledger) != {"contract_version", "revision", "entries"}
            or ledger["contract_version"] != 1 or type(ledger["revision"]) is not int
            or type(ledger["entries"]) is not list or len(ledger["entries"]) > MAX_ENTRIES
            or ledger["revision"] != len(ledger["entries"])):
        raise packages.DeclarationAttachmentConflictError("line_choices_ledger_invalid")
    try:
        if len(packages._json(ledger).encode("utf-8")) > MAX_LEDGER_BYTES:
            raise ValueError("limit")
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError("line_choices_ledger_invalid") from exc
    seen = set()
    try:
        for revision, item in enumerate(ledger["entries"], 1):
            if not _valid_receipt(item, draft.id, client_id, revision) or item["request_id"] in seen:
                raise packages.DeclarationAttachmentConflictError("line_choices_ledger_invalid")
            seen.add(item["request_id"])
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError, KeyError) as exc:
        raise packages.DeclarationAttachmentConflictError("line_choices_ledger_invalid") from exc
    return ledger


def _response(lines, ledger, *, changed=False, idempotent=False):
    fingerprint = lines["line_evidence_fingerprint"]
    return {"contract_version": 1, "scope": SCOPE,
            "revision": ledger["revision"], "line_evidence_fingerprint": fingerprint,
            "entries": [{"receipt": item,
                         "state": "current" if item["line_evidence_fingerprint"] == fingerprint else "stale"}
                        for item in ledger["entries"]],
            "ok": True, "changed": changed, "idempotent": idempotent,
            "requires_review": True, "eligible_for_mapping": False,
            "ready": False, "ready_for_submission": False, "handoff_available": False}


def inspect_line_choices(draft_id, actor_id):
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        ledger = _ledger(draft, client_id)
        lines = invoice_lines.inspect_invoice_lines_in_session(db, draft, docs, client_id)
        return _response(lines, ledger)


def _refresh_lines(db, draft_id, actor_id, expected_fingerprint):
    # Draft lock serializes journal writers; documents and actor state still
    # need a fresh query, including documents added after the first inspection.
    db.expire_all()
    draft, docs, client_id = packages._context(db, draft_id, actor_id)
    lines = invoice_lines.inspect_invoice_lines_in_session(db, draft, docs, client_id)
    if lines["line_evidence_fingerprint"] != expected_fingerprint:
        raise packages.DeclarationAttachmentConflictError("line_choices_evidence_stale")
    return draft, lines


def record_line_choices(draft_id, actor_id, **payload):
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        request = LineChoicesIn.model_validate(payload)
        normalized = request.model_dump(mode="json")
        ledger = _ledger(draft, client_id)
        lines = invoice_lines.inspect_invoice_lines_in_session(db, draft, docs, client_id)
        fingerprint = lines["line_evidence_fingerprint"]
        if request.expected_line_evidence_fingerprint != fingerprint:
            raise packages.DeclarationAttachmentConflictError("line_choices_evidence_stale")
        intent = _intent(draft_id, client_id, actor_id, normalized)
        prior = next((item for item in ledger["entries"] if item["request_id"] == request.request_id), None)
        if prior is not None:
            if prior["request_intent_sha256"] != intent:
                raise packages.DeclarationAttachmentConflictError("line_choices_request_reused")
            _, fresh = _refresh_lines(db, draft_id, actor_id, fingerprint)
            return _response(fresh, ledger, idempotent=True)
        if request.expected_revision != ledger["revision"]:
            raise packages.DeclarationAttachmentConflictError("line_choices_revision_changed")
        if len(ledger["entries"]) >= MAX_ENTRIES:
            raise packages.DeclarationAttachmentConflictError("line_choices_limit")
        candidates = {item["candidate_id"]: item for item in lines["candidates"]}
        choices = []
        for selection in normalized["selections"]:
            candidate = candidates.get(selection["candidate_id"])
            if candidate is None or candidate.get("description_transfer_available") is not True:
                raise packages.DeclarationAttachmentConflictError("line_choices_candidate_unavailable")
            proposals = candidate.get("value_proposals") or {}
            observation = next((item for item in proposals.get("numeric_observations", [])
                                if item.get("id") == selection["observation_id"]), None)
            option = next((item for item in (observation or {}).get("options", [])
                           if item.get("notation") == selection["notation"]), None)
            if (observation is None or option is None or observation.get("cell_kind") != "literal"
                    or observation.get('field') == 'unit_price'):
                raise packages.DeclarationAttachmentConflictError("line_choices_option_unavailable")
            choice = {"candidate_id": selection["candidate_id"],
                      "observation_id": selection["observation_id"],
                      "field": observation["field"], "raw_value": observation["raw_value"],
                      "column": observation["column"], "cell_kind": observation["cell_kind"],
                      "source": observation["source"], "notation": selection["notation"],
                      "decimal_value": option["decimal_value"], "reason": selection["reason"],
                      "context": dict(proposals["context"])}
            if "coordinate" in observation:
                choice["coordinate"] = observation["coordinate"]
            if not _valid_choice(choice, selection):
                raise packages.DeclarationAttachmentConflictError("line_choices_option_unavailable")
            choices.append(choice)
        draft, fresh = _refresh_lines(db, draft_id, actor_id, fingerprint)
        item = {"contract_version": 1, "scope": SCOPE, "revision": ledger["revision"] + 1,
                "request_id": request.request_id, "request_intent_sha256": intent,
                "draft_id": draft_id, "client_id": client_id, "actor_id": actor_id,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "line_evidence_fingerprint": fingerprint, "request": normalized,
                "choices": choices}
        item["receipt_sha256"] = packages._digest(item)
        if not _valid_receipt(item, draft_id, client_id, ledger["revision"] + 1):
            raise packages.DeclarationAttachmentConflictError("line_choices_receipt_invalid")
        updated = {"contract_version": 1, "revision": ledger["revision"] + 1,
                   "entries": [*ledger["entries"], item]}
        if len(packages._json(updated).encode("utf-8")) > MAX_LEDGER_BYTES:
            raise packages.DeclarationAttachmentConflictError("line_choices_limit")
        draft.extracted_data = {**draft.extracted_data, LEDGER_KEY: updated}
        result = _response(fresh, updated, changed=True)
        packages.log_event_system(db, "preparation_line_choices_recorded",
                                  client_id=client_id, user_id=actor_id,
                                  meta_dict={"draft_id": draft_id, "request_id": request.request_id,
                                             "revision": updated["revision"],
                                             "line_evidence_fingerprint": fingerprint,
                                             "receipt_sha256": item["receipt_sha256"]})
        return result
