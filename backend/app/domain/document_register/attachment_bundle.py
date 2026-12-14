"""Audited technical recipe linking review copies to one saved declaration version.

No declaration mutation, freeze, final approval, file deletion or transport.
"""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import base64
from uuid import uuid4

from pydantic import Field, StrictInt, StrictStr, field_validator
from sqlalchemy import text
from app.domain.document_register.contracts import StrictContract, _uuid
from app.domain.document_register import attachment_binding as binding, attachment_jobs as jobs
from app.domain.document_register import attachment_selection as selection
from app.domain.declarations import attachment_packager as packages, attachment_parts
from app.services.record_xml_artifacts import load_bytes
from app.services.ie515_attachment_package_check import check_attachment_package, MAX_ATTACHMENTS, MAX_ATTACHMENT_BYTES, PDF_MIME_TYPE, MIME_CODELIST

KEY = '_document_attachment_bundles_v1'
SCOPE = 'saved_declaration_attachment_preparation_recipe'
MAX_ITEMS = 10
POLICY = 'canonical_imdas_attachment_bundle_v2'


class PrepareIn(StrictContract):
    request_id: StrictStr
    record_id: StrictInt = Field(gt=0)
    expected_dataset_id: StrictInt = Field(gt=0)
    expected_binding_fingerprint: StrictStr = Field(pattern=r'^[0-9a-f]{64}$', max_length=64)
    _id = field_validator('request_id')(_uuid)


def _fail(code):
    raise packages.DeclarationAttachmentConflictError(code)


def _ledger(draft):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'items': []}))
    if (not isinstance(ledger, dict) or set(ledger) != {'version', 'items'} or type(ledger['version']) is not int
            or ledger['version'] != 1 or not isinstance(ledger['items'], list) or len(ledger['items']) > MAX_ITEMS):
        _fail('attachment_bundle_ledger_invalid')
    seen = set()
    for item in ledger['items']:
        if not isinstance(item, dict) or set(item) != {'request_id','intent_sha256','binding_fingerprint','manifest','receipt_sha256'}:
            _fail('attachment_bundle_ledger_invalid')
        body = {k:v for k,v in item.items() if k != 'receipt_sha256'}
        try:
            _uuid(item['request_id'])
            valid = (item['request_id'] not in seen and packages._digest(body) == item['receipt_sha256']
                     and item['manifest']['scope'] == SCOPE and item['manifest']['approved'] is False
                     and item['manifest']['can_send'] is False and item['manifest']['draft_id'] == draft.id)
        except (ValueError, TypeError, KeyError):
            valid = False
        if not valid:
            _fail('attachment_bundle_ledger_invalid')
        seen.add(item['request_id'])
    return ledger


def _context(db, draft_id, actor_id, record_id, *, lock_context=True):
    draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=lock_context)
    # Form saves use this same row lock: no new version may race the final CAS.
    suffix = ' FOR UPDATE' if lock_context else ''
    record = db.execute(text('SELECT id FROM records WHERE id=:rid AND client_id=:cid'+suffix),
                        {'rid':record_id,'cid':client_id}).scalar_one_or_none()
    if record is None:
        raise packages.DeclarationAttachmentAccessError('attachment_bundle_record_not_owned')
    observed = binding._observe(db, draft, docs, client_id, actor_id, record_id,
                                allow_compatible_history=not lock_context, lock_context=lock_context)
    fingerprint = packages._digest({'contract_version':1, 'draft_id':draft_id, 'client_id':client_id,'observed':observed})
    _, plan = packages._plan(draft, docs)
    return draft, docs, client_id, observed, fingerprint, plan


def _response(item, fingerprint, *, replayed=False, changed=False):
    return {'contract_version':1, 'scope':SCOPE, 'manifest':deepcopy(item['manifest']),
            'receipt_sha256':item['receipt_sha256'], 'current':item['binding_fingerprint'] == fingerprint and item['manifest'].get('policy') == POLICY,
            'replayed':replayed, 'changed':changed, 'bytes_reverified_now':False,
            'final_binding_persisted':False, 'approved':False, 'ready_for_submission':False, 'can_send':False}


def inspect_bundle(draft_id, actor_id, record_id):
    # GET observes twice without taking the preparation writer's row locks.
    with binding.preview.readonly_session(draft_id, actor_id) as db:
        draft, _, client_id, observed, fingerprint, _ = _context(db,draft_id,actor_id,record_id,lock_context=False)
        db.expire_all()
        draft, _, owner, fresh, fresh_fp, _ = _context(db,draft_id,actor_id,record_id,lock_context=False)
        if owner != client_id or fresh != observed or fresh_fp != fingerprint:
            _fail('attachment_bundle_context_stale')
        items = [i for i in _ledger(draft)['items'] if i['manifest']['record_id'] == record_id]
        if not items:
            return {'contract_version':1,'scope':SCOPE,'manifest':None,'current':False,'can_send':False,'approved':False,'ready_for_submission':False}
        return _response(items[-1], fingerprint)


