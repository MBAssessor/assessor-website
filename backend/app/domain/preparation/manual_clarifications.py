"""Audited operator-known clarification claims, separate from inbound mail.

An attestation is a source claim. It never verifies an external fact, changes a
declaration, or accepts the answer for evidence use without a later review.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from hashlib import sha256

from pydantic import ValidationError
from fastapi import HTTPException
from sqlalchemy import select

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import clarifications
from app.domain.preparation.contracts import ManualClarificationAnswerIn
from app.domain.preparation.description_sources import artifact_digest
from app.domain.preparation.source_inventory import KNOWN_FIELDS
from app.models.draft_document import DraftDocument


ANSWER_KEYS = frozenset({
    "binding", "source_kind", "text", "values", "request", "request_id",
    "intent_sha256", "answer_sha256", "draft_id", "client_id", "question_id",
    "question_sha256", "source_fingerprint", "bound_by", "bound_at",
})
REVIEW_KEYS = frozenset({"accepted", "source_fingerprint", "reviewed_by", "reviewed_at",
                         "applied_to_declaration", "answer_sha256", "fields_sha256",
                         "manual_answer_sha256"})
MAX_HISTORY = 20
MAX_REVISION = 1000


def _request(value) -> tuple[ManualClarificationAnswerIn, dict]:
    try:
        raw = value.model_dump(mode="json") if isinstance(value, ManualClarificationAnswerIn) else value
        model = ManualClarificationAnswerIn.model_validate(raw)
        result = model.model_dump(mode="json")
        artifact_digest(result)
        return model, result
    except (ValidationError, ValueError, TypeError, HTTPException) as exc:
        raise packages.DeclarationAttachmentValidationError(["manual_clarification_request_invalid"]) from exc


def _typed_equal(left, right) -> bool:
    try:
        return artifact_digest(left) == artifact_digest(right)
    except (TypeError, ValueError):
        return False


def _generated_text(fields: list[str], values: list[dict]) -> str:
    selected = {entry["field"]: entry["value"] for entry in values}
    return "\n".join(f"{field}: {selected[field]}" for field in fields)


def _bounded_ledger(draft) -> dict:
    ledger = clarifications._ledger(draft)
    if (type(ledger["revision"]) is not int or ledger["revision"] > MAX_REVISION
            or len(ledger["items"]) > clarifications.MAX_QUESTIONS
            or any(type(item) is not dict for item in ledger["items"])):
        raise packages.DeclarationAttachmentConflictError("clarification_ledger_invalid")
    ids = [item.get("id") for item in ledger["items"]]
    if (any(type(identity) is not str or not identity or len(identity) > 80 for identity in ids)
            or len(set(ids)) != len(ids)):
        raise packages.DeclarationAttachmentConflictError("clarification_ledger_invalid")
    for item in ledger["items"]:
        history = item.get("answer_history", [])
        if type(history) is not list or len(history) > MAX_HISTORY:
            raise packages.DeclarationAttachmentConflictError("clarification_ledger_invalid")
    try:
        artifact_digest(ledger)
    except (TypeError, ValueError) as exc:
        raise packages.DeclarationAttachmentConflictError("clarification_ledger_invalid") from exc
    return ledger


def _answer_valid(item: dict, answer: dict, client_id: int, draft_id: int | None = None) -> bool:
    if type(answer) is not dict or set(answer) != ANSWER_KEYS:
        return False
    if type(item.get("question")) is not str:
        return False
    try:
        question_sha = packages._digest(item["question"])
    except (TypeError, ValueError, UnicodeError):
        return False
    if (answer.get("binding") != "manual_operator_attestation"
            or answer.get("source_kind") != "manual_operator_attestation"
            or type(answer.get("client_id")) is not int or answer["client_id"] != client_id
            or type(draft_id) is not int or draft_id < 1
            or type(answer.get("draft_id")) is not int or answer["draft_id"] != draft_id
            or type(answer.get("bound_by")) is not int or answer["bound_by"] < 1
            or answer.get("question_id") != item.get("id")
            or answer.get("source_fingerprint") != item.get("source_fingerprint")
            or answer.get("question_sha256") != question_sha):
        return False
    try:
        timestamp = datetime.fromisoformat(answer["bound_at"])
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            return False
        _, request = _request(answer["request"])
        fields = item["fields"]
        if (type(fields) is not list or not fields or len(fields) > clarifications.MAX_FIELDS
                or any(type(field) is not str or field not in KNOWN_FIELDS for field in fields)
                or len(set(fields)) != len(fields)):
            return False
        if (not _typed_equal(request, answer["request"])
                or request["request_id"] != answer["request_id"]
                or request["expected_source_fingerprint"] != item["source_fingerprint"]
                or {value["field"] for value in request["values"]} != set(fields)
                or not _typed_equal(request["values"], answer["values"])
                or answer["text"] != _generated_text(fields, request["values"])
                or len(answer["text"]) > clarifications.MAX_ANSWER_CHARS):
            return False
        intent = {"request": request, "actor_id": answer["bound_by"],
                  "draft_id": answer["draft_id"], "client_id": client_id,
                  "question_id": item["id"]}
        if answer["intent_sha256"] != packages._digest(intent):
            return False
        return answer["answer_sha256"] == packages._digest({
            key: value for key, value in answer.items() if key != "answer_sha256"})
    except (KeyError, TypeError, ValueError, packages.DeclarationAttachmentValidationError):
        return False


def _review_valid(item: dict, answer: dict, review: dict | None) -> bool:
    if review is None:
        return True
    try:
        timestamp = datetime.fromisoformat(review["reviewed_at"])
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            return False
    except (KeyError, TypeError, ValueError):
        return False
    return (type(review) is dict and set(review) == REVIEW_KEYS
            and review.get("source_fingerprint") == item.get("source_fingerprint")
            and review.get("manual_answer_sha256") == answer.get("answer_sha256")
            and type(answer.get("text")) is str
            and review.get("answer_sha256") == sha256(answer["text"].encode("utf-8")).hexdigest()
            and review.get("fields_sha256") == packages._digest(item.get("fields"))
            and type(review.get("accepted")) is bool
            and type(review.get("reviewed_by")) is int and review["reviewed_by"] > 0
            and review.get("applied_to_declaration") is False)


def _item_valid(item: dict, client_id: int, draft_id: int | None = None) -> bool:
    answer = item.get("answer")
    has_manual = type(answer) is dict and answer.get("binding") == "manual_operator_attestation"
    history = item.get("answer_history", [])
    if type(history) is not list or len(history) > MAX_HISTORY:
        return False
    has_manual_history = any(type(entry) is dict and type(entry.get("answer")) is dict
                             and entry["answer"].get("binding") == "manual_operator_attestation"
                             for entry in history)
    if (has_manual or has_manual_history) and (type(item.get("source_basis")) is not int
                                                or item["source_basis"] != 2):
        return False
    if type(answer) is dict and answer.get("binding") == "manual_operator_attestation":
        if not _answer_valid(item, answer, client_id, draft_id) or not _review_valid(item, answer, item.get("review")):
            return False
        review = item.get("review")
        status = item.get("status")
        if not (status == "answer_received" and review is None
                or status == "answer_reviewed" and type(review) is dict and review.get("accepted") is True
                or status == "answer_rejected" and type(review) is dict and review.get("accepted") is False):
            return False
    elif type(answer) is dict and ("source_kind" in answer or "request_id" in answer):
        return False
    for entry in history:
        if type(entry) is not dict or set(entry) != {"answer", "review"}:
            return False
        old = entry["answer"]
        if type(old) is dict and old.get("binding") == "manual_operator_attestation":
            if not _answer_valid(item, old, client_id, draft_id) or not _review_valid(item, old, entry["review"]):
                return False
            if type(entry["review"]) is not dict or entry["review"].get("accepted") is not False:
                return False
        elif type(old) is dict and ("source_kind" in old or "request_id" in old):
            return False
    return True


def record_manual_answer(draft_id: int, actor_user_id: int, question_id: str, payload) -> dict:
    """Record one explicit, source-bound claim; only the audit logger commits."""
    if (type(draft_id) is not int or draft_id < 1 or type(actor_user_id) is not int
            or actor_user_id < 1 or type(question_id) is not str or not question_id):
        raise packages.DeclarationAttachmentValidationError(["manual_clarification_target_invalid"])
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        model, request = _request(payload)
        ledger = _bounded_ledger(draft)
        item = clarifications._item(ledger, question_id)
        if any(not _item_valid(candidate, client_id, draft_id) for candidate in ledger["items"]):
            raise packages.DeclarationAttachmentConflictError("clarification_answer_invalid")
        if (type(item.get("fields")) is not list or not item["fields"]
                or len(item["fields"]) > clarifications.MAX_FIELDS
                or any(type(field) is not str or field not in KNOWN_FIELDS for field in item["fields"])
                or len(set(item["fields"])) != len(item["fields"])):
            raise packages.DeclarationAttachmentConflictError("clarification_fields_unsupported")
        if {value.field for value in model.values} != set(item["fields"]):
            raise packages.DeclarationAttachmentValidationError(["manual_clarification_fields_incomplete"])
        fingerprint = clarifications._source_fingerprint(draft, docs)
        intent = {"request": request, "actor_id": actor_user_id, "draft_id": draft_id,
                  "client_id": client_id, "question_id": question_id}
        intent_sha = packages._digest(intent)
        for existing_item in ledger["items"]:
            candidates = [existing_item.get("answer")]
            candidates += [entry.get("answer") for entry in existing_item.get("answer_history", [])]
            for existing in candidates:
                if type(existing) is not dict or existing.get("request_id") != request["request_id"]:
                    continue
                if (existing_item["id"] != question_id or not _answer_valid(existing_item, existing, client_id, draft_id)
                        or existing.get("intent_sha256") != intent_sha):
                    raise packages.DeclarationAttachmentConflictError("manual_clarification_request_changed")
                try:
                    context = clarifications._source_context_fingerprint(db, draft, docs, client_id)
                except packages.DeclarationAttachmentError:
                    context = None
                return clarifications._public(db, client_id, ledger, fingerprint,
                    context_source_fingerprint=context, draft_id=draft_id)
        context = clarifications._source_context_fingerprint(db, draft, docs, client_id)
        if (not clarifications._item_source_current(item, fingerprint, context)
                or item.get("source_basis") != 2
                or item.get("source_fingerprint") != context
                or context != request["expected_source_fingerprint"]):
            raise packages.DeclarationAttachmentConflictError("clarification_source_changed")
        if ledger["revision"] != request["expected_revision"]:
            raise packages.DeclarationAttachmentConflictError("clarification_revision_changed")
        if ledger["revision"] >= MAX_REVISION:
            raise packages.DeclarationAttachmentConflictError("clarification_revision_limit")
        if item.get("status") not in {"question_prepared", "answer_rejected"}:
            raise packages.DeclarationAttachmentConflictError("clarification_answer_already_recorded")
        history = deepcopy(item.get("answer_history", []))
        if item["status"] == "answer_rejected":
            if len(history) >= MAX_HISTORY:
                raise packages.DeclarationAttachmentConflictError("clarification_answer_history_limit")
            history.append({"answer": deepcopy(item.get("answer")), "review": deepcopy(item.get("review"))})
        values = deepcopy(request["values"])
        text = _generated_text(item["fields"], values)
        if len(text) > clarifications.MAX_ANSWER_CHARS:
            raise packages.DeclarationAttachmentValidationError(["manual_clarification_answer_too_long"])
        answer = {"binding": "manual_operator_attestation", "source_kind": "manual_operator_attestation",
                  "text": text, "values": values, "request": deepcopy(request),
                  "request_id": request["request_id"], "intent_sha256": intent_sha,
                  "draft_id": draft_id, "client_id": client_id, "question_id": question_id,
                  "question_sha256": packages._digest(item["question"]),
                  "source_fingerprint": context, "bound_by": actor_user_id, "bound_at": clarifications._now()}
        answer["answer_sha256"] = packages._digest(answer)
        changed = dict(item, answer=answer, answer_history=history, review=None, status="answer_received")
        updated = {"revision": ledger["revision"] + 1,
                   "items": [changed if candidate["id"] == question_id else candidate
                             for candidate in ledger["items"]]}
        try:
            artifact_digest(updated)
        except (TypeError, ValueError) as exc:
            raise packages.DeclarationAttachmentValidationError(["clarification_ledger_limit"]) from exc
        clarifications._save(draft, updated)
        # The question and linked source must still be the same before the sole commit.
        db.flush()
        current_docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft_id)
                                       .order_by(DraftDocument.id).execution_options(populate_existing=True)))
        if (clarifications._source_context_fingerprint(db, draft, current_docs, client_id) != context
                or clarifications._source_fingerprint(draft, current_docs) != fingerprint):
            raise packages.DeclarationAttachmentConflictError("clarification_source_changed")
        result = clarifications._public(db, client_id, updated, fingerprint,
                                       context_source_fingerprint=context, draft_id=draft_id)
        packages.log_event_system(db, "preparation_manual_clarification_answer_recorded",
            client_id=client_id, user_id=actor_user_id,
            meta_dict={"draft_id": draft_id, "question_id": question_id,
                       "request_id": request["request_id"], "intent_sha256": intent_sha,
                       "answer_sha256": answer["answer_sha256"], "revision": updated["revision"]})
        return result
