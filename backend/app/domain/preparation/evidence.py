from app.core.client_resource_access import validated_draft_document_job
from app.services.document_pipeline import verified_bytes
"""Local source inventory; no suggestions are applied to declaration/core data.

Accepted clarification answers contribute candidates only for explicit, single-line
labels that the existing email parser understands and that staff asked about.
Unlabelled prose, quoted history, and incomplete values never become candidates.
"""
from hashlib import sha256
from collections import defaultdict

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.source_inventory import build_source_inventory, MAX_CANDIDATES
from app.domain.preparation import clarifications
from app.services.document_pipeline import clean_job_for_path
from sqlalchemy import select
from app.models.inbound_message import InboundMessage


def _selected_complete_lines(body: str, excerpt: str) -> set[int]:
    """Locate one exact excerpt without losing the original line/quote context.

    The ledger stores no offset. Ambiguous duplicates and selections that start
    or stop inside a physical line cannot support a candidate.
    """
    if not excerpt or body.count(excerpt) != 1:
        return set()
    start = body.find(excerpt)
    end = start + len(excerpt)
    offset = 0
    first_line = None
    for line_number, physical_line in enumerate(body.splitlines(keepends=True), 1):
        content_end = offset + len(physical_line.rstrip("\r\n"))
        if start == offset:
            first_line = line_number
        if first_line is not None:
            if end == content_end:
                return set(range(first_line, line_number + 1))
            if end < offset + len(physical_line):
                return set()
        offset += len(physical_line)
    return set()


def list_reply_candidates(draft_id, actor_user_id):
    with packages.SessionLocal() as db:
        _, _, client_id = packages._context(db, draft_id, actor_user_id)
        rows = db.scalars(select(InboundMessage).where(InboundMessage.client_id == client_id)
                          .order_by(InboundMessage.id.desc()).limit(50))
        return [{"id": r.id, "subject": r.subject, "from_email": r.from_email,
                 "received_at": r.received_at.isoformat() if r.received_at else None} for r in rows]


def inspect_reply_body(draft_id, actor_user_id, inbound_message_id):
    with packages.SessionLocal() as db:
        _, _, client_id = packages._context(db, draft_id, actor_user_id)
        return clarifications.read_inbound_body(db, inbound_message_id, client_id)


def inspect_sources(draft_id, actor_user_id):
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        return inspect_sources_in_session(db, draft, docs, client_id)


