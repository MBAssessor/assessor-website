"""One explicit current working-text revision; immutable original/job data stay separate."""
from copy import deepcopy
from datetime import datetime,timezone
from uuid import UUID
from app.domain.drafts.working_sources import WorkingVersionConflict,digest,require

KEY='_working_text_evidence_v1'
MAX_EVENTS=48
MAX_STORAGE_BYTES=6_000_000
MAX_RESULT_BYTES=2_000_000
MAX_EXECUTION_BYTES=16_384
MAX_STARTED_EVENT_BYTES=32_768
MAX_TERMINAL_EVENT_BYTES=2_040_000
MAX_REVIEW_EVENT_BYTES=16_384
MAX_FAILED_EVENT_BYTES=8_192
class WorkingTextEvidenceConflict(WorkingVersionConflict):pass

def need(value,code):
    if not value:raise WorkingTextEvidenceConflict(code)

def _uuid(value):
    try:return type(value) is str and str(UUID(value))==value
    except (ValueError,AttributeError,TypeError):return False

def _hash(value):return type(value) is str and len(value)==64 and all(c in '0123456789abcdef' for c in value)

def fits(value,limit):
    import json
    count=0
    # Preserve the original storage-limit serialization (including separators).
    for part in json.JSONEncoder(sort_keys=True,ensure_ascii=True,allow_nan=False).iterencode(value):
        count+=len(part)
        if count>limit:return False
    return True

def reserve_capacity(draft,value):
    # A successful operation needs started + completed + explicit review.
    # A failed one still has a reserved, small audited terminal slot.
    need(value['revision']<=MAX_EVENTS-3,'working_text_history_capacity_required')
    need(fits(draft.extracted_data,MAX_STORAGE_BYTES-MAX_STARTED_EVENT_BYTES-MAX_TERMINAL_EVENT_BYTES-MAX_REVIEW_EVENT_BYTES),'working_text_storage_capacity_required')

def closed_failure_execution(execution):
    need(type(execution) is dict and execution.get('own_child_closed') is True and execution.get('pipe_cleanup_complete') is True,'working_text_failure_child_finish_unknown')
    result=dict(schema='WORKING_TEXT_CLOSED_FAILURE_V1',own_child_closed=True,pipe_cleanup_complete=True,
        started=execution.get('started') is True,creation_attempted=execution.get('creation_attempted') is True)
    for key,minimum,maximum in [('pid',1,2**31-1),('returncode',-2**31,2**31-1),('stdout_bytes',0,2_000_001),('stdin_bytes',0,35*1024*1024)]:
        v=execution.get(key)
        if type(v) is int and minimum<=v<=maximum:result[key]=v
    return result

