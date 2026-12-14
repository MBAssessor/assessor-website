"""Explicit W10-owned text refresh and review through the existing OCR extractor."""
from copy import deepcopy
from pathlib import Path
from sqlalchemy import text
from app.domain.drafts.working_sources import digest,require
from app.domain.drafts.working_result import _context,target_sha
from app.domain.drafts import working_text_evidence as evidence
from app.domain.drafts import working_text_profile as profile


def _record(db,draft,order_id,client_id,record_id):
    from app.domain.preparation import saved_forms
    pointers=[p for p in saved_forms._ledger(draft)['items'] if p['record_id']==record_id]
    require(len(pointers)==1 and saved_forms._verified_origin_row(db,pointers[0],draft.id,client_id) is not None,
        'working_text_record_not_linked_to_working_version')
    lock=' FOR UPDATE OF r' if db.get_bind().dialect.name=='postgresql' else ''
    rows=db.execute(text('SELECT r.id,r.client_id,r.status,r.mrn,r.is_archived,d.id AS dataset_id,d.version_no,d.dataset_sha256,d.status AS dataset_status FROM record_links l JOIN records r ON r.id=l.record_id JOIN record_datasets d ON d.record_id=r.id WHERE l.order_id=:oid AND r.id=:rid AND d.version_no=(SELECT max(x.version_no) FROM record_datasets x WHERE x.record_id=r.id)'+lock),{'oid':order_id,'rid':record_id}).mappings().all()
    require(len(rows)==1,'working_text_record_link_invalid');row=rows[0]
    require(row['client_id']==client_id and row['status']=='draft' and row['mrn'] is None and not row['is_archived'] and row['dataset_status']=='draft','working_text_record_not_editable')
    return dict(record_id=row['id'],dataset_id=row['dataset_id'],version_no=row['version_no'],dataset_sha256=row['dataset_sha256'])

def _base_source(db,draft,document_id,client_id):
    from app.models.draft_document import DraftDocument
    from app.domain.document_register import preview
    from app.domain.drafts.working_sources import source_pair
    doc=db.get(DraftDocument,document_id)
    require(doc is not None and doc.draft_id==draft.id and (doc.filename or '').lower().endswith('.pdf'),'working_text_document_invalid')
    pair=source_pair(db,draft,doc,client_id);require(pair is not None,'working_text_working_source_required')
    review,job=preview._source(db,pair[0],pair[1],client_id,lock=True)
    return doc,job,review

def _source_context(db,draft,actor,client_id):
    from app.domain.document_register.preview import inspect_register_in_session
    from app.domain.document_register import reviews,goods,shipment
    source=inspect_register_in_session(db,draft_id=draft.id,actor_user_id=actor.id,lock_sources=True)
    registry=reviews._response(draft,reviews._ledger(draft,client_id),source)
    goods_state=goods._response(draft,goods._ledger(draft,client_id),registry,source)
    shipment_ledger=shipment._ledger(draft,client_id)
    return dict(source_fingerprint=source['source_fingerprint'],registry_revision=registry['revision'],goods_revision=goods_state['revision'],shipment_revision=shipment_ledger['revision'])

def _intent(payload):return digest(payload.model_dump(mode='json'))

def _write_audit(audit,db,event_type,actor,request,client_id,event,draft,link):
    audit.record(db,event_type,client_id,actor.id,request,dict(working_draft_id=draft.id,parent_draft_id=link.parent_draft_id,order_id=link.order_id,document_id=event['payload']['document_id'],request_id=event['request_id'],revision=event['revision'],receipt_sha256=event['receipt_sha256'],actor_organization_client_id=actor.client_id),commit=False)

def inspect(db,working_id,actor,record_id):
    draft,link,order,client=_context(db,working_id,actor)
    value=evidence.ledger(draft);context=_source_context(db,draft,actor,client)
    current_record=_record(db,draft,order.id,client,record_id)
    candidates=[]
    running=set(evidence.unresolved(value)['running'])
    pending_requests=[dict(request=deepcopy(e['payload']['request']),
        actor_user_id=e['actor_user_id'],retry_permitted=e['actor_user_id']==actor.id)
        for e in value['events'] if e['operation']=='started' and e['request_id'] in running]
    decided={e['payload']['target_request_id'] for e in value['events'] if e['operation']=='decision'}
    for event in value['events']:
        if event['operation']=='completed' and event['request_id'] not in decided:
            candidates.append(dict(request_id=event['request_id'],document_id=event['payload']['document_id'],receipt_sha256=event['receipt_sha256'],review=deepcopy(event['payload']['result']['review']),execution=deepcopy(event['payload']['execution'])))
    return dict(working_draft_id=draft.id,parent_draft_id=link.parent_draft_id,order_id=order.id,client_id=client,text_revision=value['revision'],current_by_document=value['current'],unresolved=evidence.unresolved(value),pending_requests=pending_requests,review_candidates=candidates,expected_working_data_sha256=digest(draft.extracted_data),expected_target_sha256=target_sha(link,order),record=current_record,source=context,profile_id=profile.PROFILE_ID,preparation_update_revision=__import__('app.domain.preparation.form_updates',fromlist=['ledger']).ledger(draft)['revision'],originals_mutable=False)

