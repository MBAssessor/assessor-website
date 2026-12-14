"""A review snapshot, never a persisted frozen bundle or delivery approval."""
from copy import deepcopy
import json
import re

from sqlalchemy import inspect as db_inspect, text
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import attachment_jobs as jobs, attachment_selection as selection
from app.domain.document_register import preview, reviews, shipment_context
from app.domain.preparation import saved_forms

_SHA = re.compile(r'[0-9a-f]{64}\Z')


def _fail():
    raise packages.DeclarationAttachmentConflictError('attachment_binding_context_changed')


def _copy_summary(candidates, outputs):
    def key(row):
        return (row['document_id'], row['candidate_id'], row['source_sha256'], tuple(row['pages']))
    required = {key(row) for row in candidates}
    completed = {key(row) for row in outputs if row['source_current'] is True and row['state'] == 'needs_review'
                 and isinstance(row['output_sha256'], str) and _SHA.fullmatch(row['output_sha256'])
                 and type(row['output_size']) is int and row['output_size'] > 0}
    return {'copy_candidate_count': len(required), 'current_copy_receipt_count': len(required & completed),
            'historical_job_count': sum(row['source_current'] is False for row in outputs)}


def _xml(db, record):
    result = {'artifact_id': None, 'status': 'unavailable', 'xml_sha256': None,
              'metadata_current': False, 'bytes_verified': False, 'xsd_valid': False,
              'xsd_issue_count': None, 'validation_sha256': None}
    if not db_inspect(db.connection()).has_table('record_dataset_xml_artifacts'):
        return result
    row = db.execute(text('SELECT dataset_id,record_id,dataset_version,dataset_sha256,xml_sha256,status,xsd_json '
                          'FROM record_dataset_xml_artifacts WHERE dataset_id=:id'),
                     {'id': record['latest_dataset_id']}).mappings().first()
    if row is None:
        return result
    valid_sha = isinstance(row['xml_sha256'], str) and _SHA.fullmatch(row['xml_sha256']) is not None
    current = (row['record_id'] == record['record_id'] and row['dataset_version'] == record['latest_version_no']
               and row['dataset_sha256'] == record['dataset_sha256'] and valid_sha)
    xsd = row['xsd_json']
    if isinstance(xsd, str):
        if len(xsd.encode('utf-8')) > 100_000:
            _fail()
        try:
            xsd = json.loads(xsd)
        except (ValueError, TypeError):
            _fail()
    if xsd is not None and not isinstance(xsd, dict):
        _fail()
    count = xsd.get('total_issues') if xsd else None
    return {**result, 'artifact_id': row['dataset_id'], 'status': row['status'],
            'xml_sha256': row['xml_sha256'] if current else None, 'metadata_current': bool(current),
            'xsd_issue_count': count if current and type(count) is int and 0 <= count <= 100_000 else None,
            'validation_sha256': packages._digest(xsd) if current and xsd else None,
            'xsd_valid': bool(current and row['status'] == 'STORED_XSD_VALID'
                              and xsd and xsd.get('checked') is True and xsd.get('valid') is True
                              and xsd.get('scope') == 'IE515_FULL_DOCUMENT')}