def _parts(plan, observed):
    """Match exact reviewed source intervals, retaining one entry per physical part."""
    entries, by_key = [], {}
    def rank(pair):
        _, ref = pair
        logical = ref.logical_type.upper()
        if logical in {'PACKING','PACKING_LIST'}:
            return 2
        if logical in {'INV','INVOICE','PROFORMA','PROFORMA_INVOICE'}:
            return 1
        if ref.kind == 'transport':
            return 0
        return 3
    ordered = sorted(enumerate(packages.submission_references(plan), 1), key=rank)
    for index, ref in ordered:
        if ref.kind == 'additional' or not ref.files:
            _fail('attachment_bundle_reference_mapping_required')
        for file in ref.files:
            matches = [j for j in observed['copies'] if j['document_id'] == file.document_id and j['pages'] == file.pages
                       and j['source_current'] is True and j['state'] == 'needs_review'
                       and j['copy_profile'] == attachment_parts.PROFILE]
            if len(matches) != 1 or not matches[0]['parts']:
                _fail('attachment_bundle_current_parts_required')
            job = matches[0]
            if [p for part in job['parts'] for p in part['pages']] != file.pages:
                _fail('attachment_bundle_part_coverage_invalid')
            for ordinal, part in enumerate(job['parts'], 1):
                if part['part_number'] != ordinal or part['part_count'] != len(job['parts']):
                    _fail('attachment_bundle_part_coverage_invalid')
                key = (job['job_id'], ordinal)
                if key in by_key:
                    by_key[key]['reference_indices'].append(index)
                    continue
                entry = {'job_id':job['job_id'],'document_id':file.document_id,'source_sha256':job['source_sha256'],
                         'part_number':ordinal,'part_count':part['part_count'],'pages':part['pages'],
                         'sha256':part['sha256'],'size':part['size'],'reference_indices':[index],
                         'name':f'attachment-{len(entries)+1:02d}-part-{ordinal}.pdf'}
                entries.append(entry); by_key[key] = entry
    if not 1 <= len(entries) <= MAX_ATTACHMENTS:
        _fail('attachment_bundle_attachment_limit')
    return entries


def _assemble(xml, plan, entries, read_part):
    from lxml import etree
    root = etree.fromstring(xml,etree.XMLParser(resolve_entities=False,no_network=True,load_dtd=False,huge_tree=False))
    if root.findall('Attachment'):
        _fail('attachment_bundle_base_already_packaged')
    actual = Counter((kind, n.findtext('type'), n.findtext('referenceNumber'))
                     for kind,tag in [('supporting','SupportingDocument'),('transport','TransportDocument')]
                     for n in root.findall('.//'+tag))
    for ref in packages.submission_references(plan):
        if actual[(ref.kind,ref.code,ref.number)] != 1:
            _fail('attachment_bundle_declaration_reference_mismatch')
    for index, entry in enumerate(entries, 1):
        data = read_part(entry)
        if (not isinstance(data,bytes) or not 0 < len(data) <= MAX_ATTACHMENT_BYTES
                or len(data) != entry['size'] or sha256(data).hexdigest() != entry['sha256']):
            _fail('attachment_bundle_copy_bytes_changed')
        node = etree.SubElement(root,'Attachment')
        for tag,value in [('sequenceNumber',str(index)),('content',base64.b64encode(data).decode('ascii')),
                          ('mimeType',PDF_MIME_TYPE),('name',entry['name'])]:
            etree.SubElement(node,tag).text=value
    encoded = etree.tostring(root,encoding='UTF-8',xml_declaration=True)
    check = check_attachment_package(encoded)
    if not check['valid']:
        _fail('attachment_bundle_package_XSD_or_limits_failed')
    return encoded, check


