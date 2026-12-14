"""Read-only, in-session batch observation of selected v3 review receipts.

Receipts and current database observations remain untrusted. This module does
not convert them to facts, compose wording, or approve a declaration.
"""

from copy import deepcopy
from dataclasses import dataclass
import re

from pydantic import Field, ValidationError, field_validator
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_document_batch as document_batch
from . import description_context_reviews as reviews
from . import description_history as history_module
from . import description_links as links
from . import description_sources as sources
from .description_facts import _Strict
from .description_history import _load_retained_history_in_session


CONTRACT_VERSION = 1
SCOPE = 'selected_v3_description_review_current_observations_only'


class DescriptionReviewBundleIn(_Strict):
    expected_ledger_revision: int = Field(strict=True, ge=0, le=100)
    expected_dataset_id: int = Field(strict=True, ge=1, le=2**63 - 1)
    expected_dataset_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_preflight_fingerprint: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    target_goods_item_number: int = Field(strict=True, ge=1, le=99999)
    expected_target_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    receipt_sha256s: list[str] = Field(min_length=1, max_length=20)

    @field_validator('receipt_sha256s', mode='before')
    @classmethod
    def actual_list(cls, value):
        if type(value) is not list:
            raise ValueError('receipt_sha256s_list_required')
        if any(type(item) is not str or re.fullmatch(r'[0-9a-f]{64}', item) is None
               for item in value):
            raise ValueError('review_receipt_invalid')
        if len(value) != len(set(value)):
            raise ValueError('duplicate_review_receipt')
        return value


def _fail(reason='description_review_bundle_unavailable'):
    raise packages.DeclarationAttachmentConflictError(reason)


def _current_binding(report, targets, request):
    target = next((item for item in targets
                   if item['goods_item_number'] == request.target_goods_item_number), None)
    if (report['dataset_id'] != request.expected_dataset_id
            or report['dataset_sha256'] != request.expected_dataset_sha256
            or report['fingerprint'] != request.expected_preflight_fingerprint
            or target is None or target['target_sha256'] != request.expected_target_sha256):
        _fail('description_review_bundle_target_changed')
    return target


def _history_entry(entry):
    historical = deepcopy(entry)
    historical['request']['link'] = {
        key: value for key, value in entry['request']['link'].items()
        if key not in {'contract_version', 'expected_revision_receipt_sha256',
                       'expected_context_receipt_sha256'}}
    return historical


def _observe(db, *, schema, draft_id, actor_id, record_id, entry, history, preview):
    if packages._digest(preview) != packages._digest(entry['link_receipt']):
        _fail('description_review_bundle_source_changed')
    history_result = history_module._evaluate_loaded_history(_history_entry(entry), history)
    if history_result['state'] != 'unchanged_in_retained_versions':
        _fail('description_review_bundle_history_changed')
    return {'receipt_sha256': entry['receipt_sha256'], 'current_preview': preview,
            'dataset_history': history_result}


@dataclass(frozen=True)
class _SweepWitness:
    """Private, independently observed state; never accepted from a caller."""

    public_bundle: dict
    initial_context: dict
    report: dict
    targets: list
    client_id: int
    ledger: dict
    retained_history_digest: str
    document_batch_digest: str
    equality_digest: str