def _observe(db, draft, docs, client_id, actor_id, record_id, *, allow_compatible_history=False, lock_context=True):
    ledger = saved_forms._ledger(draft)
    pointer = next((p for p in ledger['items'] if p['record_id'] == record_id), None)
    if pointer is None:
        raise packages.DeclarationAttachmentAccessError('document_register_record_not_linked')
    record = shipment_context._latest(db, pointer, draft.id, client_id,
                                      allow_compatible_history=allow_compatible_history)
    archived = db.execute(text('SELECT is_archived FROM records WHERE id=:id'), {'id': record_id}).scalar_one()
    declaration = {k: record[k] for k in ('record_id', 'lrn', 'status', 'mrn', 'latest_dataset_id',
                                          'latest_version_no', 'latest_dataset_status', 'dataset_sha256', 'catalog_sha256',
                                          'origin_catalog_sha256','current_catalog_sha256','schema_equal',
                                          'rules_review_required','catalog_revision_status')}
    declaration['archived'] = bool(archived)
    # The verified origin and current dataset precede the existing source inspection.
    source, _ = jobs._source(db, draft, actor_id, lock_sources=lock_context, lock_context=lock_context)
    registry = reviews._response(draft, reviews._ledger(draft, client_id), source)
    policy, _ = selection._policy(db, draft, docs, client_id)
    job_ledger = jobs._load(draft)
    outputs = jobs._response(draft, job_ledger, source, registry['revision'], docs)['jobs']
    copies = [{k: deepcopy(row[k]) for k in ('job_id', 'document_id', 'candidate_id', 'pages', 'source_sha256',
               'state', 'source_current', 'output_sha256', 'output_size', 'copy_profile', 'parts')} for row in outputs]
    profile = jobs.attachment_parts.PROFILE if any(row['copy_profile'] == jobs.attachment_parts.PROFILE for row in outputs) else None
    return {'record': declaration, 'xml': _xml(db, record),
            'source_fingerprint': source['source_fingerprint'], 'source_current': registry['source_current'],
            'registry_revision': registry['revision'], 'registry_sha256': packages._digest(registry),
            'origin_ledger_sha256': packages._digest(ledger), 'policy': policy,
            'copy_ledger_sha256': packages._digest(job_ledger), 'copies': copies,
            **_copy_summary(jobs._job_candidates(source, docs, profile), outputs)}


def inspect_binding(draft_id, actor_id, record_id, expected_fingerprint=None):
    if type(record_id) is not int or record_id <= 0:
        raise packages.DeclarationAttachmentValidationError(['attachment_binding_record_required'])
    if expected_fingerprint is not None and (not isinstance(expected_fingerprint, str)
                                             or _SHA.fullmatch(expected_fingerprint) is None):
        raise packages.DeclarationAttachmentValidationError(['attachment_binding_fingerprint_invalid'])
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=False)
        observed = _observe(db, draft, docs, client_id, actor_id, record_id, allow_compatible_history=True, lock_context=False)
        db.expire_all()
        fresh_draft, fresh_docs, fresh_client = packages._context(db, draft_id, actor_id, lock=False)
        fresh = _observe(db, fresh_draft, fresh_docs, fresh_client, actor_id, record_id, allow_compatible_history=True, lock_context=False)
        if fresh_client != client_id or fresh != observed:
            _fail()
        fingerprint = packages._digest({'contract_version': 1, 'draft_id': draft_id, 'client_id': client_id,
                                         'observed': observed})
        blockers = ['official_attachment_rules_unknown', 'provider_requirements_unknown',
                    'copy_bytes_not_reverified', 'final_binding_not_persisted', 'final_approval_missing']
        if observed['record']['rules_review_required']:
            blockers.append('catalog_revision_review_required')
        if observed['record']['latest_dataset_status'] != 'frozen':
            blockers.append('declaration_not_frozen')
        if observed['record']['archived'] or observed['record']['mrn'] or observed['record']['status'] != 'draft':
            blockers.append('record_not_editable_draft')
        if not observed['source_current']:
            blockers.append('registry_or_source_stale')
        if not observed['policy']['current']:
            blockers.append('staff_attachment_plan_missing_or_stale')
        if not observed['xml']['metadata_current']:
            blockers.append('xml_metadata_unavailable_or_mismatched')
        if not observed['xml']['xsd_valid']:
            blockers.append('xml_xsd_not_valid')
        if not observed['copy_candidate_count'] or observed['current_copy_receipt_count'] != observed['copy_candidate_count']:
            blockers.append('review_copies_missing_or_stale')
        return {'contract_version': 1, 'scope': 'attachment_dataset_review_snapshot', 'draft_id': draft_id,
                **observed, 'fingerprint': fingerprint,
                'matches_expected': expected_fingerprint == fingerprint if expected_fingerprint is not None else None,
                'blockers': blockers, 'provider': None, 'profile': None, 'environment': None,
                'bytes_verified': False, 'final_binding_persisted': False, 'changed': False,
                'can_build': False, 'ready_for_submission': False, 'can_send': False}
