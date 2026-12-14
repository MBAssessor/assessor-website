"""Version 3 saved-item preview with observed ingest and document context.

Both receipts remain untrusted observations. This internal adapter does not
approve source roles, semantic correspondence, mapping, or customs handoff.
"""
from copy import deepcopy
import re
from typing import Literal

from pydantic import Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_links as legacy
from . import description_revision_links as revision_links
from . import description_sources as sources
from .description_context_binding import bind_description_context_in_session


class ContextDescriptionLinkIn(legacy.DescriptionLinkIn):
    contract_version: Literal[3]
    expected_revision_receipt_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_context_receipt_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')

    @field_validator('contract_version', mode='before')
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int or value != 3:
            raise ValueError('description_context_link_version_invalid')
        return value


def _build_context_link_preview(*, preview, context):
    """Reconstruct v3 from separately checked plain v2 and context receipts."""
    result = {key: deepcopy(value) for key, value in preview.items() if key != 'fingerprint'}
    result.update(contract_version=3,
        scope='saved_item_ingest_context_description_link_preview',
        content_context=deepcopy(context['receipt']),
        content_context_sha256=context['receipt_sha256'],
        state='awaiting_review_with_observed_ingest_and_context',
        requires_reverification=True, protection_verified=False,
        source_change_history_verified=False,
        context_change_history_verified=False,
        changed=False, same_item_verified=False, source_role_verified=False,
        semantic_fact_verified=False, source_evidence_verified=False,
        approved=False, eligible_for_mapping=False,
        business_rules_checked=False, ready_for_submission=False,
        handoff_available=False)
    result['fingerprint'] = sources.artifact_digest(result)
    return result


def preview_context_description_link_in_session(db, *, schema, draft_id, actor_id, record_id, payload):
    if (type(schema) is not str or not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', schema)
            or any(type(value) is not int or not 1 <= value <= 2**63 - 1
                   for value in (draft_id, actor_id, record_id))
            or db.new or db.dirty or db.deleted
            or db.get_bind().dialect.name != 'postgresql'):
        raise packages.DeclarationAttachmentConflictError('description_context_link_unavailable')
    try:
        with db.begin_nested():
            if db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one() != 'read committed':
                raise packages.DeclarationAttachmentConflictError('description_context_link_isolation_unavailable')
            # Authorize saved record/draft and lock the current dataset before
            # parsing the DTO or reading originals.
            legacy._context(db, draft_id, actor_id, record_id)
            request = ContextDescriptionLinkIn.model_validate(payload)
            v2_payload = request.model_dump(mode='json', exclude={
                'contract_version', 'expected_context_receipt_sha256'})
            v2_payload['contract_version'] = 2
            first = revision_links.preview_revision_description_link_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=v2_payload)
            context = bind_description_context_in_session(
                db, schema=schema, draft_id=draft_id, actor_user_id=actor_id,
                payload=request.evidence.request, kind=request.evidence.kind)
            if (context['state'] != 'context_bound_untrusted' or context['receipt'] is None
                    or context['receipt_sha256'] != request.expected_context_receipt_sha256
                    or context['receipt']['content'] != first['content']):
                raise packages.DeclarationAttachmentConflictError('description_context_link_source_stale')
            second = revision_links.preview_revision_description_link_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=v2_payload)
            if second != first:
                raise packages.DeclarationAttachmentConflictError('description_context_link_ingest_stale')
            final_context = bind_description_context_in_session(
                db, schema=schema, draft_id=draft_id, actor_user_id=actor_id,
                payload=request.evidence.request, kind=request.evidence.kind)
            if final_context != context:
                raise packages.DeclarationAttachmentConflictError('description_context_link_context_stale')
            report, targets = legacy._context(db, draft_id, actor_id, record_id)
            target = next((item for item in targets
                           if item['goods_item_number'] == request.target_goods_item_number), None)
            if (target != second['target'] or report['dataset_id'] != second['dataset_id']
                    or report['dataset_sha256'] != second['dataset_sha256']
                    or report['fingerprint'] != second['preflight_fingerprint']):
                raise packages.DeclarationAttachmentConflictError('description_context_link_dataset_stale')
            return _build_context_link_preview(preview=second, context=context)
    except SQLAlchemyError as exc:
        raise packages.DeclarationAttachmentConflictError('description_context_link_unavailable') from exc