def prepare_bundle(draft_id, actor_id, payload):
    request = PrepareIn.model_validate(payload).model_dump(mode='json')
    with packages.SessionLocal() as db:
        draft, _, client_id, observed, fingerprint, plan = _context(db,draft_id,actor_id,request['record_id'])
        intent = packages._digest({'draft_id':draft_id,'client_id':client_id,'actor_id':actor_id,'request':request})
        ledger = _ledger(draft)
        prior = next((i for i in ledger['items'] if i['request_id'] == request['request_id']),None)
        if prior:
            if prior['intent_sha256'] != intent:
                _fail('attachment_bundle_request_reused')
            return _response(prior,fingerprint,replayed=True)
        if fingerprint != request['expected_binding_fingerprint'] or observed['record']['latest_dataset_id'] != request['expected_dataset_id']:
            _fail('attachment_bundle_context_stale')
        record = observed['record']
        if (record['archived'] or record['mrn'] or record['status'] != 'draft' or not observed['source_current']
                or not observed['policy']['current'] or not observed['xml']['metadata_current'] or not observed['xml']['xsd_valid']):
            _fail('attachment_bundle_context_not_ready')
        if len(ledger['items']) >= MAX_ITEMS:
            _fail('attachment_bundle_history_limit')
        prior = next((i for i in ledger['items'] if i['binding_fingerprint'] == fingerprint and i['manifest'].get('policy') == POLICY),None)
        if prior:
            return _response(prior,fingerprint,replayed=True)
        entries = _parts(plan,observed)
        xml, _, _ = load_bytes(db,request['record_id'],request['expected_dataset_id'],client_id,
                               require_current=True,allow_staff_scope=True)
        if sha256(xml).hexdigest() != observed['xml']['xml_sha256']:
            _fail('attachment_bundle_saved_XML_changed')
    # Existing copy reader checks all part hashes, original freshness, RBAC and real AV.
    def read(entry):
        data,_ = jobs.read_copy(draft_id,actor_id,entry['job_id'],entry['part_number'])
        return data
    encoded, check = _assemble(xml,plan,entries,read)
    selected = selection.inspect_selection(draft_id,actor_id)
    if (selected['source_fingerprint'] != observed['source_fingerprint']
            or selected['registry_revision'] != observed['registry_revision']
            or selected['policy']['plan_fingerprint'] != observed['policy']['plan_fingerprint']):
        _fail('attachment_bundle_context_stale')
    manifest = {'scope':SCOPE,'policy':POLICY,'bundle_id':str(uuid4()),'state':'prepared_review','draft_id':draft_id,
                'client_id':client_id,'record_id':request['record_id'],'dataset_id':request['expected_dataset_id'],
                'dataset_sha256':record['dataset_sha256'],'version_no':record['latest_version_no'],'lrn':record['lrn'],
                'base_XML_sha256':sha256(xml).hexdigest(),'binding_fingerprint':fingerprint,
                'source_fingerprint':observed['source_fingerprint'],'registry_revision':observed['registry_revision'],
                'registry_sha256':observed['registry_sha256'],'plan_fingerprint':observed['policy']['plan_fingerprint'],
                'attachment_mime':PDF_MIME_TYPE,'mime_codelist':MIME_CODELIST,
                'numbering_policy':packages.attachment_numbering.POLICY,
                'numbering':packages.attachment_numbering.numbering_map(plan),'parts':entries,
                'reference_count':len(plan.references),'part_count':len(entries),'XML_size':len(encoded),
                'XML_sha256':sha256(encoded).hexdigest(),'schema_sha256':check['schema_sha256'],
                'XSD_valid':True,'bytes_verified_at_preparation':True,
                'unknown_documents':[{'logical_id':r['logical_id'],'document_id':r['document_id'],'pages':r['pages'],'reason':r['reason']}
                                     for r in selected['documents'] if r['proposed']=='unknown'],
                'TODO':['official_rules_and_provider_requirements','final_frozen_binding','human_final_approval'],
                'created_at':datetime.now(timezone.utc).isoformat(),'created_by':actor_id,
                'approved':False,'can_send':False}
    item = {'request_id':request['request_id'],'intent_sha256':intent,'binding_fingerprint':fingerprint,'manifest':manifest}
    item['receipt_sha256'] = packages._digest(item)
    with packages.SessionLocal() as db:
        draft, _, fresh_client, fresh, fresh_fp, _ = _context(db,draft_id,actor_id,request['record_id'])
        if fresh_client != client_id or fresh_fp != fingerprint:
            _fail('attachment_bundle_context_stale')
        ledger = _ledger(draft)
        if len(ledger['items']) >= MAX_ITEMS:
            _fail('attachment_bundle_history_limit')
        prior = next((i for i in ledger['items'] if i['request_id'] == request['request_id']),None)
        if prior:
            if prior['intent_sha256'] != intent:
                _fail('attachment_bundle_request_reused')
            return _response(prior,fresh_fp,replayed=True)
        prior = next((i for i in ledger['items'] if i['binding_fingerprint'] == fingerprint and i['manifest'].get('policy') == POLICY),None)
        if prior:
            return _response(prior,fresh_fp,replayed=True)
        current_jobs = {j['job_id']:j for j in jobs._load(draft)['jobs']}
        # Final short locked byte check closes changes during sequential AV reads.
        for entry in entries:
            jobs._read_output(current_jobs[entry['job_id']],{'size':entry['size'],'sha256':entry['sha256']},part=entry['part_number'])
        ledger['items'].append(item)
        if len(packages._json(ledger).encode()) > 1_000_000:
            _fail('attachment_bundle_history_limit')
        draft.extracted_data = {**draft.extracted_data,KEY:ledger}
        packages.log_event_system(db,'document_attachment_bundle_prepared',user_id=actor_id,client_id=client_id,
                                  meta_dict={'draft_id':draft_id,'record_id':request['record_id'],
                                             'dataset_id':request['expected_dataset_id'],'receipt_sha256':item['receipt_sha256'],
                                             'XML_sha256':manifest['XML_sha256'],'part_count':len(entries)})
        return _response(item,fingerprint,changed=True)
