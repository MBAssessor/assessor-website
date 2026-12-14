"""Durable technical review-copy tasks. No legal selection, transport or retries."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path, PureWindowsPath
import stat
import re
import time
from uuid import uuid4
from typing import Literal

from pydantic import StrictStr, Field, field_validator
from sqlalchemy import select, or_, inspect as sqlalchemy_inspect
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.declarations.attachment_derivative import prepare_pdf_copy
from app.domain.declarations import attachment_parts
from app.domain.declarations.attachment_parts_worker import PROCESSING_REVISION as PARTS_PROCESSING_REVISION
from app.domain.document_register import preview, reviews, attachment_automation as automation
from app.domain.document_register.contracts import StrictContract, _uuid
from app.models import OrderDraft
from app.services.document_scanner import configured_scanner

KEY = '_document_attachment_jobs_v1'
MAX_BYTES = 15 * 1024 * 1024
MAX_PUBLISHED = 35 * 1024 * 1024
STATES = {'queued', 'running', 'needs_review', 'blocked', 'stale'}


class QueueIn(StrictContract):
    request_id: StrictStr
    expected_source_fingerprint: StrictStr = Field(pattern=r'^[0-9a-f]{64}$', max_length=64)
    copy_profile: Literal['page_parts_2500k_v1'] | None = None
    processing_revision: Literal['lossless_quality_fallback_v2'] | None = None
    _id = field_validator('request_id')(_uuid)


def _fail(code):
    raise packages.DeclarationAttachmentConflictError(code)


def _now():
    return datetime.now(timezone.utc)


def _hash(value):
    return reviews._bounded(value)


def _load(draft):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'requests': [], 'jobs': [], 'events': []}))
    try:
        _hash(ledger)
        if (type(ledger) is not dict or set(ledger) != {'version', 'requests', 'jobs', 'events'}
                or type(ledger['version']) is not int or ledger['version'] != 1
                or any(type(ledger[k]) is not list for k in ('requests', 'jobs', 'events'))
                or len(ledger['jobs']) > 60 or len(ledger['requests']) > 20 or len(ledger['events']) > 240):
            raise ValueError('ledger')
        ids = set()
        for job in ledger['jobs']:
            candidate = job['candidate']
            if (type(job) is not dict or set(job) - {'copy_profile','processing_revision'} != {'job_id', 'draft_id', 'client_id', 'actor_id', 'candidate', 'source_fingerprint', 'registry_revision', 'binding_sha256'}
                    or ('copy_profile' in job and job['copy_profile'] != attachment_parts.PROFILE)
                    or ('processing_revision' in job and (job['processing_revision'] != PARTS_PROCESSING_REVISION
                        or job.get('copy_profile') != attachment_parts.PROFILE))
                    or type(candidate) is not dict or set(candidate) != {'document_id', 'candidate_id', 'document_kind', 'source_sha256', 'pages'}
                    or type(candidate['document_id']) is not int or candidate['document_id'] <= 0
                    or not automation._pages(candidate['pages'])
                    or any(type(v) is not str or re.fullmatch(r'[0-9a-f]{64}', v) is None for v in (candidate['candidate_id'], candidate['source_sha256'], job['source_fingerprint']))
                    or type(job['registry_revision']) is not int or not 0 <= job['registry_revision'] <= 100
                    or job['job_id'] in ids or _uuid(job['job_id']) != job['job_id']
                    or type(job['actor_id']) is not int or job['actor_id'] <= 0
                    or type(job['client_id']) is not int or job['client_id'] <= 0
                    or type(job['draft_id']) is not int or job['draft_id'] != draft.id
                    or job['binding_sha256'] != _hash({k: v for k, v in job.items() if k != 'binding_sha256'})):
                raise ValueError('job')
            ids.add(job['job_id'])
        requests = set()
        for request in ledger['requests']:
            if (set(request) != {'request_id', 'intent_sha256', 'job_ids', 'receipt_sha256'}
                    or type(request['job_ids']) is not list or len(set(request['job_ids'])) != len(request['job_ids'])
                    or request['request_id'] in requests or _uuid(request['request_id']) != request['request_id']
                    or not set(request['job_ids']) <= ids
                    or request['receipt_sha256'] != _hash({k:v for k,v in request.items() if k != 'receipt_sha256'})):
                raise ValueError('request')
            requests.add(request['request_id'])
        previous, state = None, {}
        for sequence, event in enumerate(ledger['events'], 1):
            old = state.get(event['job_id'])
            if (set(event) != {'sequence', 'job_id', 'state', 'at', 'details', 'previous_sha256', 'event_sha256'}
                    or type(event['details']) is not dict or event['sequence'] != sequence or type(event['sequence']) is not int
                    or event['job_id'] not in ids or event['state'] not in STATES
                    or event['previous_sha256'] != previous
                    or event['event_sha256'] != _hash({k:v for k,v in event.items() if k != 'event_sha256'})
                    or datetime.fromisoformat(event['at']).tzinfo is None
                    or not ((old is None and event['state'] == 'queued')
                        or (old == 'queued' and event['state'] in {'running', 'blocked', 'stale'})
                        or (old == 'running' and event['state'] in {'needs_review', 'blocked', 'stale'}))):
                raise ValueError('event')
            if event['state'] == 'running':
                if (set(event['details']) != {'claim_token', 'lease_until'}
                        or _uuid(event['details']['claim_token']) != event['details']['claim_token']
                        or datetime.fromisoformat(event['details']['lease_until']).tzinfo is None):
                    raise ValueError('claim')
            state[event['job_id']] = event['state']; previous = event['event_sha256']
        if set(state) != ids:
            raise ValueError('missing_event')
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        _fail('attachment_jobs_history_invalid')
    return ledger


def _latest(ledger, job_id):
    return next(event for event in reversed(ledger['events']) if event['job_id'] == job_id)


def _event(ledger, job_id, state, details):
    event = {'sequence': len(ledger['events']) + 1, 'job_id': job_id, 'state': state,
        'at': _now().isoformat(), 'details': deepcopy(details),
        'previous_sha256': ledger['events'][-1]['event_sha256'] if ledger['events'] else None}
    event['event_sha256'] = _hash(event)
    ledger['events'].append(event)


def _save(db, draft, ledger, event, actor_id, client_id, job_id=None):
    _hash(ledger)
    draft.extracted_data = {**(draft.extracted_data or {}), KEY: ledger}
    _load(draft)
    db.flush()
    packages.log_event_system(db, event, user_id=actor_id, client_id=client_id,
        meta_dict={'draft_id': draft.id, 'job_id': job_id, 'ledger_sha256': _hash(ledger)})


def _source(db, draft, actor_id, *, lock_sources=True, lock_context=True):
    source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor_id,
        lock_sources=lock_sources, lock_context=lock_context)
    registry = reviews._ledger(draft, (draft.extracted_data or {})['client_id'])
    state = reviews._response(draft, registry, source)
    source['_review_context'] = {'revision':registry['revision'],'current':state['source_current'],
        'documents':state['documents']}
    return source, registry['revision']


def _candidates(source, docs):
    by_id = {doc.id: doc for doc in docs}
    results = []
    for file in source['files']:
        doc = by_id[file['document_id']]
        if (file['state'] != 'available' or type(doc.filename) is not str
                or not doc.filename.lower().endswith('.pdf') or not 0 < doc.size_bytes <= MAX_BYTES):
            continue
        for candidate in file['analysis']['documents']:
            results.append({'document_id': doc.id, 'candidate_id': candidate['candidate_id'],
                'document_kind': candidate['document_kind'], 'source_sha256': file['sha256'],
                'pages': list(range(candidate['page_start'], candidate['page_end'] + 1))})
    return results


def _job_candidates(source, docs, profile=None):
    registry=source.get('_review_context',{})
    if profile != attachment_parts.PROFILE or not registry.get('revision'):
        return _candidates(source,docs)
    if registry.get('current') is not True:
        return []
    files={f['document_id']:f for f in source['files'] if f['state']=='available'}
    allowed={d.id for d in docs if type(d.filename) is str and d.filename.lower().endswith('.pdf') and 0<d.size_bytes<=MAX_BYTES}
    return [{'document_id':row['document_id'],'candidate_id':_hash({'logical_id':row['logical_id'],'source_sha256':files[row['document_id']]['sha256']}),
        'document_kind':row['document_kind'],'source_sha256':files[row['document_id']]['sha256'],
        'pages':list(range(row['page_start'],row['page_end']+1))}
        for row in registry['documents'] if row['confirmed'] and row['document_id'] in files and row['document_id'] in allowed]


def _current(job, source, revision, docs):
    return (job['source_fingerprint'] == source['source_fingerprint'] and job['registry_revision'] == revision
        and job['candidate'] in _job_candidates(source, docs, job.get('copy_profile')))


def _response(draft, ledger, source, revision, docs, receipt=None, replayed=False):
    result = []
    for job in ledger['jobs']:
        event = _latest(ledger, job['job_id'])
        current = _current(job, source, revision, docs)
        output = event['details'].get('output', {})
        result.append({'job_id': job['job_id'], **deepcopy(job['candidate']),
            'state': event['state'], 'reason': event['details'].get('reason'), 'source_current': current,
            'copy_available': current and event['state'] == 'needs_review',
            'output_sha256': output.get('sha256'), 'output_size': output.get('size'),
            'copy_profile': job.get('copy_profile'),
            'processing_revision': job.get('processing_revision'),
            'parts': [{'part_number':p['manifest']['part_number'],'part_count':p['manifest']['part_count'],
                'pages':[m['source_page'] for m in p['manifest']['page_map']],
                'size':p['manifest']['output_size'],'sha256':p['manifest']['output_sha256']}
                for p in event['details'].get('parts',[])],
            'purpose': 'review_copy', 'ai_status': event['details'].get('ai_status', event['details'].get('plan', {}).get('adapter_status')),
            'ai_assessment': automation.assessment_summary(event['details'].get('plan')),
            'review_scope': 'technical_copy_quality_and_safety',
            'selection_proposal': next((d['action'] for d in event['details'].get('plan', {}).get('documents', [])), 'unknown'),
            'requires_review': True, 'can_send': False})
    return {'contract_version': 1, 'draft_id': draft.id, 'source_fingerprint': source['source_fingerprint'],
        'registry_revision': revision, 'jobs': result, 'operation_receipt': deepcopy(receipt),
        'queued_count': sum(j['state'] == 'queued' for j in result), 'running_count': sum(j['state'] == 'running' for j in result),
        'operation_receipts': [{k: r[k] for k in ('request_id', 'job_ids', 'receipt_sha256')} for r in ledger['requests']],
        'replayed': replayed, 'requires_review': True, 'can_send': False}


def queue_jobs(draft_id, actor_id, payload):
    request = QueueIn.model_validate(payload).model_dump(mode='json', exclude_none=True)
    if request.get('processing_revision') and request.get('copy_profile') != attachment_parts.PROFILE:
        _fail('processing_revision_requires_parts_profile')
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        ledger = _load(draft)
        intent = _hash({'draft_id': draft_id, 'actor_id': actor_id, 'client_id': client_id, 'request': request})
        old = next((r for r in ledger['requests'] if r['request_id'] == request['request_id']), None)
        if old:
            if old['intent_sha256'] != intent:
                _fail('attachment_jobs_request_reused')
            try:
                with db.begin_nested():
                    source, revision = _source(db, draft, actor_id)
            except (packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentValidationError, SQLAlchemyError, OSError):
                source, revision = {'files': [], 'source_fingerprint': preview._digest({'unavailable': True})}, 0
            return _response(draft, ledger, source, revision, docs, old, True)
        source, revision = _source(db, draft, actor_id)
        if source['source_fingerprint'] != request['expected_source_fingerprint']:
            _fail('document_register_source_changed')
        candidates = _job_candidates(source, docs, request.get('copy_profile'))
        if not candidates:
            _fail('attachment_jobs_no_safe_candidates')
        if request.get('copy_profile') == attachment_parts.PROFILE:
            for candidate in candidates:
                # Revision is an explicit new technical attempt, never a way
                # to cross an active old lease or reset an existing receipt.
                if any(j.get('copy_profile') == attachment_parts.PROFILE
                       and j.get('processing_revision') != request.get('processing_revision')
                       and all(j['candidate'][key] == candidate[key] for key in ('document_id','source_sha256','pages'))
                       and _latest(ledger,j['job_id'])['state'] in {'queued','running'} for j in ledger['jobs']):
                    _fail('attachment_job_previous_attempt_active')
        new_candidates = [candidate for candidate in candidates if not any(j['candidate'] == candidate
            and j['source_fingerprint'] == source['source_fingerprint'] and j['registry_revision'] == revision
            and j.get('copy_profile') == request.get('copy_profile')
            and j.get('processing_revision') == request.get('processing_revision') for j in ledger['jobs'])]
        if len(ledger['requests']) >= 20 or len(ledger['jobs']) + len(new_candidates) > 60:
            _fail('attachment_jobs_limit')
        jobs = []
        for candidate in candidates:
            # A new request cannot silently retry an existing same-source task.
            previous = next((j for j in ledger['jobs'] if j['candidate'] == candidate and j['source_fingerprint'] == source['source_fingerprint']
                    and j['registry_revision'] == revision and j.get('copy_profile') == request.get('copy_profile')
                    and j.get('processing_revision') == request.get('processing_revision')), None)
            if previous:
                jobs.append(previous['job_id'])
                continue
            job = {'job_id': str(uuid4()), 'draft_id': draft_id, 'client_id': client_id, 'actor_id': actor_id,
                'candidate': candidate, 'source_fingerprint': source['source_fingerprint'], 'registry_revision': revision}
            if request.get('copy_profile'):
                job['copy_profile'] = request['copy_profile']
            if request.get('processing_revision'):
                job['processing_revision'] = request['processing_revision']
            job['binding_sha256'] = _hash(job)
            ledger['jobs'].append(job); jobs.append(job['job_id'])
            _event(ledger, job['job_id'], 'queued', {'reason': 'technical_review_copy_not_legal_selection'})
        receipt = {'request_id': request['request_id'], 'intent_sha256': intent, 'job_ids': jobs}
        receipt['receipt_sha256'] = _hash(receipt)
        ledger['requests'].append(receipt)
        result = _response(draft, ledger, source, revision, docs, receipt)
        db.expire_all()
        fresh, _, _ = packages._context(db, draft_id, actor_id)
        final, final_revision = _source(db, fresh, actor_id)
        if final['source_fingerprint'] != source['source_fingerprint'] or final_revision != revision:
            _fail('document_register_source_changed')
        _save(db, draft, ledger, 'document_attachment_jobs_queued', actor_id, client_id)
        return result


def inspect_jobs(draft_id, actor_id):
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, docs, _ = packages._context(db, draft_id, actor_id, lock=False)
        source, revision = _source(db, draft, actor_id, lock_sources=False, lock_context=False)
        return _response(draft, _load(draft), source, revision, docs)


def _claim():
    with packages.SessionLocal() as db:
        ids = list(db.scalars(select(OrderDraft.id).where(OrderDraft.status == 'draft').order_by(OrderDraft.id)))
    for identity in ids:
        with packages.SessionLocal() as db:
            draft = db.scalar(select(OrderDraft).where(OrderDraft.id == identity).with_for_update(skip_locked=True))
            if draft is None or KEY not in (draft.extracted_data or {}):
                continue
            ledger = _load(draft)
            for job in ledger['jobs']:
                event = _latest(ledger, job['job_id'])
                if event['state'] == 'running' and datetime.fromisoformat(event['details']['lease_until']) <= _now():
                    _event(ledger, job['job_id'], 'blocked', {'reason': 'lease_expired_manual_reconciliation_required'})
                    _save(db, draft, ledger, 'document_attachment_job_blocked', job['actor_id'], job['client_id'], job['job_id'])
                    return {'expired': True, 'job': job}
                if event['state'] == 'queued':
                    token = str(uuid4())
                    _event(ledger, job['job_id'], 'running', {'claim_token': token,
                        'lease_until': (_now() + timedelta(seconds=240)).isoformat()})
                    _save(db, draft, ledger, 'document_attachment_job_claimed', job['actor_id'], job['client_id'], job['job_id'])
                    return {'job': job, 'token': token}
    return None


def _live(db, job):
    draft, docs, client_id = packages._context(db, job['draft_id'], job['actor_id'])
    if client_id != job['client_id']:
        raise packages.DeclarationAttachmentAccessError('attachment_job_owner_changed')
    source, revision = _source(db, draft, job['actor_id'])
    if not _current(job, source, revision, docs):
        _fail('document_register_source_changed')
    doc = next(d for d in docs if d.id == job['candidate']['document_id'])
    _, receipt = preview._source(db, draft, doc, client_id, lock=True)
    return draft, receipt


def _check_path(path, *, directory=False):
    info = path.lstat()
    if (path.is_symlink() or getattr(path, 'is_junction', lambda: False)()
            or (not stat.S_ISDIR(info.st_mode) if directory else not stat.S_ISREG(info.st_mode))
            or (not directory and info.st_nlink != 1)
            or info.st_uid != getattr(os, 'getuid', lambda: info.st_uid)()
            or (os.name != 'nt' and info.st_mode & 0o077)):
        _fail('attachment_copy_path_unsafe')
    return info


def _path(job, *, create=False, part=None):
    root = packages.get_imap_storage_dir().absolute()
    for ancestor in (root, *root.parents):
        if ancestor.is_symlink() or getattr(ancestor, 'is_junction', lambda: False)():
            _fail('attachment_copy_root_unsafe')
    path = root
    for component in ('document_register_copies', str(job['client_id']), str(job['draft_id']), job['job_id']):
        path = path / component
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        _check_path(path, directory=True)
    if part is not None and (type(part) is not int or not 1 <= part <= 20):
        _fail('attachment_copy_part_invalid')
    return path / ('output.pdf' if part is None else f'part-{part:02d}.pdf')


def _write_output(job, output, part=None):
    path = _path(job, create=True, part=part)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(output); stream.flush(); os.fsync(stream.fileno())
    _check_path(path)


def _read_output(job, expected, part=None):
    path = _path(job, part=part)
    before = _check_path(path)
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (info.st_ino != before.st_ino or info.st_dev != before.st_dev or info.st_nlink != 1
                or not 0 < info.st_size <= MAX_BYTES):
            _fail('attachment_copy_changed')
        output = stream.read(MAX_BYTES + 1)
    after = _check_path(path)
    if (after.st_ino != info.st_ino or after.st_dev != info.st_dev
            or len(output) != expected['size'] or hashlib.sha256(output).hexdigest() != expected['sha256']):
        _fail('attachment_copy_changed')
    return output


def _validate_result(result, job, original):
    if type(result) is not dict or result.get('state') != 'candidate':
        raise ValueError('copy_preparation_blocked')
    output, manifest = result.get('data'), result.get('manifest')
    _hash(manifest)
    page_map = manifest.get('page_map') if type(manifest) is dict else None
    if (type(output) is not bytes or not output.startswith(b'%PDF-') or not 0 < len(output) <= MAX_BYTES
            or type(manifest) is not dict or manifest.get('source_sha256') != job['candidate']['source_sha256']
            or type(manifest.get('source_size')) is not int or type(manifest.get('output_size')) is not int
            or manifest.get('source_size') != len(original) or manifest.get('output_size') != len(output)
            or manifest.get('output_sha256') != hashlib.sha256(output).hexdigest()
            or type(page_map) is not list or any(type(p) is not dict or set(p) != {'source_page', 'output_page'}
                or type(p['source_page']) is not int or type(p['output_page']) is not int for p in page_map)
            or page_map != [{'source_page': p, 'output_page': i} for i, p in enumerate(job['candidate']['pages'], 1)]
            or type(manifest.get('quality')) is not dict or manifest['quality'].get('all_selected_pages_match') is not True
            or manifest.get('antivirus_status') != 'pending' or manifest.get('can_send') is not False):
        raise ValueError('copy_manifest_invalid')
    return output, manifest


def _scan(scanner, output):
    verdict = scanner.scan(output)
    if verdict.status != 'CLEAN' or type(verdict.version) is not str or not 0 < len(verdict.version) <= 255:
        raise ValueError('copy_scanner_not_clean')
    return {'status': 'CLEAN', 'version': verdict.version, 'at': _now().isoformat(),
        'output_sha256': hashlib.sha256(output).hexdigest()}


def _validate_processing_revision(job, parts):
    revision = job.get('processing_revision')
    if revision is not None and any(part['manifest'].get('quality',{}).get('processing_revision') != revision for part in parts):
        raise ValueError('copy_processing_revision_mismatch')


def run_one(*, ai_adapter=None, scanner=None, prepare_copy=None):
    from app.domain.document_register import automation_policy
    if not (automation_policy.automatic_allowed('attachment_proposal')
            and automation_policy.automatic_allowed('technical_copy_generation')):
        return {'worked': False, 'state': 'forbidden'}
    deadline = time.monotonic() + 180
    claim = _claim()
    if claim is None:
        return {'worked': False}
    job = claim['job']
    if claim.get('expired'):
        return {'worked': True, 'job_id': job['job_id'], 'state': 'blocked'}
    state, details = 'blocked', {'reason': 'technical_copy_preparation_failed'}
    output = None
    try:
        with packages.SessionLocal() as db:
            _, receipt = _live(db, job)
            original = packages.verified_bytes(receipt)
            if not 0 < len(original) <= MAX_BYTES or hashlib.sha256(original).hexdigest() != job['candidate']['source_sha256']:
                raise ValueError('source_invalid')
            # _live independently validated this exact CLEAN receipt/review.
            review = receipt.extraction['review']
            first_page = next(page for page in review['pages'] if page['page'] == job['candidate']['pages'][0])
            excerpt = review['text'][first_page['start']:first_page['end']].encode('utf-8')[:480].decode('utf-8', errors='ignore')
        # The DB transaction/locks are closed during inference, rendering and AV.
        candidate = job['candidate']
        document = {'document_id': candidate['candidate_id'], 'source_id': str(candidate['document_id']),
            'source_sha256': candidate['source_sha256'], 'document_type': candidate['document_kind'], 'pages': candidate['pages'],
            'provenance': {'candidate_id': candidate['candidate_id'], 'scope': 'technical_copy',
                'page': first_page['page'], 'excerpt': excerpt, 'excerpt_only': True, 'full_page_provided': False},
            'registry_revision': job['registry_revision'], 'registry_fingerprint': job['source_fingerprint']}
        policy = {'policy_id': 'technical_review_only', 'version': '1',
            'authority': 'operator_workflow_only', 'allow_ai_proposals': ai_adapter is not None, 'rules': []}
        try:
            plan = automation.plan_attachments([document], policy,
                ai_adapter=ai_adapter, ai_identity=ai_adapter.identity if ai_adapter is not None else None)
            ai_status = plan['adapter_status']
        except Exception:
            # Model availability never authorizes or prevents a safe technical
            # copy. The fallback's independently hashed decisions stay unknown.
            plan = automation.plan_attachments([document], {**policy, 'allow_ai_proposals': False})
            ai_status = 'unavailable'
        if job.get('copy_profile') == attachment_parts.PROFILE:
            result = attachment_parts.prepare_document_parts(original, candidate['source_sha256'], list(candidate['pages']), profile_id=attachment_parts.PROFILE)
            if result.get('state') == 'blocked':
                details={'reason':result['reason']}
                raise ValueError('part_preparation_blocked')
            parts, bundle = attachment_parts.validate_parts(result,candidate['source_sha256'],len(original),candidate['pages'])
            _validate_processing_revision(job,parts)
            scanned=[{'manifest':p['manifest'],'scan':_scan(scanner or configured_scanner(),p['data'])} for p in parts]
            output=[p['data'] for p in parts]
            details={'reason':'technical_parts_require_human_review','parts':scanned,'bundle_manifest':bundle,
                'plan':plan,'ai_status':ai_status,'output':{'size':sum(map(len,output)),
                'sha256':_hash([p['manifest']['output_sha256'] for p in parts])}}
        else:
            result = (prepare_copy or prepare_pdf_copy)(original, candidate['source_sha256'], list(candidate['pages']))
            output, manifest = _validate_result(result, job, original)
            scan = _scan(scanner or configured_scanner(), output)
            details = {'reason': 'technical_copy_requires_human_review', 'manifest': manifest,
                'scan': scan, 'plan': plan, 'ai_status': ai_status,
                'output': {'sha256': hashlib.sha256(output).hexdigest(), 'size': len(output)}}
        state = 'needs_review'
    except packages.DeclarationAttachmentConflictError:
        state, details = 'stale', {'reason': 'source_or_registry_changed'}
    except packages.DeclarationAttachmentAccessError:
        details = {'reason': 'actor_or_owner_access_revoked'}
    except Exception:
        pass
    with packages.SessionLocal() as db:
        draft = db.scalar(select(OrderDraft).where(OrderDraft.id == job['draft_id']).with_for_update())
        ledger = _load(draft)
        event = _latest(ledger, job['job_id'])
        if event['state'] != 'running' or event['details']['claim_token'] != claim['token']:
            return {'worked': True, 'job_id': job['job_id'], 'state': event['state']}
        if datetime.fromisoformat(event['details']['lease_until']) <= _now():
            state, details = 'blocked', {'reason': 'lease_expired_manual_reconciliation_required'}
        if state == 'needs_review':
            try:
                if time.monotonic() >= deadline:
                    raise ValueError('technical_copy_work_budget')
                _live(db, job)
                used = sum(_latest(ledger, j['job_id'])['details'].get('output', {}).get('size', 0) for j in ledger['jobs'])
                if used + details['output']['size'] > MAX_PUBLISHED:
                    raise ValueError('copy_byte_budget')
                if job.get('copy_profile') == attachment_parts.PROFILE:
                    for index,data in enumerate(output,1):
                        m=details['parts'][index-1]['manifest']
                        _write_output(job,data,part=index)
                        _read_output(job,{'sha256':m['output_sha256'],'size':m['output_size']},part=index)
                else:
                    _write_output(job, output)
                    _read_output(job, details['output'])
                # File is inert until this terminal metadata+audit COMMIT succeeds.
                db.expire_all()
                _live(db, job)
                if datetime.fromisoformat(event['details']['lease_until']) <= _now() or time.monotonic() >= deadline:
                    raise ValueError('technical_copy_work_budget')
            except packages.DeclarationAttachmentConflictError:
                state, details = 'stale', {'reason': 'source_or_registry_changed'}
            except packages.DeclarationAttachmentAccessError:
                state, details = 'blocked', {'reason': 'actor_or_owner_access_revoked'}
            except Exception:
                state, details = 'blocked', {'reason': 'copy_storage_or_budget_failed'}
        _event(ledger, job['job_id'], state, details)
        _save(db, draft, ledger, 'document_attachment_job_completed', job['actor_id'], job['client_id'], job['job_id'])
    return {'worked': True, 'job_id': job['job_id'], 'state': state}


def _copy_read_snapshot(db, draft_id, actor_id, job_id):
    """Short locked authorization/source snapshot, excluding unrelated copy jobs.

    No OCR, model, renderer, scanner or source-byte reads belong in this phase.
    Lock the draft first, as publication and registry writes do.
    """
    from app.models import User, DraftDocument
    from app.models.role import Role
    from app.models.document_ingest import DocumentIngest
    from app.models.inbound_message_attachment import InboundMessageAttachment
    from app.models.inbound_message import InboundMessage
    from app.models.order import Order

    draft, _, client_id = packages._context(db, draft_id, actor_id)
    ledger = _load(draft)
    job = next((j for j in ledger['jobs'] if j['job_id'] == job_id), None)
    if job is None or job['client_id'] != client_id:
        raise packages.DeclarationAttachmentNotFoundError('attachment_copy_not_found')
    event = _latest(ledger, job_id)
    if event['state'] != 'needs_review':
        _fail('attachment_copy_not_published')

    def rows(model, predicate):
        return list(db.scalars(select(model).where(predicate).order_by(model.id)
            .with_for_update().execution_options(populate_existing=True)))

    def values(row, keys=None):
        keys = keys or [a.key for a in sqlalchemy_inspect(type(row)).column_attrs]
        result = {}
        for key in keys:
            value = getattr(row, key)
            result[key] = value.isoformat() if isinstance(value, datetime) else deepcopy(value)
        return result

    users = rows(User, User.id.in_({actor_id, job['actor_id']}))
    roles = rows(Role, Role.id.in_([u.role_id for u in users]))
    docs = rows(DraftDocument, DraftDocument.draft_id == draft_id)
    attachment_ids = [d.inbound_message_attachment_id for d in docs if d.inbound_message_attachment_id is not None]
    attachments = rows(InboundMessageAttachment, InboundMessageAttachment.id.in_(attachment_ids))
    root = packages.get_imap_storage_dir().resolve()
    # Only construct lexical in-root lookup keys here. Full path/symlink and
    # source-byte validation remains in preview._source outside row locks.
    paths = []
    for doc in docs:
        key = doc.storage_key
        if (isinstance(key, str) and key and '\\' not in key
                and not Path(key).is_absolute() and not PureWindowsPath(key).anchor
                and not PureWindowsPath(key).drive
                and all(p not in {'', '.', '..'} for p in key.split('/'))):
            paths.append(str(root / key))
    receipts = rows(DocumentIngest, or_(DocumentIngest.draft_document_id.in_([d.id for d in docs]),
        DocumentIngest.inbound_attachment_id.in_(attachment_ids), DocumentIngest.storage_path.in_(paths)))
    messages = rows(InboundMessage, InboundMessage.id == draft.inbound_message_id)
    orders = rows(Order, Order.id == draft.order_id)
    # Never include password hashes or mailbox credentials in this projection.
    snapshot = {'draft': {'id': draft.id, 'status': draft.status,
        'client_id': client_id, 'order_id': draft.order_id,
        'inbound_message_id': draft.inbound_message_id,
        'registry': deepcopy((draft.extracted_data or {}).get(reviews.KEY))},
        'users': [values(u, ['id', 'client_id', 'role_id', 'is_active']) for u in users],
        'roles': [values(r, ['id', 'name']) for r in roles],
        'messages': [values(m, ['id', 'client_id']) for m in messages],
        'orders': [values(o, ['id', 'client_id']) for o in orders],
        'documents': [values(d) for d in docs],
        'attachments': [values(a) for a in attachments],
        'receipts': [values(r) for r in receipts],
        'job': deepcopy(job), 'event': deepcopy(event),
        'config': {'analyzer': preview.candidates.ANALYZER_VERSION,
            'issuer': preview.issuer_candidates.VERSION,
            'storage': str(packages.get_imap_storage_dir().resolve()),
            'processing_revision': PARTS_PROCESSING_REVISION}}
    return deepcopy(job), deepcopy(event), client_id, preview._digest(snapshot)


def read_copy(draft_id, actor_id, job_id, part=None):
    _uuid(job_id)
    # Phase 1: capture the exact authorized state, then release all row locks.
    with packages.SessionLocal() as db:
        job, event, client_id, snapshot = _copy_read_snapshot(db, draft_id, actor_id, job_id)

    # Phase 2: full source analysis and authorization without FOR UPDATE. Nothing
    # is returned until phase 3 has locked and revalidated every relevant row.
    with packages.SessionLocal() as db:
        draft, docs, owner = packages._context(db, draft_id, job['actor_id'], lock=False)
        if owner != client_id:
            raise packages.DeclarationAttachmentAccessError('attachment_job_owner_changed')
        source, revision = _source(db, draft, job['actor_id'], lock_sources=False, lock_context=False)
        if not _current(job, source, revision, docs):
            _fail('document_register_source_changed')
        originals = {}
        original = None
        for file in source['files']:
            if file['state'] != 'available':
                continue
            doc = next(d for d in docs if d.id == file['document_id'])
            _, receipt = preview._source(db, draft, doc, client_id, lock=False)
            data = packages.verified_bytes(receipt)
            originals[receipt.id] = {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}
            if doc.id == job['candidate']['document_id']:
                original = data
        if original is None:
            _fail('document_register_source_changed')

    details = event['details']
    outputs = []
    if job.get('copy_profile') == attachment_parts.PROFILE:
        parts=[]
        for index,item in enumerate(details['parts'],1):
            m=item['manifest'];scan=item['scan']
            data=_read_output(job,{'sha256':m['output_sha256'],'size':m['output_size']},part=index)
            if scan.get('status')!='CLEAN' or scan.get('output_sha256')!=m['output_sha256']:
                _fail('attachment_copy_receipt_invalid')
            parts.append({'data':data,'manifest':m})
            outputs.append((index, {'sha256': m['output_sha256'], 'size': m['output_size']}))
        attachment_parts.validate_parts({'state':'candidate_set','parts':parts,'manifest':details['bundle_manifest']},
            job['candidate']['source_sha256'],len(original),job['candidate']['pages'])
        _validate_processing_revision(job,parts)
        if part is None and len(parts)==1:
            part=1
        if type(part) is not int or not 1<=part<=len(parts):
            _fail('attachment_copy_part_required')
        selected=parts[part-1]
        output = selected['data']
        filename = f'document-review-{job_id}-part-{part}-of-{len(parts)}.pdf'
    else:
        if part is not None:
            _fail('attachment_copy_part_invalid')
        output = _read_output(job, details['output'])
        manifest, scan = details['manifest'], details['scan']
        _validate_result({'state': 'candidate', 'data': output, 'manifest': manifest}, job, original)
        if (manifest['output_sha256'] != details['output']['sha256'] or manifest['output_size'] != len(output)
                or manifest['source_sha256'] != job['candidate']['source_sha256']
                or scan['status'] != 'CLEAN' or scan['output_sha256'] != details['output']['sha256']):
            _fail('attachment_copy_receipt_invalid')
        outputs.append((None, details['output']))
        filename = 'document-review-' + job_id + '.pdf'
    # AV and (potentially expensive) quality checks hold no DB transaction.
    read_scan = _scan(configured_scanner(), output)

    # Phase 3: short exact revalidation. Do not repeat OCR/issuer inference here.
    from app.models.document_ingest import DocumentIngest
    with packages.SessionLocal() as db:
        _, _, _, final = _copy_read_snapshot(db, draft_id, actor_id, job_id)
        if final != snapshot:
            _fail('document_register_source_changed')
        for receipt_id, expected in originals.items():
            data = packages.verified_bytes(db.get(DocumentIngest, receipt_id))
            if len(data) != expected['size'] or hashlib.sha256(data).hexdigest() != expected['sha256']:
                _fail('document_register_source_changed')
        for number, expected in outputs:
            _read_output(job, expected, part=number)
        packages.log_event_system(db, 'document_attachment_copy_viewed', user_id=actor_id, client_id=client_id,
            meta_dict={'draft_id': draft_id, 'job_id': job_id, 'part_number': part,
                'output_sha256': hashlib.sha256(output).hexdigest(),
                'publication_event_sha256': event['event_sha256'], 'read_scan': read_scan})
    return output, filename
