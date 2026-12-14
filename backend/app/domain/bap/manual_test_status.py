"""Tenant-scoped, read-only manual TEST view. A view is never a send permit."""
import os
import time

from fastapi import HTTPException
from sqlalchemy import select, text

from app.domain.bap import record_test, manual_summary
from app.models.bap_user_cert_request import BapUserCertRequest
from app.services import record_xml_artifacts


def _attempt(row, summary=None):
    summary = summary or {}
    state = (row.last_result_json or {}).get(record_test.KEY, {})
    binding = state.get('binding', {})
    source = binding.get('source_binding', {})
    return {
        'transport_submission_id': row.id,
        **{key: source.get(key) for key in ('record_id', 'dataset_id', 'dataset_version')},
        'xml_sha256': binding.get('xml_sha256'),
        'state': state.get('phase', 'CONFLICT_REVIEW_REQUIRED'),
        'delivery': state.get('delivery', 'UNKNOWN'),
        'recording': state.get('recording', 'COMMIT_UNKNOWN'),
        'attempt_ref': state.get('attempt_ref'),
        'submit_consumed': state.get('submit_consumed'),
        'created_at_utc': row.created_at.isoformat() if row.created_at else None,
        'transport_status': summary.get('status', row.status),
        'last_attempt_no': summary.get('last_attempt_no', row.last_attempt_no),
        'last_attempt_at': (summary.get('last_attempt_at', row.last_attempt_at).isoformat()
                            if summary.get('last_attempt_at', row.last_attempt_at) else None),
        'last_provider_ok': summary.get('last_provider_ok', row.last_provider_ok),
        'summary_source': summary.get('summary_source', 'stored_transport_columns'),
    }


