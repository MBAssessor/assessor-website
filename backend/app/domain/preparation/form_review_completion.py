"""Explicit local form review, never final business approval or submission.

The old dataset and every receipt remain historical. Only this action can
remove its reviewed-form gate; actual errors and unanswered questions cannot
be waived by a reason or a checkbox.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from uuid import UUID

from sqlalchemy import select, text
from app.core.config import settings
from app.models import User, Role
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import clarifications, form_preflight, saved_forms
from app.domain.preparation.contracts import FormReviewCompletionIn
from app.customs.dataset.validator import validate_dataset_v1
from app.services.record_template import can_edit_template_draft

KEY = '_preparation_form_review_completions'
PROOF = 'preparation_form_review_completion_v1'
SCOPE = 'local_saved_form_review_completion'
PROOF_KEYS = {'request_id', 'intent_sha256', 'draft_id', 'source_dataset_id',
              'source_dataset_sha256', 'source_version_no', 'source_context',
              'questions_sha256', 'preflight_fingerprint', 'catalog_sha256',
              'dependencies_sha256', 'context_fingerprint', 'reviewed_by', 'reviewed_at', 'reason'}
RECEIPT_KEYS = PROOF_KEYS | {'scope', 'client_id', 'record_id', 'result_dataset_id',
                             'result_version_no', 'result_dataset_sha256'}


def _valid_receipt(receipt):
    if not isinstance(receipt, dict) or set(receipt) != RECEIPT_KEYS:
        return False
    try:
        if str(UUID(receipt['request_id'])) != receipt['request_id']:
            return False
        FormReviewCompletionIn.model_validate({'request_id': receipt['request_id'],
            'expected_dataset_id': receipt['source_dataset_id'],
            'expected_dataset_sha256': receipt['source_dataset_sha256'],
            'expected_preflight_fingerprint': receipt['preflight_fingerprint'],
            'expected_context_fingerprint': receipt['source_context'],
            'reviewed_snapshot': True, 'reason': receipt['reason']})
    except (ValueError, TypeError, AttributeError):
        return False
    return (receipt['scope'] == SCOPE
            and all(saved_forms._positive_int(receipt[k]) for k in
                    ('draft_id', 'client_id', 'record_id', 'source_dataset_id', 'source_version_no',
                     'result_dataset_id', 'result_version_no', 'reviewed_by'))
            and receipt['result_version_no'] == receipt['source_version_no'] + 1
            and receipt['result_dataset_id'] > receipt['source_dataset_id']
            and all(saved_forms._valid_hash(receipt[k]) for k in
                    ('intent_sha256', 'source_dataset_sha256', 'result_dataset_sha256', 'source_context',
                     'questions_sha256', 'preflight_fingerprint', 'catalog_sha256', 'dependencies_sha256', 'context_fingerprint'))
            and saved_forms._valid_time(receipt['reviewed_at'])
            and receipt['reason'] == receipt['reason'].strip())


def _conflict(code):
    raise packages.DeclarationAttachmentConflictError(code)


def _ledger(draft):
    items = (draft.extracted_data or {}).get(KEY, [])
    if not isinstance(items, list) or len(items) > 100:
        _conflict('form_review_history_invalid')
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {'receipt', 'sha256'}:
            _conflict('form_review_history_invalid')
        receipt = item['receipt']
        if (not _valid_receipt(receipt) or packages._digest(receipt) != item['sha256']
                or receipt.get('scope') != SCOPE or receipt.get('draft_id') != draft.id
                or receipt.get('client_id') != (draft.extracted_data or {}).get('client_id')
                or not isinstance(receipt.get('request_id'), str)
                or receipt['request_id'] in seen):
            _conflict('form_review_history_invalid')
        seen.add(receipt['request_id'])
    return items


def _context(db, draft_id, actor_id, record_id):
    draft, docs, client_id = packages._context(db, draft_id, actor_id)
    # Refresh the actor/role under shared locks before committing a capability.
    actor = db.scalar(select(User).where(User.id == actor_id).with_for_update(read=True).execution_options(populate_existing=True))
    role = db.scalar(select(Role).where(Role.id == actor.role_id).with_for_update(read=True).execution_options(populate_existing=True)) if actor else None
    if not actor or not actor.is_active or actor.client_id != client_id or not role or role.name not in {'admin', 'manager'}:
        raise packages.DeclarationAttachmentAccessError('form_review_access_denied')
    report = form_preflight.inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
    row = db.execute(text('SELECT id,version_no,dataset_json,dataset_sha256,status FROM record_datasets WHERE id=:id AND record_id=:rid'),
                     {'id': report['dataset_id'], 'rid': record_id}).mappings().one()
    data = form_preflight._dataset(row['dataset_json'], row['dataset_sha256'])
    record = db.execute(text('SELECT id,status,mrn,is_archived FROM records WHERE id=:id'), {'id': record_id}).mappings().one()
    context = clarifications._source_context_fingerprint(db, draft, docs, client_id)
    questions = clarifications._public(db, client_id, clarifications._ledger(draft),
        clarifications._source_fingerprint(draft, docs), context_source_fingerprint=context, draft_id=draft.id)
    blockers = []
    if record['is_archived'] or record['mrn'] or record['status'] != 'draft': blockers.append('form_record_closed')
    if not can_edit_template_draft(record, row, data['metadata']['declaration_template'], True): blockers.append('form_not_editable')
    if report['form_inspection']['issue_count']: blockers.append('canonical_form_issues')
    if not report['goods_comparison']['matches']: blockers.append('goods_projection_mismatch')
    if report['projection_state'] != 'current': blockers.append('goods_projection_source_changed')
    candidate = deepcopy(data)
    candidate['metadata']['template_review_required'] = False
    if not validate_dataset_v1(candidate)['ok']: blockers.append('dataset_validation_failed')
    if report['initial_source_freshness']['state'] != 'current': blockers.append('initial_sources_require_review')
    if report['attachment_preflight']['state'] != 'matched': blockers.append('attachment_presence_requires_review')
    if report['mass_source_freshness']['state'] not in {'current', 'not_applicable'}: blockers.append('mass_sources_require_review')
    if any(q['stale'] or q['effective_status'] != 'answer_reviewed' for q in questions['items']): blockers.append('unanswered_or_stale_questions')
    dependencies = packages._digest({'attachments': report['attachment_preflight'],
                                    'tree': data['metadata']['declaration_template'], 'goods': data['goods_items']})
    binding = {'source_context': context, 'questions_sha256': packages._digest(questions),
               'dependencies_sha256': dependencies,
               'preflight': report['fingerprint'], 'catalog': report['catalog_sha256']}
    return draft, client_id, report, row, data, sorted(blockers), binding


def _response(draft, report, data, blockers, binding, *, receipt=None, replayed=False):
    history = _ledger(draft)
    current = next((item['receipt'] for item in reversed(history)
                    if item['receipt']['record_id'] == report['record_id']
                    and item['receipt']['result_dataset_id'] == report['dataset_id']
                    and item['receipt']['result_dataset_sha256'] == report['dataset_sha256']
                    and item['receipt']['source_context'] == binding['source_context']
                    and item['receipt']['questions_sha256'] == binding['questions_sha256']
                    and item['receipt']['dependencies_sha256'] == binding['dependencies_sha256']
                    and data['metadata'].get(PROOF) == {k: item['receipt'][k] for k in PROOF_KEYS}
                    and item['receipt']['catalog_sha256'] == report['catalog_sha256']), None)
    completed = bool(current and data['metadata'].get('template_review_required') is False
                     and not set(blockers) - {'form_not_editable'})
    return {'scope': SCOPE, 'enabled': settings.PREPARATION_FORM_REVIEW_COMPLETION_ENABLED,
            'draft_id': draft.id, 'client_id': (draft.extracted_data or {}).get('client_id'),
            'record_id': report['record_id'], 'dataset_id': report['dataset_id'],
            'dataset_sha256': report['dataset_sha256'], 'preflight_fingerprint': report['fingerprint'],
            'context_fingerprint': packages._digest(binding), 'blockers': blockers,
            'can_complete': bool(settings.PREPARATION_FORM_REVIEW_COMPLETION_ENABLED and not blockers
                                 and data['metadata'].get('template_review_required') is True),
            'form_review_completed': completed, 'receipt': receipt, 'replayed': replayed,
            'history': [dict(item, current=bool(current == item['receipt'] and completed)) for item in history
                        if item['receipt']['record_id'] == report['record_id']],
            'remaining_preparation_blockers': report['blockers'],
            'business_rules_checked': False, 'ready_for_submission': False, 'handoff_available': False}


def inspect_completion(draft_id, actor_id, record_id):
    with packages.SessionLocal() as db:
        draft, _, report, _, data, blockers, binding = _context(db, draft_id, actor_id, record_id)
        return _response(draft, report, data, blockers, binding)


def require_current_completion_in_session(db, actor_id, record_id, dataset_id, data):
    """Keep the new gate current at validate/freeze; no business approval implied."""
    metadata = data.get('metadata', {})
    if not isinstance(metadata, dict) or 'preparation_source_v1' not in metadata:
        return
    source = metadata['preparation_source_v1']
    draft_id = source.get('draft_id') if isinstance(source, dict) else None
    if not saved_forms._positive_int(draft_id):
        _conflict('form_review_context_stale')
    draft, _, report, _, current, blockers, binding = _context(db, draft_id, actor_id, record_id)
    if report['dataset_id'] != dataset_id or not _response(draft, report, current, blockers, binding)['form_review_completed']:
        _conflict('form_review_context_stale')


def complete_form_review(draft_id, actor_id, record_id, **payload):
    request = FormReviewCompletionIn.model_validate(payload)
    if not settings.PREPARATION_FORM_REVIEW_COMPLETION_ENABLED: _conflict('form_review_completion_disabled')
    with packages.SessionLocal() as db:
        draft, client_id, report, row, data, blockers, binding = _context(db, draft_id, actor_id, record_id)
        intent = request.model_dump(mode='json')
        intent_sha = packages._digest({'draft_id': draft_id, 'client_id': client_id,
                                      'actor_id': actor_id, 'record_id': record_id, 'request': intent})
        history = _ledger(draft)
        old = next((i['receipt'] for i in history if i['receipt']['request_id'] == str(request.request_id)), None)
        if old:
            if old['intent_sha256'] != intent_sha: _conflict('form_review_request_reused')
            return _ack(old, True)
        if len(history) >= 100: _conflict('form_review_history_limit')
        if (report['dataset_id'] != request.expected_dataset_id or report['dataset_sha256'] != request.expected_dataset_sha256
                or report['fingerprint'] != request.expected_preflight_fingerprint
                or packages._digest(binding) != request.expected_context_fingerprint): _conflict('form_review_context_stale')
        if blockers: _conflict('form_review_completion_blocked')
        if data['metadata'].get('template_review_required') is not True: _conflict('form_review_already_completed')
        # Re-read source/question context after inspection, under the same locks.
        fresh = _context(db, draft_id, actor_id, record_id)
        if fresh[-2] or fresh[-1] != binding: _conflict('form_review_context_stale')
        proof = {'request_id': str(request.request_id), 'intent_sha256': intent_sha,
                 'draft_id': draft_id, 'source_dataset_id': row['id'], 'source_dataset_sha256': row['dataset_sha256'],
                 'source_version_no': row['version_no'], 'source_context': binding['source_context'],
                 'questions_sha256': binding['questions_sha256'], 'preflight_fingerprint': report['fingerprint'],
                 'dependencies_sha256': binding['dependencies_sha256'],
                 'context_fingerprint': packages._digest(binding),
                 'catalog_sha256': report['catalog_sha256'], 'reviewed_by': actor_id,
                 'reviewed_at': datetime.now(timezone.utc).isoformat(), 'reason': request.reason}
        candidate = deepcopy(data)
        candidate['metadata']['template_review_required'] = False
        candidate['metadata'][PROOF] = proof
        encoded = json.dumps(candidate, sort_keys=True, ensure_ascii=False, allow_nan=False)
        if len(encoded.encode()) > 2_000_000: _conflict('form_review_dataset_too_large')
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        result_id = db.execute(text("INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,status,created_at,created_by_user_id) VALUES(:rid,:version,:data,:sha,'draft',:now,:actor) RETURNING id"),
            {'rid': record_id, 'version': row['version_no']+1, 'data': encoded, 'sha': digest,
             'now': datetime.now(timezone.utc), 'actor': actor_id}).scalar_one()
        receipt = dict(proof, scope=SCOPE, client_id=client_id, record_id=record_id,
                       result_dataset_id=result_id, result_version_no=row['version_no']+1, result_dataset_sha256=digest)
        draft.extracted_data = {**draft.extracted_data, KEY: [*history, {'receipt': receipt, 'sha256': packages._digest(receipt)}]}
        db.execute(text('UPDATE records SET updated_at=:now WHERE id=:rid'),
                   {'now': datetime.now(timezone.utc), 'rid': record_id})
        # One commit: new draft version + receipt + immutable audit, or rollback.
        packages.log_event_system(db, 'preparation_form_review_completed', client_id=client_id, user_id=actor_id,
                                 meta_dict={'draft_id': draft_id, 'record_id': record_id, 'request_id': str(request.request_id),
                                            'source_dataset_id': row['id'], 'result_dataset_id': result_id,
                                            'result_dataset_sha256': digest, 'receipt_sha256': packages._digest(receipt),
                                            'ready_for_submission': False})
        return _ack(receipt, False)


def _ack(receipt, replayed):
    return {'scope': SCOPE, 'receipt': receipt, 'replayed': replayed,
            'business_rules_checked': False, 'ready_for_submission': False, 'handoff_available': False}