def _observe_description_review_sweep_in_session(db, *, schema, draft_id, actor_id,
                                                 record_id, payload):
    """One complete authorized sweep; every selected receipt is checked once."""
    reviews.legacy_reviews._ids(draft_id, actor_id, record_id)
    reviews._schema(schema)
    if db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql':
        _fail()
    reviews._read_committed(db)
    # Authorization and current saved form binding precede receipt lookup,
    # source access, and request parsing on every independent sweep.
    report, targets = links._context(db, draft_id, actor_id, record_id)
    report, targets = deepcopy(report), deepcopy(targets)
    report_digest = packages._digest(report)
    targets_digest = packages._digest(targets)
    request = DescriptionReviewBundleIn.model_validate(payload)
    target = _current_binding(report, targets, request)
    draft, docs, client_id = packages._context(db, draft_id, actor_id)
    initial_context = deepcopy(packages._snapshot(draft, docs))
    initial_context_digest = packages._digest(initial_context)
    ledger = deepcopy(reviews._ledger(draft, client_id, schema))
    initial_ledger_digest = packages._digest(ledger)
    if ledger['revision'] != request.expected_ledger_revision:
        _fail('description_review_bundle_ledger_changed')
    ledger_sha256 = sources.artifact_digest(ledger)
    requested = set(request.receipt_sha256s)
    matching = [entry for entry in ledger['entries']
                if entry['record_id'] == record_id and
                entry['request']['link']['target_goods_item_number'] == request.target_goods_item_number]
    selected = [entry for entry in matching if entry['receipt_sha256'] in requested]
    if len(selected) != len(requested):
        _fail('description_review_bundle_receipt_unavailable')
    unselected = [entry['receipt_sha256'] for entry in matching
                  if entry['receipt_sha256'] not in requested]

    history, initial_history_digest = _load_retained_history_in_session(
        db, draft_id, actor_id, record_id, report)

    previews, batch_witness = document_batch._observe_document_batch_in_session(
        db, schema=schema, draft_id=draft_id, actor_id=actor_id,
        record_id=record_id, entries=selected)
    observations = [
        _observe(db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                 record_id=record_id, entry=entry, history=history, preview=preview)
        for entry, preview in zip(selected, previews)]

    final_report, final_targets = links._context(db, draft_id, actor_id, record_id)
    final_report, final_targets = deepcopy(final_report), deepcopy(final_targets)
    if (packages._digest(final_report) != report_digest
            or packages._digest(final_targets) != targets_digest):
        _fail('description_review_bundle_target_changed')
    _current_binding(final_report, final_targets, request)
    draft, docs, final_client_id = packages._context(db, draft_id, actor_id)
    if (final_client_id != client_id or
            packages._digest(packages._snapshot(draft, docs)) != initial_context_digest):
        _fail('description_review_bundle_context_changed')
    if packages._digest(reviews._ledger(draft, client_id, schema)) != initial_ledger_digest:
        _fail('description_review_bundle_ledger_changed')

    _, final_history_digest = _load_retained_history_in_session(
        db, draft_id, actor_id, record_id, report)
    if final_history_digest != initial_history_digest:
        _fail('description_review_bundle_history_changed')
    document_batch_digest = document_batch._recheck_document_batch_in_session(db, batch_witness)
    # The second full-chain load itself can coincide with a source/context
    # change; retain an independent final binding gate after it.
    post_report, post_targets = links._context(db, draft_id, actor_id, record_id)
    if (packages._digest(post_report) != report_digest
            or packages._digest(post_targets) != targets_digest):
        _fail('description_review_bundle_target_changed')
    _current_binding(post_report, post_targets, request)
    draft, docs, post_client_id = packages._context(db, draft_id, actor_id)
    if (post_client_id != client_id or
            packages._digest(packages._snapshot(draft, docs)) != initial_context_digest):
        _fail('description_review_bundle_context_changed')
    if packages._digest(reviews._ledger(draft, client_id, schema)) != initial_ledger_digest:
        _fail('description_review_bundle_ledger_changed')

    result = {
        'contract_version': CONTRACT_VERSION, 'scope': SCOPE,
        'schema': schema, 'draft_id': draft_id, 'client_id': client_id,
        'record_id': record_id, 'dataset_id': report['dataset_id'],
        'dataset_sha256': report['dataset_sha256'],
        'preflight_fingerprint': report['fingerprint'], 'target': target,
        'ledger_revision': ledger['revision'], 'ledger_sha256': ledger_sha256,
        'selected_entries': selected, 'observations': observations,
        'unselected_matching_receipt_sha256s': unselected,
        'selection_exhaustive': False,
        'requires_reverification': True,
        'source_change_history_verified': False,
        'context_change_history_verified': False,
        'protection_verified': False, 'same_item_verified': False,
        'source_role_verified': False, 'semantic_fact_verified': False,
        'source_evidence_verified': False,
        'approved': False, 'changed': False, 'eligible_for_mapping': False,
        'business_rules_checked': False, 'ready_for_submission': False,
        'handoff_available': False,
    }
    result['result_sha256'] = sources.artifact_digest(result)
    witness_values = {'public_bundle': deepcopy(result),
                      'initial_context': deepcopy(initial_context),
                      'report': deepcopy(report), 'targets': deepcopy(targets),
                      'client_id': client_id, 'ledger': deepcopy(ledger),
                      'retained_history_digest': initial_history_digest,
                      'document_batch_digest': document_batch_digest}
    return _SweepWitness(**witness_values,
                         equality_digest=packages._digest(witness_values))


def observe_description_review_bundle_in_session(db, *, schema, draft_id, actor_id,
                                                 record_id, payload):
    """Observe 1..20 explicitly selected receipts, leaving row locks to caller.

    Two complete independent sweeps re-read each actual v3 source receipt and
    retained dataset history. No review is selected implicitly.
    """
    reviews.legacy_reviews._ids(draft_id, actor_id, record_id)
    reviews._schema(schema)
    if db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql':
        _fail()
    try:
        with db.begin_nested():
            first = _observe_description_review_sweep_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=payload)
            final = _observe_description_review_sweep_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=payload)
            if final != first:
                _fail('description_review_bundle_changed_between_sweeps')
            return deepcopy(first.public_bundle)
    except (packages.DeclarationAttachmentAccessError,
            packages.DeclarationAttachmentNotFoundError, ValidationError):
        raise
    except (packages.DeclarationAttachmentError, SQLAlchemyError, OSError,
            ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError(
            'description_review_bundle_unavailable') from exc