def reserve(db,working_id,actor,request,payload,audit):
    draft,link,order,client=_context(db,working_id,actor,lock=True)
    value=evidence.ledger(draft);intent=_intent(payload);old=evidence.operation(value,payload.request_id)
    if old:
        require(old[0]['operation']=='started' and old[0]['intent_sha256']==intent and old[0]['actor_user_id']==actor.id,'working_text_request_reused')
        audit.replay();return dict(replayed=True,status=old[-1]['operation'],request_id=str(payload.request_id),revision=value['revision'])
    require(not evidence.unresolved(value)['running'] and not evidence.unresolved(value)['review_required'],'working_text_previous_request_unresolved')
    require(value['revision']==payload.expected_text_revision and digest(draft.extracted_data)==payload.expected_working_data_sha256 and target_sha(link,order)==payload.expected_target_sha256,'working_text_working_or_target_changed')
    require(payload.profile_id==profile.PROFILE_ID and payload.reviewed_refresh is True,'working_text_review_required')
    evidence.reserve_capacity(draft,value)
    # Crucially before any original bytes or new ledger is persisted.
    actual_profile=profile.inspect_profile()
    record=_record(db,draft,order.id,client,payload.record_id)
    require(record['dataset_id']==payload.expected_dataset_id and record['dataset_sha256']==payload.expected_dataset_sha256,'working_text_dataset_changed')
    source=_source_context(db,draft,actor,client)
    require(source==dict(source_fingerprint=payload.expected_source_fingerprint,registry_revision=payload.expected_registry_revision,goods_revision=payload.expected_goods_revision,shipment_revision=payload.expected_shipment_revision),'working_text_source_changed')
    doc,job,review=_base_source(db,draft,payload.document_id,client)
    require(doc.sha256==payload.document_sha256,'working_text_original_changed')
    binding=dict(base_job_id=job.id,base_job_sha256=job.sha256,base_review_sha256=digest(review),document_sha256=doc.sha256,size_bytes=doc.size_bytes,parent_source_sha256=link.parent_source_sha256,order_target_sha256=target_sha(link,order),record=record,source=source)
    event=evidence.append_event(draft,value,'started',payload.request_id,intent,actor.id,client,dict(document_id=doc.id,document_sha256=doc.sha256,source_binding=binding,profile=actual_profile,request=payload.model_dump(mode='json')))
    _write_audit(audit,db,'preparation.working_text.started',actor,request,client,event,draft,link)
    return dict(replayed=False,status='started',request_id=str(payload.request_id),reservation_receipt_sha256=event['receipt_sha256'],expected_reserved_head_sha256=digest(draft.extracted_data))

def execution_input(db,working_id,actor,request_id,reserved_head):
    draft,link,order,client=_context(db,working_id,actor,lock=True);value=evidence.ledger(draft);events=evidence.operation(value,request_id)
    require(len(events)==1 and events[0]['operation']=='started' and events[0]['actor_user_id']==actor.id and digest(draft.extracted_data)==reserved_head,'working_text_reserved_head_changed')
    event=events[0];p=event['payload'];binding=p['source_binding']
    require(target_sha(link,order)==binding['order_target_sha256'] and _record(db,draft,order.id,client,binding['record']['record_id'])==binding['record'] and _source_context(db,draft,actor,client)==binding['source'],'working_text_execution_source_changed')
    profile.recheck(p['profile']);doc,job,review=_base_source(db,draft,p['document_id'],client)
    require(job.id==binding['base_job_id'] and job.sha256==binding['base_job_sha256'] and digest(review)==binding['base_review_sha256'],'working_text_original_evidence_changed')
    from app.services.document_pipeline import verified_bytes
    data=verified_bytes(job)
    root=Path(job.storage_path).parent/'artifacts'/'working-text'/str(draft.id)/str(request_id)
    # Validated original parent exists; only fresh owned artifacts descendants are created.
    require(not root.exists() and not root.is_symlink(),'working_text_artifact_namespace_exists')
    from app.domain.drafts.working_text_cache import ensure_directory
    ensure_directory(root)
    return dict(data=data,filename=doc.filename,mime=doc.mime_type,artifact_directory=root,profile=deepcopy(p['profile']),head_sha256=digest(draft.extracted_data),start_event=deepcopy(event))