def _ledger_structural(draft):
    payload=draft.extracted_data
    need(type(payload) is dict,'working_text_payload_invalid')
    if KEY not in payload:return {'schema':1,'revision':0,'events':[],'current':{}}
    value=payload[KEY]
    need(type(value) is dict and set(value)=={'schema','revision','events','current'} and type(value['schema']) is int and value['schema']==1 and type(value['revision']) is int and type(value['events']) is list and value['revision']==len(value['events'])<=MAX_EVENTS and type(value['current']) is dict,'working_text_ledger_invalid')
    previous=None;starts={};completed={};decisions={};current={}
    for n,event in enumerate(value['events'],1):
        need(type(event) is dict and set(event)=={'revision','operation','request_id','intent_sha256','actor_user_id','client_id','recorded_at','payload','previous_receipt_sha256','receipt_sha256'} and type(event['revision']) is int and event['revision']==n and event['operation'] in {'started','completed','failed','decision'} and _uuid(event['request_id']) and _hash(event['intent_sha256']) and type(event['actor_user_id']) is int and event['actor_user_id']>0 and type(event['client_id']) is int and event['client_id']>0 and type(event['recorded_at']) is str and type(event['payload']) is dict and event['previous_receipt_sha256']==previous and _hash(event['receipt_sha256']) and event['receipt_sha256']==digest({k:v for k,v in event.items() if k!='receipt_sha256'}),'working_text_receipt_invalid')
        try:stamp=datetime.fromisoformat(event['recorded_at']);need(stamp.tzinfo is not None,'working_text_receipt_time_invalid')
        except (TypeError,ValueError):raise WorkingTextEvidenceConflict('working_text_receipt_time_invalid') from None
        p=event['payload'];key=event['request_id']
        if event['operation']=='started':
            need(key not in starts and key not in decisions and type(p.get('document_id')) is int and p['document_id']>0 and _hash(p.get('document_sha256')) and type(p.get('source_binding')) is dict and type(p.get('profile')) is dict,'working_text_start_invalid')
            need(type(p.get('request')) is dict and p['request'].get('request_id')==key and p['request'].get('document_id')==p['document_id'] and digest(p['request'])==event['intent_sha256'],'working_text_saved_request_invalid')
            starts[key]=event
        elif event['operation'] in {'completed','failed'}:
            need(key in starts and key not in completed and starts[key]['intent_sha256']==event['intent_sha256'] and starts[key]['actor_user_id']==event['actor_user_id'] and starts[key]['client_id']==event['client_id'],'working_text_completion_invalid')
            need(p.get('document_id')==starts[key]['payload']['document_id'] and p.get('document_sha256')==starts[key]['payload']['document_sha256'],'working_text_completion_source_mismatch')
            if event['operation']=='completed':
                need(type(p.get('result')) is dict and type(p['result'].get('text')) is str and type(p['result'].get('review')) is dict and type(p.get('execution')) is dict and p['execution'].get('own_child_closed') is True,'working_text_result_invalid')
                validate_result(p['result'],p['document_sha256'])
            else:
                need(p.get('failure_code') in {'working_text_worker_failed','working_text_result_unavailable','working_text_result_source_changed'} and type(p.get('execution')) is dict and p['execution'].get('own_child_closed') is True and p['execution'].get('pipe_cleanup_complete') is True,'working_text_failure_finish_unproven')
            completed[key]=event
        else:
            target=p.get('target_request_id');need(key not in decisions and key not in starts and target in completed and completed[target]['operation']=='completed' and type(p.get('accept')) is bool and _hash(p.get('result_receipt_sha256')) and p['result_receipt_sha256']==completed[target]['receipt_sha256'] and target not in decisions.values(),'working_text_decision_invalid')
            need(type(p.get('document_id')) is int and p['document_id']==completed[target]['payload']['document_id'] and type(p.get('reason')) is str and 3<=len(p['reason'])<=1000,'working_text_decision_source_invalid')
            decisions[key]=target
            if p['accept']:current[str(completed[target]['payload']['document_id'])]=target
        previous=event['receipt_sha256']
    need(current==value['current'] and len(digest(value))==64,'working_text_current_pointer_invalid')
    return deepcopy(value)

def ledger(draft):
    try:return _ledger_structural(draft)
    except (ValueError,KeyError,TypeError,AttributeError) as error:
        if isinstance(error,WorkingTextEvidenceConflict):raise
        raise WorkingTextEvidenceConflict('working_text_ledger_invalid') from error

def validate_result(result,source_sha256):
    need(type(result) is dict and type(result.get('text')) is str and type(result.get('review')) is dict,'working_text_result_invalid')
    need(fits(result,MAX_RESULT_BYTES),'working_text_result_budget')
    from app.domain.drafts.text_extract import validate_ocr_review
    try:return validate_ocr_review(result['review'],source_sha256=source_sha256,trusted_text=result['text'])
    except (ValueError,TypeError,KeyError) as error:
        raise WorkingTextEvidenceConflict('working_text_review_invalid') from error

