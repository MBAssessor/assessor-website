"""Version 2 saved-item links; revision observations do not approve semantics."""
from copy import deepcopy
import re
from typing import Literal
from pydantic import Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.domain.declarations import attachment_packager as packages
from . import description_links as legacy, description_sources as sources
from .description_revision_binding import bind_description_revision_in_session


class RevisionDescriptionLinkIn(legacy.DescriptionLinkIn):
    contract_version: Literal[2]
    expected_revision_receipt_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')

    @field_validator('contract_version', mode='before')
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int or value != 2:
            raise ValueError('description_revision_link_version_invalid')
        return value


def _build_revision_link_preview(*, preview, bound):
    """Reconstruct v2 from separately checked plain v1 and revision receipts."""
    result = {key: deepcopy(value) for key, value in preview.items() if key != 'fingerprint'}
    result.update(contract_version=2, scope='saved_item_revision_description_link_preview',
        content_revision=deepcopy(bound['receipt']), content_revision_sha256=bound['receipt_sha256'],
        state='awaiting_review_with_observed_revision', requires_reverification=True,
        protection_verified=False, source_change_history_verified=False)
    result['fingerprint'] = sources.artifact_digest(result)
    return result


def preview_revision_description_link_in_session(db, *, schema, draft_id, actor_id, record_id, payload):
    if (type(schema) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', schema)
            or any(type(value) is not int or not 1 <= value <= 2**63-1 for value in (draft_id, actor_id, record_id))
            or db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql'):
        raise packages.DeclarationAttachmentConflictError('description_revision_link_unavailable')
    try:
        with db.begin_nested():
            if db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one() != 'read committed':
                raise packages.DeclarationAttachmentConflictError('description_revision_link_isolation_unavailable')
            # Authorize saved record and lock draft/record/dataset before DTO or originals.
            legacy._context(db, draft_id, actor_id, record_id)
            request = RevisionDescriptionLinkIn.model_validate(payload)
            v1_request = request.model_dump(mode='json', exclude={'contract_version', 'expected_revision_receipt_sha256'})
            preview = legacy.preview_description_link_in_session(db, draft_id, actor_id, record_id, v1_request)
            bound = bind_description_revision_in_session(db, schema=schema, draft_id=draft_id,
                actor_user_id=actor_id, payload=request.evidence.request, kind=request.evidence.kind)
            if (bound['state'] != 'revision_bound_untrusted' or bound['receipt'] is None
                    or bound['receipt_sha256'] != request.expected_revision_receipt_sha256
                    or bound['receipt']['content'] != preview['content']):
                raise packages.DeclarationAttachmentConflictError('description_revision_link_source_stale')
            report, targets = legacy._context(db, draft_id, actor_id, record_id)
            target = next((t for t in targets if t['goods_item_number'] == request.target_goods_item_number), None)
            if (target != preview['target'] or report['dataset_id'] != preview['dataset_id']
                    or report['dataset_sha256'] != preview['dataset_sha256']
                    or report['fingerprint'] != preview['preflight_fingerprint']):
                raise packages.DeclarationAttachmentConflictError('description_revision_link_dataset_stale')
            return _build_revision_link_preview(preview=preview, bound=bound)
    except SQLAlchemyError as exc:
        raise packages.DeclarationAttachmentConflictError('description_revision_link_unavailable') from exc