def inspect_sources_in_session(db, draft, docs, client_id):
    body, inbound_evidence, warnings = None, None, []
    inbound_id, inbound_source = clarifications._inbound_source_context(db, draft, docs, client_id)
    if inbound_id:
        try:
            inbound_evidence = clarifications.read_inbound_body(db, inbound_id, client_id)
            body = inbound_evidence["body_text"]
        except packages.DeclarationAttachmentError:
            warnings.append("inbound_body_unavailable")
    else:
        warnings.append("inbound_message_not_linked")
    documents, states = [], []
    for doc in docs:
        try:
            job = validated_draft_document_job(db, doc, client_id, packages.get_imap_storage_dir() / (doc.storage_key or ""))
            verified_bytes(job)
            if (doc.status in {"pending", "blocked"} or job.client_id != client_id or job.work_status != "COMPLETE"
                    or not (job.draft_document_id == doc.id or (doc.inbound_message_attachment_id
                            and job.inbound_attachment_id == doc.inbound_message_attachment_id))):
                raise ValueError("source_unavailable")
            documents.append({"id": doc.id, "extracted_fields": doc.extracted_fields or {}})
            states.append({"document_id": doc.id, "available": True})
        except (ValueError, OSError):
            states.append({"document_id": doc.id, "available": False})
    inventory = build_source_inventory(body, documents,
        required_fields=["invoice_number", "currency", "total_amount"])
    source_fingerprint = packages._digest(packages._snapshot(draft, docs))
    raw_sha = (inbound_evidence or {}).get("raw_sha256")
    ledger = clarifications._ledger(draft)
    try:
        context_fingerprint = clarifications._source_context_fingerprint(db, draft, docs, client_id)
    except packages.DeclarationAttachmentError:
        context_fingerprint = None
        warnings.append("clarification_source_context_unavailable")
    ledger_view = clarifications._public(db, client_id, ledger,
                                        clarifications._source_fingerprint(draft, docs),
                                        context_source_fingerprint=context_fingerprint,
                                        draft_id=draft.id)
    reply_candidates = []
    for item in ledger_view["items"]:
        if (item.get("effective_status") != "answer_reviewed"
                or not isinstance(item.get("answer"), dict)
                or not isinstance(item.get("review"), dict)
                or item["review"].get("accepted") is not True
                or item["review"].get("source_fingerprint") != item.get("source_fingerprint")):
            continue
        answer = item["answer"]
        if not isinstance(answer.get("text"), str) or not isinstance(item.get("fields"), list):
            continue
        if answer.get("binding") == "manual_operator_attestation":
            # These values were typed and attested by staff, not parsed from a
            # message. The independent accepted review is still mandatory.
            from app.domain.preparation import manual_clarifications
            if not manual_clarifications._answer_valid(item, answer, client_id, draft.id):
                continue
            for selected in answer["values"]:
                reply_candidates.append({"field": selected["field"], "value": selected["value"],
                    "source": {"kind": "manual_clarification_answer", "question_id": item["id"],
                        "request_id": answer["request_id"], "answer_sha256": answer["answer_sha256"],
                        "draft_id": answer["draft_id"], "client_id": answer["client_id"],
                        "source_fingerprint": item["source_fingerprint"],
                        "ledger_revision": ledger["revision"], "bound_by": answer["bound_by"],
                        "bound_at": answer["bound_at"],
                        "reviewed_by": item["review"]["reviewed_by"],
                        "reviewed_at": item["review"]["reviewed_at"],
                        "knowledge_basis": answer["request"]["knowledge_basis"],
                        "reason": answer["request"]["reason"], "incomplete": False}})
            continue
        allowed_fields = {field for field in item["fields"] if isinstance(field, str)}
        try:
            reply = clarifications.read_inbound_body(db, answer["inbound_message_id"], client_id)
        except packages.DeclarationAttachmentError:
            continue
        if (reply["raw_sha256"] != answer.get("raw_eml_sha256")
                or reply["body_sha256"] != answer.get("body_sha256")):
            continue
        complete_lines = _selected_complete_lines(reply["body_text"], answer["text"])
        if not complete_lines:
            continue
        parsed = build_source_inventory(reply["body_text"], [], required_fields=[])
        # Parsing the full verified body preserves quoted-thread boundaries.
        # Truncation makes both the excerpt location and history uncertain.
        if any(parsed["limits"].values()):
            continue
        for candidate in parsed["candidates"]:
            source = candidate["source"]
            if (candidate["field"] not in allowed_fields
                    or source["line"] not in complete_lines
                    or source.get("quoted") or source.get("incomplete")):
                continue
            bound_source = {
                "kind": "clarification_answer", "question_id": item["id"],
                "inbound_message_id": answer["inbound_message_id"],
                "raw_eml_sha256": answer["raw_eml_sha256"],
                "body_sha256": answer["body_sha256"],
                "answer_sha256": sha256(answer["text"].encode("utf-8")).hexdigest(),
                "source_fingerprint": item["source_fingerprint"],
                "ledger_revision": ledger["revision"],
                "reviewed_by": item["review"].get("reviewed_by"),
                "reviewed_at": item["review"].get("reviewed_at"),
                "line": source["line"], "quoted": False,
            }
            reply_candidates.append({"field": candidate["field"], "value": candidate["value"],
                                     "source": bound_source})
    slots = max(0, MAX_CANDIDATES - len(inventory["candidates"]))
    inventory["candidates"].extend(reply_candidates[:slots])
    inventory["limits"]["candidates_truncated"] |= len(reply_candidates) > slots
    if reply_candidates:
        grouped = defaultdict(list)
        for candidate in inventory["candidates"]:
            grouped[candidate["field"]].append(candidate)
        inventory["conflicts"] = [
            {"field": field, "candidates": grouped[field]}
            for field in sorted(grouped)
            if len({str(candidate["value"]).casefold() for candidate in grouped[field]}) > 1
        ]
        conflicts = {entry["field"] for entry in inventory["conflicts"]}
        unresolved = []
        for field in ("invoice_number", "currency", "total_amount"):
            items = grouped.get(field, [])
            if not items:
                reason = "missing"
            elif field in conflicts:
                reason = "conflict"
            elif not any(not item["source"].get("incomplete") and
                         (item["source"]["kind"] == "document" or not item["source"].get("quoted"))
                         for item in items):
                reason = "incomplete" if any(item["source"].get("incomplete") for item in items) else "quoted_only"
            else:
                continue
            unresolved.append({"field": field, "reason": reason})
        inventory["unresolved_requirements"] = sorted(unresolved, key=lambda item: item["field"])
    for candidate in inventory["candidates"]:
        candidate["candidate_id"] = packages._digest({"candidate": candidate, "raw_email_sha256": raw_sha,
                                                     "ledger_revision": ledger["revision"]})
    input_context_fingerprint = packages._digest({"context": context_fingerprint, "inventory": inventory,
        "documents": states, "ledger_revision": ledger["revision"]}) if context_fingerprint is not None else None
    return {"source_fingerprint": source_fingerprint,
            "evidence_fingerprint": packages._digest({"source": source_fingerprint, "raw_email_sha256": raw_sha,
                                                      "inventory": inventory, "documents": states,
                                                      "ledger_revision": ledger["revision"],
                                                      "clarification_source": context_fingerprint}),
            "clarification_source_fingerprint": context_fingerprint,
            "input_context_fingerprint": input_context_fingerprint,
            "inbound_message_id": inbound_id, "inbound_source": inbound_source, "raw_email_sha256": raw_sha,
            "inventory": inventory, "documents": states, "warnings": warnings,
            "core_fields_changed": False, "requires_review": True,
            "notice": "Kandidatai peržiūrai. Dokumentų vietos gali žymėti visą nuskaitymo sritį, ne tikslų lauką."}
