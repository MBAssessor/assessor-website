"""Read-only preparation coordinator over existing document components.

This facade must not import transports, signing, submission jobs, or BAP.
An approved attachment archive is not a validated customs declaration.
"""
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import clarifications
from app.domain.preparation.evidence import inspect_sources_in_session
from app.domain.preparation.source_choices import source_choice_state

HANDOFF_CONTRACT_VERSION = "1"
HANDOFF_REQUIRED_ARTIFACTS = (
    "case_id", "client_id", "declaration_version", "source_fingerprint",
    "dataset_snapshot", "xml_artifact_sha256", "attachment_manifest_sha256",
    "file_sha256_list", "validation_profile_and_result", "approval_actor_and_time",
)


def inspect_preparation(draft_id: int, actor_user_id: int) -> dict:
    """Report actual readiness without mutating Order, draft, or submission state."""
    from app.domain.document_register.preview import readonly_session
    with readonly_session(draft_id, actor_user_id) as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id, lock=False)
        controls = ('_preparation_clarifications', '_preparation_review_artifact')
        before = packages._digest({key: (draft.extracted_data or {}).get(key) for key in controls})
        attachments = packages._state(db, draft, docs, client_id)
        blockers = []
        if not docs:
            blockers.append("source_documents_missing")
        if attachments["state"] != "approved":
            blockers.append("attachment_package_approval_required")
        if attachments["state"] in {"blocked", "stale"}:
            blockers.extend(attachments.get("issues", []))
        evidence = inspect_sources_in_session(db, draft, docs, client_id)
        choices = source_choice_state(draft, evidence)
        if choices["requires_review"]:
            blockers.append("source_choices_require_review")
        if evidence["clarification_source_fingerprint"] is None:
            blockers.append("preparation_source_context_unavailable")
        ledger = clarifications._public(db, client_id, clarifications._ledger(draft),
                                        clarifications._source_fingerprint(draft, docs),
                                        context_source_fingerprint=evidence["clarification_source_fingerprint"], draft_id=draft.id)
        open_questions = [item for item in ledger["items"] if item["effective_status"] != "answer_reviewed"]
        if open_questions:
            blockers.append("clarifications_require_review")
        review = None
        if (draft.extracted_data or {}).get("_preparation_review_artifact"):
            from app.domain.preparation.review_artifact import _read
            try:
                artifact = _read(db, draft_id, actor_user_id, lock_context=False)
                review = {key: artifact[key] for key in ("state", "binding_fingerprint", "xml_sha256", "blockers")}
                blockers.extend(artifact["blockers"])
            except packages.DeclarationAttachmentConflictError as exc:
                blockers.append(str(exc))
            except packages.DeclarationAttachmentValidationError as exc:
                blockers.extend(exc.errors)
        else:
            blockers.append("declaration_review_artifact_required")
        result = {
            "module": "document_declaration_preparation",
            "draft_id": draft.id,
            "client_id": client_id,
            "state": ("review_required" if attachments["state"] != "approved" else
                      "business_review_required" if review else "declaration_review_required"),
            "ready_for_submission": False,
            "source_fingerprint": packages._digest(packages._snapshot(draft, docs)),
            "attachments": attachments,
            "declaration_review": review,
            "clarifications": {"revision": ledger["revision"], "open_count": len(open_questions)},
            "source_choices": choices,
            "blockers": sorted(set(blockers)),
            "handoff": {"contract_version": HANDOFF_CONTRACT_VERSION, "available": False,
                        "required_artifacts": list(HANDOFF_REQUIRED_ARTIFACTS)},
            "permissions": {"prepare": True, "submit": False, "sign": False,
                            "retry_delivery": False, "process_customs_responses": False},
        }
        db.expire_all()
        fresh, _, _ = packages._context(db, draft_id, actor_user_id, lock=False)
        if packages._digest({key: (fresh.extracted_data or {}).get(key) for key in controls}) != before:
            raise packages.DeclarationAttachmentConflictError('preparation_read_context_changed')
        return result