def complete(db,working_id,actor,request,request_id,reserved_head,result,execution,audit):
    draft,link,order,client=_context(db,working_id,actor,lock=True);value=evidence.ledger(draft);events=evidence.operation(value,request_id)
    require(len(events)==1 and events[0]['operation']=='started' and events[0]['actor_user_id']==actor.id,'working_text_completion_request_invalid')
    start=events[0];p=start['payload'];binding=p['source_binding']
    require(digest(draft.extracted_data)==reserved_head and target_sha(link,order)==binding['order_target_sha256'] and _record(db,draft,order.id,client,binding['record']['record_id'])==binding['record'] and _source_context(db,draft,actor,client)==binding['source'],'working_text_result_source_changed')
    profile.recheck(p['profile']);doc,job,review=_base_source(db,draft,p['document_id'],client)
    require(job.id==binding['base_job_id'] and digest(review)==binding['base_review_sha256'],'working_text_result_original_changed')
    require(type(execution) is dict and execution.get('own_child_closed') is True and execution.get('ocr_options')==profile.options(p['profile']),'working_text_execution_proof_invalid')
    evidence.validate_result(result,doc.sha256)
    require(len(result['review']['pages'])==len(review['pages']),'working_text_page_bounds_changed')
    event=evidence.append_event(draft,value,'completed',request_id,start['intent_sha256'],actor.id,client,dict(document_id=doc.id,document_sha256=doc.sha256,result=deepcopy(result),execution=deepcopy(execution)))
    _write_audit(audit,db,'preparation.working_text.completed',actor,request,client,event,draft,link)
    return dict(status='review_required',request_id=str(request_id),receipt_sha256=event['receipt_sha256'],text_revision=event['revision'],current=False)

def decide(db,working_id,actor,request,payload,audit):
    draft,link,order,client=_context(db,working_id,actor,lock=True);value=evidence.ledger(draft);intent=_intent(payload);old=evidence.operation(value,payload.request_id)
    if old:
        require(len(old)==1 and old[0]['operation']=='decision' and old[0]['intent_sha256']==intent and old[0]['actor_user_id']==actor.id,'working_text_request_reused')
        audit.replay();return dict(replayed=True,decision=deepcopy(old[0]),text_revision=value['revision'])
    require(payload.reviewed_source is True and value['revision']==payload.expected_text_revision and digest(draft.extracted_data)==payload.expected_working_data_sha256 and target_sha(link,order)==payload.expected_target_sha256,'working_text_decision_source_changed')
    targets=evidence.operation(value,payload.target_request_id);event=next((e for e in targets if e['operation']=='completed'),None);start=next((e for e in targets if e['operation']=='started'),None)
    require(event is not None and start is not None and event['receipt_sha256']==payload.result_receipt_sha256 and not evidence.unresolved(value)['running'],'working_text_decision_result_changed')
    require(not any(e['operation']=='decision' and e['payload']['target_request_id']==str(payload.target_request_id) for e in value['events']),'working_text_result_already_reviewed')
    binding=start['payload']['source_binding'];doc,job,review=_base_source(db,draft,event['payload']['document_id'],client)
    require(doc.sha256==event['payload']['document_sha256'] and job.id==binding['base_job_id'] and digest(review)==binding['base_review_sha256'] and _record(db,draft,order.id,client,binding['record']['record_id'])==binding['record'],'working_text_decision_original_or_dataset_changed')
    p=dict(document_id=doc.id,target_request_id=str(payload.target_request_id),result_receipt_sha256=payload.result_receipt_sha256,accept=payload.accept,reason=payload.reason)
    decision=evidence.append_event(draft,value,'decision',payload.request_id,intent,actor.id,client,p)
    _write_audit(audit,db,'preparation.working_text.reviewed',actor,request,client,decision,draft,link)
    return dict(replayed=False,decision=decision,text_revision=decision['revision'],current_by_document=evidence.ledger(draft)['current'],source_revalidation_required=bool(payload.accept),originals_changed=False)