def append_event(draft,value,operation,request_id,intent,actor_id,client_id,payload):
    need(type(value) is dict and value['revision']<MAX_EVENTS,'working_text_history_budget')
    if operation=='started':reserve_capacity(draft,value)
    if operation=='completed':
        validate_result(payload['result'],payload['document_sha256'])
        need(fits(payload['execution'],MAX_EXECUTION_BYTES),'working_text_execution_budget')
    event=dict(revision=value['revision']+1,operation=operation,request_id=str(request_id),intent_sha256=intent,actor_user_id=actor_id,client_id=client_id,recorded_at=datetime.now(timezone.utc).isoformat(),payload=deepcopy(payload),previous_receipt_sha256=value['events'][-1]['receipt_sha256'] if value['events'] else None)
    event['receipt_sha256']=digest(event);value=deepcopy(value);value['events'].append(event);value['revision']+=1
    event_limit={'started':MAX_STARTED_EVENT_BYTES,'completed':MAX_TERMINAL_EVENT_BYTES,
        'failed':MAX_FAILED_EVENT_BYTES,'decision':MAX_REVIEW_EVENT_BYTES}[operation]
    need(fits(event,event_limit),'working_text_terminal_capacity_changed')
    if operation=='decision' and payload['accept']:
        completion=next(e for e in value['events'] if e['operation']=='completed' and e['request_id']==payload['target_request_id'])
        value['current'][str(completion['payload']['document_id'])]=payload['target_request_id']
    data=deepcopy(draft.extracted_data);data[KEY]=value
    reserved=MAX_TERMINAL_EVENT_BYTES+MAX_REVIEW_EVENT_BYTES if operation=='started' else MAX_REVIEW_EVENT_BYTES if operation=='completed' else 0
    need(fits(data,MAX_STORAGE_BYTES-reserved),'working_text_terminal_capacity_changed')
    draft.extracted_data=data
    ledger(draft) # validate complete new state before response or audit commit
    return deepcopy(event)

def operation(value,request_id):
    key=str(request_id);return [e for e in value['events'] if e['request_id']==key]

def unresolved(value):
    starts={e['request_id'] for e in value['events'] if e['operation']=='started'}
    ends={e['request_id'] for e in value['events'] if e['operation'] in {'completed','failed'}}
    decisions={e['payload']['target_request_id'] for e in value['events'] if e['operation']=='decision'}
    completed={e['request_id'] for e in value['events'] if e['operation']=='completed'}
    return dict(running=sorted(starts-ends),review_required=sorted(completed-decisions))

class EffectiveWorkingSource:
    """Read-only effective evidence context, NOT an ORM DocumentIngest replacement.

    Byte/AV identity remains the validated base_job. The explicit origin and
    extraction belong to the accepted working revision; no base field is assigned.
    """
    def __init__(self,base_job,event):
        self.base_job=base_job
        self.extraction=deepcopy(event['payload']['result'])
        self.evidence_origin=dict(kind='working_current_text',revision=event['revision'],request_id=event['request_id'],receipt_sha256=event['receipt_sha256'],base_ingest_id=base_job.id)
    def __getattr__(self,name):return getattr(self.base_job,name)

def effective_source(draft,doc,base_review,base_job):
    value=ledger(draft);pointer=value['current'].get(str(doc.id))
    if pointer is None:return base_review,base_job
    events=operation(value,pointer);start=next((e for e in events if e['operation']=='started'),None);event=next((e for e in events if e['operation']=='completed'),None)
    need(start is not None and event is not None and event['payload']['document_id']==doc.id and event['payload']['document_sha256']==doc.sha256 and start['payload']['source_binding'].get('base_job_id')==base_job.id and start['payload']['source_binding'].get('base_job_sha256')==base_job.sha256 and start['payload']['source_binding'].get('base_review_sha256')==digest(base_review),'working_text_current_source_changed')
    result=event['payload']['result']
    review=validate_result(result,doc.sha256)
    return review,EffectiveWorkingSource(base_job,event)

def document_fields(draft,doc,base_review,base_job):
    review,source=effective_source(draft,doc,base_review,base_job)
    if source is base_job:return None
    fields=deepcopy(doc.extracted_fields or {})
    fields['_historical_source_warnings']=deepcopy(fields.get('_warnings',[]))
    fields['_historical_source']=deepcopy(fields.get('_source',{}))
    current=source.extraction
    fields['_warnings']=deepcopy(current.get('warnings',[]))
    fields['_source']={'ingest_id':base_job.id,'sha256':doc.sha256,'method':current.get('method'),'locations':deepcopy(current.get('locations',[])),'requires_review':True,'normalized_artifact':deepcopy(current.get('normalized_artifact')),'review':deepcopy(review),'working_text_evidence':deepcopy(source.evidence_origin)}
    return fields
