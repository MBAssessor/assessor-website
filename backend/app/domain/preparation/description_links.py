"""Read-only source/property/actual saved item association, pending human review.

Hashes bind an observation; no source role or semantic correspondence is inferred.
"""
from copy import deepcopy
from typing import Annotated, Literal
from pydantic import Field, field_validator, model_validator
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_sources as sources, form_preflight
from app.domain.preparation.description_facts import _Strict, _safe, Property
from app.domain.preparation.reference_proposal import _locked_dataset
from app.domain.preparation.mass_proposal import _targets


class TextSelection(_Strict):
    kind: Literal['text']
    request: sources.TextEvidenceIn


class CellSelection(_Strict):
    kind: Literal['cell']
    request: sources.CellEvidenceIn


class DescriptionLinkIn(_Strict):
    expected_dataset_id: int = Field(strict=True, ge=1)
    expected_dataset_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_preflight_fingerprint: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    target_goods_item_number: int = Field(strict=True, ge=1, le=99999)
    expected_target_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_content_receipt_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    property: Property
    attribute: str | None = Field(default=None, strict=True, min_length=1, max_length=128)
    claimed_source_kind: Literal['invoice', 'manufacturer_spec', 'packing']
    evidence: Annotated[TextSelection | CellSelection, Field(discriminator='kind')]
    _text = field_validator('attribute')(_safe)

    @model_validator(mode='after')
    def specification_scope(self):
        if (self.property == 'specification') != (self.attribute is not None):
            raise ValueError('description_specification_attribute_required')
        return self


def _context(db, draft_id, actor_id, record_id):
    if db.new or db.dirty or db.deleted:
        raise packages.DeclarationAttachmentConflictError('description_requires_clean_session')
    db.expire_all()
    draft, _, client_id = packages._context(db, draft_id, actor_id)
    report = form_preflight.inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
    _, _, _, tree = _locked_dataset(db, record_id, report)
    nodes, options = _targets(tree)
    targets = [{**item, 'target_sha256': sources.artifact_digest(nodes[item['goods_item_number']])}
               for item in options]
    return report, targets


def inspect_description_targets(draft_id, actor_id, record_id):
    with packages.SessionLocal() as db:
        report, targets = _context(db, draft_id, actor_id, record_id)
        return {'record_id': record_id, 'dataset_id': report['dataset_id'],
                'dataset_sha256': report['dataset_sha256'], 'preflight_fingerprint': report['fingerprint'],
                'targets': targets, 'changed': False, 'approved': False, 'ready_for_submission': False}


def preview_description_link(draft_id, actor_id, record_id, payload):
    with packages.SessionLocal() as db:
        return preview_description_link_in_session(db, draft_id, actor_id, record_id, payload)


def _build_description_link_preview(*, draft_id, record_id, report, target,
                                    property, attribute, claimed_source_kind, content):
    """Reconstruct an untrusted v1 proposal from checked plain observations."""
    result = {'contract_version': 1, 'scope': 'saved_item_description_link_preview',
        'draft_id': draft_id, 'record_id': record_id, 'dataset_id': report['dataset_id'],
        'dataset_sha256': report['dataset_sha256'], 'preflight_fingerprint': report['fingerprint'],
        'target': deepcopy(target), 'property': property, 'attribute': attribute,
        'claimed_source_kind': claimed_source_kind, 'content': deepcopy(content),
        'state': 'awaiting_correspondence_and_source_role_review', 'changed': False,
        'same_item_verified': False, 'source_role_verified': False, 'semantic_fact_verified': False,
        'source_evidence_verified': False, 'approved': False, 'eligible_for_mapping': False,
        'business_rules_checked': False, 'ready_for_submission': False, 'handoff_available': False}
    result['fingerprint'] = sources.artifact_digest(result)
    return result


def preview_description_link_in_session(db, draft_id, actor_id, record_id, payload):
    # Authorization and current linked saved form precede DTO/source reads.
    report, targets = _context(db, draft_id, actor_id, record_id)
    request = DescriptionLinkIn.model_validate(payload)
    if (report['dataset_id'] != request.expected_dataset_id
            or report['dataset_sha256'] != request.expected_dataset_sha256
            or report['fingerprint'] != request.expected_preflight_fingerprint):
        raise packages.DeclarationAttachmentConflictError('description_link_dataset_stale')
    target = next((t for t in targets if t['goods_item_number'] == request.target_goods_item_number), None)
    if target is None or target['target_sha256'] != request.expected_target_sha256:
        raise packages.DeclarationAttachmentConflictError('description_link_target_stale')
    verify = (sources.verify_text_evidence_in_session if request.evidence.kind == 'text'
              else sources.verify_cell_evidence_in_session)
    content = verify(db, draft_id=draft_id, actor_user_id=actor_id, payload=request.evidence.request)
    if content['receipt_sha256'] != request.expected_content_receipt_sha256:
        raise packages.DeclarationAttachmentConflictError('description_link_content_stale')
    # Re-read both boundaries after calculation. No receipt is an evergreen
    # authorization, and client-supplied source roles remain claims.
    fresh_content = verify(db, draft_id=draft_id, actor_user_id=actor_id, payload=request.evidence.request)
    fresh_report, fresh_targets = _context(db, draft_id, actor_id, record_id)
    if (fresh_targets != targets or fresh_content != content
            or any(fresh_report[k] != report[k] for k in ('dataset_id', 'dataset_sha256', 'fingerprint'))):
        raise packages.DeclarationAttachmentConflictError('description_link_changed_during_preview')
    return _build_description_link_preview(
        draft_id=draft_id, record_id=record_id, report=report, target=target,
        property=request.property, attribute=request.attribute,
        claimed_source_kind=request.claimed_source_kind, content=content)