def cache_context(db,working_id,actor,request_id):
    draft,link,order,client=_context(db,working_id,actor,lock=True);value=evidence.ledger(draft)
    events=evidence.operation(value,request_id);start=next((e for e in events if e['operation']=='started'),None)
    require(start is not None and start['actor_user_id']==actor.id and start['client_id']==client,'working_text_cached_request_invalid')
    doc,job,review=_base_source(db,draft,start['payload']['document_id'],client)
    require(doc.sha256==start['payload']['document_sha256'] and job.id==start['payload']['source_binding']['base_job_id'] and digest(review)==start['payload']['source_binding']['base_review_sha256'],'working_text_cached_source_changed')
    root=Path(job.storage_path).parent/'artifacts'/'working-text'/str(draft.id)/str(request_id)
    return draft,link,client,start,root

def validate_cache(value,start,working_id):
    require(type(value) is dict and set(value)=={'schema','working_id','request_id','reservation_receipt_sha256','profile_sha256','reserved_head_sha256','result','execution'} and value['schema']=='WORKING_TEXT_RETURNED_RESULT_V1' and type(value['working_id']) is int and value['working_id']==working_id and value['request_id']==start['request_id'] and value['reservation_receipt_sha256']==start['receipt_sha256'] and value['profile_sha256']==digest(start['payload']['profile']),'working_text_cache_binding_invalid')
    require(type(value['reserved_head_sha256']) is str and len(value['reserved_head_sha256'])==64,'working_text_cache_head_invalid')
    proof=value['execution'];require(type(proof) is dict and proof.get('own_child_closed') is True and proof.get('pipe_cleanup_complete') is True and proof.get('ocr_options')==profile.options(start['payload']['profile']),'working_text_cache_worker_finish_unknown')
    return value

def capture(db,working_id,actor,request,request_id,cached,cache_sha,audit):
    draft,link,client,start,root=cache_context(db,working_id,actor,request_id);validate_cache(cached,start,working_id)
    require(type(cache_sha) is str and len(cache_sha)==64,'working_text_cache_hash_invalid')
    audit.record(db,'preparation.working_text.result_captured',client,actor.id,request,dict(working_draft_id=draft.id,parent_draft_id=link.parent_draft_id,order_id=link.order_id,document_id=start['payload']['document_id'],request_id=str(request_id),reservation_receipt_sha256=start['receipt_sha256'],cache_sha256=cache_sha,actor_organization_client_id=actor.client_id),commit=False)
    return dict(status='OWNED_RESULT_CACHE_CAPTURED',request_id=str(request_id),cache_sha256=cache_sha)

def captured(db,working_id,actor,request_id,cached,cache_sha):
    from sqlalchemy import cast,select
    from sqlalchemy.dialects.postgresql import JSONB
    from app.models.audit_log import AuditLog
    draft,link,client,start,root=cache_context(db,working_id,actor,request_id);validate_cache(cached,start,working_id)
    meta=cast(AuditLog.meta_json,JSONB)
    rows=list(db.scalars(select(AuditLog.id).where(AuditLog.event_type=='preparation.working_text.result_captured',AuditLog.client_id==client,AuditLog.user_id==actor.id,meta['working_draft_id'].astext==str(working_id),meta['request_id'].astext==str(request_id),meta['reservation_receipt_sha256'].astext==start['receipt_sha256'],meta['cache_sha256'].astext==cache_sha).limit(2)))
    require(len(rows)==1,'working_text_cache_capture_not_proven')
    return start

def fail(db,working_id,actor,request,request_id,execution,code,audit):
    draft,link,order,client=_context(db,working_id,actor,lock=True);value=evidence.ledger(draft);events=evidence.operation(value,request_id)
    require(len(events)==1 and events[0]['operation']=='started' and events[0]['actor_user_id']==actor.id,'working_text_failure_request_invalid')
    require(type(execution) is dict and execution.get('own_child_closed') is True and execution.get('pipe_cleanup_complete') is True,'working_text_failure_child_finish_unknown')
    require(code in {'working_text_worker_failed','working_text_result_unavailable','working_text_result_source_changed'},'working_text_failure_code_invalid')
    start=events[0];event=evidence.append_event(draft,value,'failed',request_id,start['intent_sha256'],actor.id,client,dict(document_id=start['payload']['document_id'],document_sha256=start['payload']['document_sha256'],failure_code=code,execution=evidence.closed_failure_execution(execution)))
    _write_audit(audit,db,'preparation.working_text.failed',actor,request,client,event,draft,link)
    return dict(status='failed',request_id=str(request_id),failure_code=code,receipt_sha256=event['receipt_sha256'],text_revision=event['revision'],current_unchanged=True)