def inspect_status(db, user, record_id, dataset_id):
    if not user.is_active or getattr(getattr(user, 'role', None), 'name', '') not in {'admin', 'manager'}:
        raise HTTPException(403, 'Forbidden')
    # Admin read-across permissions in Records do not grant cross-client TEST.
    record = db.execute(text('SELECT id,client_id,record_type,lrn FROM records WHERE id=:rid AND client_id=:cid'),
                        {'rid': record_id, 'cid': user.client_id}).mappings().first()
    if record is None:
        raise HTTPException(404, 'record_not_found')
    dataset = db.execute(text('SELECT id,version_no,dataset_sha256 FROM record_datasets WHERE id=:did AND record_id=:rid'),
                         {'rid': record_id, 'did': dataset_id}).mappings().first()
    if dataset is None:
        raise HTTPException(404, 'dataset_not_found')
    chain = record_test.inspect_manual_chain(db, record_id)
    summaries = manual_summary.load_summaries(db, chain['history'])
    history = [_attempt(row, summaries.get(row.id)) for row in chain['history']]
    out = dict(environment='test', record_id=record_id, dataset_id=dataset_id,
               dataset_version=dataset['version_no'], lrn=record['lrn'],
               bap_request_id=None, can_start=False, can_retry=False,
               can_read=False, read_block_reason='BAP_ONE_XML_READ_DOCID_REQUIRED', read_target=None, latest_read=None,
               block_reason=chain['block_reason'],
               retry_previous_submission_id=chain['previous_submission_id'],
               selected_attempts=[row for row in history if row['dataset_id'] == dataset_id],
               history=history, readiness_is_snapshot=True)
    selected = [] if chain['block_reason'] in {'BAP_MANUAL_CHAIN_INVALID','BAP_MANUAL_HISTORY_REVIEW_REQUIRED'} else [
        row for row in chain['history'] if row.id == chain['previous_submission_id']
        and row.last_result_json[record_test.KEY]['binding']['source_binding']['dataset_id'] == dataset_id]
    if selected:
        state = selected[0].last_result_json[record_test.KEY]
        out['latest_read'] = state.get('latest_read')
    if record['record_type'] != 'EX':
        out['block_reason'] = 'RECORD_TRANSPORT_EX_REQUIRED'
        out['read_block_reason'] = out['block_reason']
        return out
    if os.getenv('BAP_TEST_LOGIN_ENABLED') != '1' or os.getenv('BAP_RECORD_TEST_ENABLED') != '1':
        out['block_reason'] = 'BAP_ONE_XML_TEST_DISABLED'
        out['read_block_reason'] = out['block_reason']
        return out
    candidates = []
    for row in db.execute(select(BapUserCertRequest).where(
            BapUserCertRequest.client_id == user.client_id,
            BapUserCertRequest.archived_at.is_(None))).scalars():
        meta = row.generation_meta_json or {}
        helper = meta.get('signer_helper') or {}
        thumb = (row.crt_parse_meta_json or {}).get('thumbprint_sha1', '')
        if (meta.get('environment') == 'test' and meta.get('rin') and meta.get('represented_eori')
                and len(thumb) == 40 and helper.get('user_id') == user.id
                and helper.get('thumbprint') == thumb and helper.get('expires_at', 0) > time.time()):
            candidates.append(row)
    if len(candidates) != 1:
        out['block_reason'] = 'BAP_TEST_IDENTITY_AMBIGUOUS' if candidates else 'BAP_TEST_HELPER_NOT_PAIRED'
        out['read_block_reason'] = out['block_reason']
        return out
    chosen = candidates[0]
    out['bap_request_id'] = chosen.id
    helper = chosen.generation_meta_json['signer_helper']
    if time.time() - helper.get('last_seen', 0) >= 45:
        out['block_reason'] = 'BAP_TEST_HELPER_OFFLINE'
        out['read_block_reason'] = out['block_reason']
        return out
    challenge = chosen.generation_meta_json.get('test_login_challenge') or {}
    job = chosen.generation_meta_json.get('signer_job') or {}
    if (challenge.get('phase') == 'CONFIRMING' or job.get('status') == 'confirming'
            or (challenge.get('phase') not in {None, 'COMPLETE', 'FAILED'} and challenge.get('expires_at', 0) > time.time())
            or (job.get('status') in {'queued', 'signing', 'confirming'} and job.get('expires_at', 0) > time.time())):
        out['block_reason'] = 'BAP_TEST_CHALLENGE_IN_PROGRESS'
        out['read_block_reason'] = out['block_reason']
        return out
    if selected and chain['block_reason'] not in {'BAP_MANUAL_CHAIN_INVALID','BAP_MANUAL_HISTORY_REVIEW_REQUIRED'}:
        state = selected[0].last_result_json[record_test.KEY]
        binding = state['binding']
        identity = {'rin_sha256':record_test.digest(chosen.generation_meta_json['rin'].encode()),
                    'eori':chosen.generation_meta_json['represented_eori'],
                    'thumbprint':chosen.crt_parse_meta_json['thumbprint_sha1']}
        if (binding.get('actor_user_id') == user.id and binding.get('client_id') == user.client_id
                and binding.get('bap_request_id') == chosen.id and binding.get('identity') == identity
                and record_test.canonical(binding) == state.get('binding_sha256')
                and state.get('submit_consumed') is True and state.get('recording') == 'COMMITTED'
                and state.get('delivery') in {'REPOSITORY_ACKNOWLEDGED','RESPONSE_RECEIVED'}
                and isinstance(state.get('doc_id'), str) and state['doc_id'].strip()):
            out.update(can_read=True, read_block_reason=None,
                read_target=dict(transport_submission_id=selected[0].id,
                    **{k:binding['source_binding'][k] for k in ('record_id','dataset_id','dataset_version')},
                    submission_binding_sha256=state['binding_sha256'], doc_id=state['doc_id']))
    descriptor = record_xml_artifacts.describe(db, dataset_id)
    if not descriptor.get('manual_send_available'):
        out['block_reason'] = 'ARCHIVE_XML_NOT_STORED'
        return out
    try:
        record_xml_artifacts.load_bytes(db, record_id, dataset_id, user.client_id,
            expected_dataset_sha256=dataset['dataset_sha256'], expected_xml_sha256=descriptor['xml_sha256'])
    except HTTPException as exc:
        out['block_reason'] = str(exc.detail)
        return out
    out.update(can_start=chain['can_start'], can_retry=chain['can_retry'])
    return out
