"""Internal, source-bound clarification ledger. No mail or declaration writes."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from email.feedparser import BytesFeedParser
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from app.core.config import get_imap_storage_dir
from app.domain.declarations import attachment_packager as packages
from app.models.inbound_message import InboundMessage
from app.utils.email_parse import _decode_part_payload, _html_to_text


LEDGER_KEY = "_preparation_clarifications"
MAX_QUESTIONS = 30
MAX_FIELDS = 20
MAX_QUESTION_CHARS = 2000
MAX_ANSWER_CHARS = 4000
# Match the existing inbound message envelope; attachment bytes are not body bytes.
MAX_EML_BYTES = 40 * 1024 * 1024
EML_PARSE_CHUNK_BYTES = 64 * 1024
# A normal 40 MiB base64 MIME envelope uses about 552k physical lines.
# Bound line/header objects as well as MIME nodes before invoking stdlib email.
MAX_EML_PHYSICAL_LINES = 1_000_000
MAX_BODY_BYTES = 1024 * 1024
MAX_MIME_PARTS = 256
MAX_MIME_DEPTH = 30


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _source_fingerprint(draft, docs) -> str:
    """Legacy v1 binding: keep exact semantics for existing ledger entries."""
    snapshot = packages._snapshot(draft, docs)
    snapshot["data"].pop(LEDGER_KEY, None)
    return packages._digest(snapshot)


def _inbound_source_context(db, draft, docs, client_id: int):
    """Resolve one original mail through the existing immutable working lineage.

    Never populate the working FK, choose a client reply, or fall back after a
    broken working relation. The caller still verifies bounded original EML.
    """
    from app.domain.drafts import working_sources
    link = working_sources.relation(db, draft.id)
    if link is None:
        return draft.inbound_message_id, None
    try:
        lineage = working_sources.lineage_snapshot(db, draft, client_id)
        working_sources.require(type(lineage) is dict and type(lineage.get('document_map')) is list
                                and 0 < len(docs) == len(lineage['document_map']) <= 30,
                                'working_source_documents_invalid')
        parent = None
        for doc in docs:
            pair = working_sources.source_pair(db, draft, doc, client_id)
            working_sources.require(pair is not None, 'working_parent_source_changed')
            resolved, _ = pair
            working_sources.require(resolved.id == lineage['parent_draft_id'], 'working_parent_source_changed')
            parent = resolved
        working_sources.require({doc.id for doc in docs} == {row['working_document_id'] for row in lineage['document_map']},
                                'working_document_map_invalid')
        working_sources.require(parent is not None and working_sources.positive(parent.inbound_message_id),
                                'working_parent_invalid')
        return parent.inbound_message_id, {
            'kind': 'working_parent', 'parent_draft_id': parent.id,
            'parent_source_sha256': lineage['parent_source_sha256']}
    except working_sources.WorkingVersionConflict:
        raise packages.DeclarationAttachmentConflictError('preparation_working_source_unavailable') from None


def _source_context_fingerprint(db, draft, docs, client_id: int) -> str:
    """v2 input context, independent of staff-produced summary output.

    The original message is bound by verified raw and decoded-body bytes. An
    explicitly linked but missing/unsafe message fails closed; an unlinked draft
    has a distinct None marker and may still use a verified reply message.
    """
    snapshot = packages._snapshot(draft, docs)
    snapshot["data"].pop("summary", None)
    original = None
    inbound_id, inherited = _inbound_source_context(db, draft, docs, client_id)
    if inbound_id is not None:
        source = _verified_inbound(db, client_id, inbound_id)
        original = {"inbound_message_id": inbound_id,
                    "raw_eml_sha256": source["raw_eml_sha256"],
                    "body_sha256": source["body_sha256"]}
        if inherited is not None:
            original['inherited_source'] = inherited
    return packages._digest({"source_basis": 2, "snapshot": snapshot, "original": original})


def _item_source_current(item: dict, full_fingerprint: str, context_fingerprint: str | None) -> bool:
    basis = item.get("source_basis", 1)
    if basis == 2:
        return context_fingerprint is not None and item.get("source_fingerprint") == context_fingerprint
    if basis == 1:
        return item.get("source_fingerprint") == full_fingerprint
    return False


def _ledger(draft) -> dict:
    value = (draft.extracted_data or {}).get(LEDGER_KEY)
    if value is None:
        return {"revision": 0, "items": []}
    if (not isinstance(value, dict) or type(value.get("revision")) is not int
            or value["revision"] < 0 or not isinstance(value.get("items"), list)):
        raise packages.DeclarationAttachmentConflictError("clarification_ledger_invalid")
    return value


def _save(draft, ledger: dict) -> None:
    draft.extracted_data = dict(draft.extracted_data or {}, **{LEDGER_KEY: ledger})


def _item(ledger: dict, question_id: str) -> dict:
    for item in ledger["items"]:
        if item.get("id") == question_id:
            return item
    raise packages.DeclarationAttachmentNotFoundError("clarification_not_found")


def _validated_text(value: str, name: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
        raise packages.DeclarationAttachmentValidationError([f"{name}_invalid"])
    return value.strip()


def _validated_fields(fields: list[str]) -> list[str]:
    if (not isinstance(fields, list) or not 1 <= len(fields) <= MAX_FIELDS
            or any(not isinstance(field, str) or not field.strip() or len(field) > 120
                   or "\x00" in field for field in fields)):
        raise packages.DeclarationAttachmentValidationError(["clarification_fields_invalid"])
    clean = [field.strip() for field in fields]
    if len(set(clean)) != len(clean):
        raise packages.DeclarationAttachmentValidationError(["clarification_fields_duplicate"])
    return clean


class _BoundedEmlParser(BytesFeedParser):
    """Stop MIME expansion before allocating a node beyond our budget.

    FeedParser's node creation hook/stack are deliberately guarded here (covered
    by real nested-message tests). Post-parse walk limits alone are too late for
    a large untrusted message. compat32 policy and body selection stay unchanged.
    """

    def __init__(self):
        super().__init__()
        self._bounded_part_count = 0

    def _new_message(self):
        self._bounded_part_count += 1
        if (self._bounded_part_count > MAX_MIME_PARTS
                or len(self._msgstack) > MAX_MIME_DEPTH):
            raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"])
        super()._new_message()


def _body_from_eml(raw: bytes) -> str:
    if not raw or len(raw) > MAX_EML_BYTES:
        raise packages.DeclarationAttachmentValidationError(["inbound_raw_eml_size_invalid"])
    line_count = raw.count(b"\n") + raw.count(b"\r") - raw.count(b"\r\n")
    if raw[-1:] not in (b"\r", b"\n"):
        line_count += 1
    if line_count > MAX_EML_PHYSICAL_LINES:
        raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"])
    try:
        parser = _BoundedEmlParser()
        for offset in range(0, len(raw), EML_PARSE_CHUNK_BYTES):
            parser.feed(raw[offset:offset + EML_PARSE_CHUNK_BYTES])
        message = parser.close()
    except RecursionError as exc:
        raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"]) from exc
    plain = html = None
    pending = [(message, 0)]
    count = 0
    while pending:
        part, depth = pending.pop()
        count += 1
        if count > MAX_MIME_PARTS or depth > MAX_MIME_DEPTH:
            raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"])
        if part.is_multipart():
            children = part.get_payload()
            if len(children) + count + len(pending) > MAX_MIME_PARTS:
                raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"])
            pending.extend((child, depth + 1) for child in reversed(children))
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        kind = (part.get_content_type() or "").lower()
        if kind == "text/plain" and plain is None:
            plain = part
        elif kind == "text/html" and html is None:
            html = part
    selected = plain if plain is not None else html
    if selected is None:
        return ""
    # Bound transfer-decoded bytes and charset expansion before HTML conversion.
    payload = selected.get_payload(decode=True) or b""
    if len(payload) > MAX_BODY_BYTES:
        raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"])
    text = _decode_part_payload(selected)
    if len(text.encode("utf-8")) > MAX_BODY_BYTES:
        raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"])
    body = text if plain is not None else _html_to_text(text)
    if len(body.encode("utf-8")) > MAX_BODY_BYTES:
        raise packages.DeclarationAttachmentValidationError(["inbound_body_size_invalid"])
    return body


def _verified_inbound(db, client_id: int, inbound_message_id: int) -> dict:
    if type(inbound_message_id) is not int or inbound_message_id < 1:
        raise packages.DeclarationAttachmentValidationError(["inbound_message_id_invalid"])
    inbound = db.get(InboundMessage, inbound_message_id)
    if inbound is None:
        raise packages.DeclarationAttachmentNotFoundError("inbound_message_not_found")
    if inbound.client_id != client_id:
        raise packages.DeclarationAttachmentAccessError("inbound_message_owner_mismatch")
    if not inbound.raw_storage_path:
        raise packages.DeclarationAttachmentValidationError(["inbound_raw_eml_required"])
    root = get_imap_storage_dir().resolve()
    path = Path(inbound.raw_storage_path)
    if not path.is_absolute() or path.suffix.lower() != ".eml":
        raise packages.DeclarationAttachmentValidationError(["inbound_raw_eml_unsafe"])
    try:
        path.relative_to(root)
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("unsafe_path")
        current = path
        while current != root:
            if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
                raise ValueError("unsafe_path")
            current = current.parent
        with path.open("rb") as stream:
            raw = stream.read(MAX_EML_BYTES + 1)
    except (OSError, ValueError) as exc:
        raise packages.DeclarationAttachmentValidationError(["inbound_raw_eml_unsafe_or_missing"]) from exc
    if not raw or len(raw) > MAX_EML_BYTES:
        raise packages.DeclarationAttachmentValidationError(["inbound_raw_eml_size_invalid"])
    body = _body_from_eml(raw)
    if not body.strip():
        raise packages.DeclarationAttachmentValidationError(["inbound_body_missing"])
    return {"inbound_message_id": inbound.id, "raw_eml_sha256": sha256(raw).hexdigest(),
            "body_sha256": sha256(body.encode("utf-8")).hexdigest(), "body": body}


def read_inbound_body(db, inbound_message_id: int, client_id: int) -> dict:
    """Bounded verified same-client EML body for the read-only source inventory."""
    source = _verified_inbound(db, client_id, inbound_message_id)
    return {"inbound_message_id": source["inbound_message_id"],
            "body_text": source["body"], "raw_sha256": source["raw_eml_sha256"],
            "body_sha256": source["body_sha256"]}


def _answer_source_valid(db, client_id: int, item: dict, draft_id: int | None = None) -> bool:
    from app.domain.preparation import manual_clarifications
    if not manual_clarifications._item_valid(item, client_id, draft_id):
        return False
    answer = item.get("answer")
    if not isinstance(answer, dict):
        return True
    if answer.get("binding") == "manual_operator_attestation":
        return manual_clarifications._answer_valid(item, answer, client_id, draft_id)
    if "source_kind" in answer or "request_id" in answer:
        return False
    if not isinstance(answer.get("text"), str):
        return False
    try:
        source = _verified_inbound(db, client_id, answer.get("inbound_message_id"))
    except (packages.DeclarationAttachmentNotFoundError,
            packages.DeclarationAttachmentAccessError,
            packages.DeclarationAttachmentValidationError):
        return False
    return (source["raw_eml_sha256"] == answer.get("raw_eml_sha256")
            and source["body_sha256"] == answer.get("body_sha256")
            and answer.get("text") in source["body"])


def _review_binding_valid(item: dict, client_id: int | None = None,
                          draft_id: int | None = None) -> bool:
    review = item.get("review")
    answer = item.get("answer")
    if isinstance(answer, dict) and answer.get("binding") == "manual_operator_attestation":
        from app.domain.preparation import manual_clarifications
        return (client_id is not None and manual_clarifications._item_valid(item, client_id, draft_id)
                and manual_clarifications._review_valid(item, answer, review))
    if isinstance(answer, dict) and ("source_kind" in answer or "request_id" in answer):
        return False
    if item.get("source_basis", 1) != 2 or review is None:
        return True
    return (isinstance(review, dict) and isinstance(answer, dict)
            and isinstance(answer.get("text"), str)
            and review.get("source_fingerprint") == item.get("source_fingerprint")
            and review.get("answer_sha256") == sha256(answer["text"].encode("utf-8")).hexdigest()
            and review.get("fields_sha256") == packages._digest(item.get("fields")))


def _public(db, client_id: int, ledger: dict, source_fingerprint: str,
            *, context_source_fingerprint: str | None = None,
            draft_id: int | None = None) -> dict:
    items = []
    for item in ledger["items"]:
        result = deepcopy(item)
        result["source_current"] = _item_source_current(item, source_fingerprint, context_source_fingerprint)
        result["answer_source_valid"] = _answer_source_valid(db, client_id, item, draft_id)
        result["review_binding_valid"] = _review_binding_valid(item, client_id, draft_id)
        result["stale"] = (not result["source_current"] or not result["answer_source_valid"]
                           or not result["review_binding_valid"])
        result["effective_status"] = "stale" if result["stale"] else item.get("status")
        items.append(result)
    return {"revision": ledger["revision"], "source_fingerprint": context_source_fingerprint or source_fingerprint,
            "legacy_source_fingerprint": source_fingerprint,
            "items": items, "sent": False, "applied_to_declaration": False}


def list_clarifications(draft_id: int, actor_user_id: int) -> dict:
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        return _public(db, client_id, _ledger(draft), _source_fingerprint(draft, docs),
                       context_source_fingerprint=_source_context_fingerprint(db, draft, docs, client_id),
                       draft_id=draft.id)


def create_clarification_in_session(db, draft, docs, client_id, actor_user_id, fields, question,
                                    expected_source_fingerprint):
    """Prepare an internal question using the caller's locked/authorized context.

    The existing audit logger commits this session when a new question is added.
    Run every source/registry/CAS check BEFORE this call; do not write or validate
    freshness afterwards. An exact current duplicate returns without write/audit.
    This preserves the public wrapper's existing commit and ledger semantics.
    """
    fields = _validated_fields(fields)
    question = _validated_text(question, "clarification_question", MAX_QUESTION_CHARS)
    fingerprint = _source_fingerprint(draft, docs)
    context_fingerprint = _source_context_fingerprint(db, draft, docs, client_id)
    if expected_source_fingerprint not in {context_fingerprint, fingerprint}:
        raise packages.DeclarationAttachmentConflictError("clarification_source_changed")
    ledger = _ledger(draft)
    for item in ledger["items"]:
        if (item["question"] == question
                and _item_source_current(item, fingerprint, context_fingerprint)):
            if item["fields"] != fields:
                raise packages.DeclarationAttachmentConflictError("clarification_question_fields_changed")
            return _public(db, client_id, ledger, fingerprint,
                           context_source_fingerprint=context_fingerprint, draft_id=draft.id)
    if len(ledger["items"]) >= MAX_QUESTIONS:
        raise packages.DeclarationAttachmentValidationError(["clarification_count_limit"])
    new_item = {"id": str(uuid4()), "fields": fields, "question": question,
                "source_basis": 2, "source_fingerprint": context_fingerprint,
                "status": "question_prepared",
                "created_by": actor_user_id, "created_at": _now(), "answer": None, "review": None}
    updated = {"revision": ledger["revision"] + 1, "items": [*ledger["items"], new_item]}
    _save(draft, updated)
    packages.log_event_system(db, "preparation_clarification_created", client_id=client_id,
        user_id=actor_user_id, meta_dict={"draft_id": draft.id, "question_id": new_item["id"],
        "source_fingerprint": context_fingerprint, "revision": updated["revision"]})
    return _public(db, client_id, updated, fingerprint,
                   context_source_fingerprint=context_fingerprint, draft_id=draft.id)



def create_clarification(draft_id: int, actor_user_id: int, fields: list[str], question: str,
                         expected_source_fingerprint: str) -> dict:
    fields = _validated_fields(fields)
    question = _validated_text(question, "clarification_question", MAX_QUESTION_CHARS)
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        return create_clarification_in_session(db, draft, docs, client_id, actor_user_id,
                                              fields, question, expected_source_fingerprint)


def record_answer(draft_id: int, actor_user_id: int, question_id: str, answer_text: str,
                  inbound_message_id: int, expected_revision: int) -> dict:
    answer_text = _validated_text(answer_text, "clarification_answer", MAX_ANSWER_CHARS)
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        fingerprint = _source_fingerprint(draft, docs)
        context_fingerprint = _source_context_fingerprint(db, draft, docs, client_id)
        ledger = _ledger(draft)
        item = _item(ledger, question_id)
        if (isinstance(item.get("answer"), dict)
                and item["answer"].get("binding") == "manual_operator_attestation"
                or any(isinstance(entry, dict) and isinstance(entry.get("answer"), dict)
                       and entry["answer"].get("binding") == "manual_operator_attestation"
                       for entry in (item.get("answer_history") or []))):
            from app.domain.preparation import manual_clarifications
            if not manual_clarifications._item_valid(item, client_id, draft.id):
                raise packages.DeclarationAttachmentConflictError("clarification_answer_invalid")
        if not _item_source_current(item, fingerprint, context_fingerprint):
            raise packages.DeclarationAttachmentConflictError("clarification_source_changed")
        source = _verified_inbound(db, client_id, inbound_message_id)
        if answer_text not in source["body"]:
            raise packages.DeclarationAttachmentValidationError(["answer_not_in_inbound_body"])
        existing = item.get("answer")
        if (existing and existing.get("inbound_message_id") == inbound_message_id
                and existing.get("text") == answer_text
                and existing.get("raw_eml_sha256") == source["raw_eml_sha256"]
                and existing.get("body_sha256") == source["body_sha256"]):
            return _public(db, client_id, ledger, fingerprint,
                           context_source_fingerprint=context_fingerprint, draft_id=draft.id)
        if ledger["revision"] != expected_revision:
            raise packages.DeclarationAttachmentConflictError("clarification_revision_changed")
        if item["status"] not in {"question_prepared", "answer_rejected"}:
            raise packages.DeclarationAttachmentConflictError("clarification_answer_already_recorded")
        answer = {"text": answer_text, "inbound_message_id": inbound_message_id,
                  "raw_eml_sha256": source["raw_eml_sha256"], "body_sha256": source["body_sha256"],
                  "bound_by": actor_user_id, "bound_at": _now(), "binding": "explicit_staff_selection"}
        history = list(item.get("answer_history") or [])
        if item["status"] == "answer_rejected":
            history.append({"answer": existing, "review": item.get("review")})
        changed = dict(item, answer=answer, answer_history=history, review=None,
                       status="answer_received")
        updated = {"revision": ledger["revision"] + 1,
                   "items": [changed if x["id"] == question_id else x for x in ledger["items"]]}
        _save(draft, updated)
        packages.log_event_system(db, "preparation_clarification_answer_bound", client_id=client_id,
            user_id=actor_user_id, meta_dict={"draft_id": draft.id, "question_id": question_id,
            "inbound_message_id": inbound_message_id, "body_sha256": source["body_sha256"],
            "revision": updated["revision"]})
        return _public(db, client_id, updated, fingerprint,
                       context_source_fingerprint=context_fingerprint, draft_id=draft.id)


def review_answer(draft_id: int, actor_user_id: int, question_id: str,
                  expected_revision: int, accept: bool) -> dict:
    if type(accept) is not bool:
        raise packages.DeclarationAttachmentValidationError(["clarification_review_invalid"])
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        fingerprint = _source_fingerprint(draft, docs)
        context_fingerprint = _source_context_fingerprint(db, draft, docs, client_id)
        ledger = _ledger(draft)
        item = _item(ledger, question_id)
        if not _item_source_current(item, fingerprint, context_fingerprint):
            raise packages.DeclarationAttachmentConflictError("clarification_source_changed")
        if not item.get("answer") or not _answer_source_valid(db, client_id, item, draft.id):
            raise packages.DeclarationAttachmentConflictError("clarification_answer_source_stale")
        review = item.get("review")
        item_fingerprint = item["source_fingerprint"]
        if review and review.get("accepted") is accept and review.get("source_fingerprint") == item_fingerprint:
            return _public(db, client_id, ledger, fingerprint,
                           context_source_fingerprint=context_fingerprint, draft_id=draft.id)
        if ledger["revision"] != expected_revision:
            raise packages.DeclarationAttachmentConflictError("clarification_revision_changed")
        if review:
            raise packages.DeclarationAttachmentConflictError("clarification_already_reviewed")
        review_data = {"accepted": accept, "source_fingerprint": item_fingerprint,
                       "reviewed_by": actor_user_id, "reviewed_at": _now(),
                       "applied_to_declaration": False}
        if item.get("source_basis") == 2:
            review_data["answer_sha256"] = sha256(item["answer"]["text"].encode("utf-8")).hexdigest()
            review_data["fields_sha256"] = packages._digest(item.get("fields"))
            if item["answer"].get("binding") == "manual_operator_attestation":
                review_data["manual_answer_sha256"] = item["answer"]["answer_sha256"]
        changed = dict(item, status="answer_reviewed" if accept else "answer_rejected", review=review_data)
        updated = {"revision": ledger["revision"] + 1,
                   "items": [changed if x["id"] == question_id else x for x in ledger["items"]]}
        _save(draft, updated)
        packages.log_event_system(db, "preparation_clarification_answer_reviewed", client_id=client_id,
            user_id=actor_user_id, meta_dict={"draft_id": draft.id, "question_id": question_id,
            "accepted": accept, "source_fingerprint": item_fingerprint, "revision": updated["revision"]})
        return _public(db, client_id, updated, fingerprint,
                       context_source_fingerprint=context_fingerprint, draft_id=draft.id)
