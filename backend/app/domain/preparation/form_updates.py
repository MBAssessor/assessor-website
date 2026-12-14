"""Current preparation pointer history; immutable initial-save proof stays separate.
No commit here: the Records writer finalizes dataset, pointer and audit together.
"""
from copy import deepcopy
from datetime import datetime,timezone
from uuid import UUID
import hashlib,json
from sqlalchemy import text
from app.domain.drafts.working_sources import digest,require

KEY='_preparation_form_updates_v1'
MAX_UPDATES=40
FIELDS={'revision','request_id','intent_sha256','record_id','dataset_id','dataset_version','dataset_sha256','previous_dataset_id','previous_dataset_sha256','initial_pointer_sha256','source','source_sha256','created_by','created_at','previous_receipt_sha256','receipt_sha256'}

def _ledger_checked(draft):
    data=draft.extracted_data
    require(type(data) is dict,'preparation_updates_invalid')
    value=data.get(KEY,{'version':1,'revision':0,'entries':[]})
    require(type(value) is dict and set(value)=={'version','revision','entries'} and type(value['version']) is int and value['version']==1 and type(value['revision']) is int and type(value['entries']) is list and len(value['entries'])<=MAX_UPDATES and value['revision']==len(value['entries']),'preparation_updates_invalid')
    previous=None;seen=set();heads={}
    for ordinal,event in enumerate(value['entries'],1):
        require(type(event) is dict and set(event)==FIELDS and type(event['revision']) is int and event['revision']==ordinal and event['previous_receipt_sha256']==previous,'preparation_updates_chain_invalid')
        require(type(event['request_id']) is str and str(UUID(event['request_id']))==event['request_id'] and event['request_id'] not in seen,'preparation_updates_request_invalid')
        seen.add(event['request_id'])
        for key in ('record_id','dataset_id','dataset_version','previous_dataset_id','created_by'):
            require(type(event[key]) is int and event[key]>0,'preparation_updates_identity_invalid')
        for key in ('dataset_sha256','previous_dataset_sha256','initial_pointer_sha256','intent_sha256','source_sha256','receipt_sha256'):
            require(type(event[key]) is str and len(event[key])==64 and all(c in '0123456789abcdef' for c in event[key]),'preparation_updates_hash_invalid')
        require(type(event['source']) is dict and digest(event['source'])==event['source_sha256'] and digest({k:v for k,v in event.items() if k!='receipt_sha256'})==event['receipt_sha256'],'preparation_updates_receipt_invalid')
        s=event['source']
        require(s.get('contract_version')=='1' and s.get('kind')=='preparation_form_source' and s.get('snapshot_scope')=='working_version_update' and s.get('profile_id')=='ex-ie515-3.10' and type(s.get('draft_id')) is int and s['draft_id']>0 and type(s.get('client_id')) is int and s['client_id']>0 and type(s.get('origin_record_id')) is int and s['origin_record_id']==event['record_id'] and type(s.get('origin_version_no')) is int and s['origin_version_no']==event['dataset_version'],'preparation_updates_source_invalid')
        for key in ('proposal_fingerprint','evidence_fingerprint','saved_declaration_sha256','catalog_sha256'):
            require(type(s.get(key)) is str and len(s[key])==64 and all(c in '0123456789abcdef' for c in s[key]),'preparation_updates_source_hash_invalid')
        parsed=datetime.fromisoformat(event['created_at']);require(parsed.tzinfo is not None,'preparation_updates_time_invalid')
        old=heads.get(event['record_id'])
        if old:require(event['previous_dataset_id']==old['dataset_id'] and event['previous_dataset_sha256']==old['dataset_sha256'] and event['dataset_version']>old['dataset_version'] and event['initial_pointer_sha256']==old['initial_pointer_sha256'],'preparation_updates_record_chain_invalid')
        heads[event['record_id']]=event;previous=event['receipt_sha256']
    return value

def ledger(draft):
    from app.domain.drafts.working_sources import WorkingVersionConflict
    try:return _ledger_checked(draft)
    except WorkingVersionConflict:raise
    except (ValueError,TypeError,KeyError,AttributeError) as error:
        raise WorkingVersionConflict('preparation_updates_invalid') from error

def current_pointer(db,draft,record_id,client_id):
    from app.domain.preparation import saved_forms
    pointers=[p for p in saved_forms._ledger(draft)['items'] if p['record_id']==record_id]
    require(len(pointers)==1,'preparation_updates_initial_pointer_missing')
    initial=pointers[0];value=ledger(draft)
    events=[e for e in value['entries'] if e['record_id']==record_id]
    if not events:
        require(saved_forms._verified_origin_row(db,initial,draft.id,client_id) is not None,
            'preparation_updates_origin_unavailable')
        return deepcopy(initial)
    event=events[-1]
    require(event['initial_pointer_sha256']==digest(initial),'preparation_updates_initial_pointer_changed')
    pointer={**deepcopy(initial),**{k:event['source'][k] for k in ('proposal_fingerprint','evidence_fingerprint','saved_declaration_sha256')},'_initial_pointer':deepcopy(initial),'_version_update':deepcopy(event)}
    verified_row(db,pointer,draft.id,client_id)
    return pointer

def verified_row(db,pointer,draft_id,client_id):
    from app.domain.preparation import saved_forms
    event=pointer.get('_version_update')
    if event is None:return saved_forms._verified_origin_row(db,pointer,draft_id,client_id)
    require(set(pointer)==set(saved_forms._ITEM_KEYS)|{'_initial_pointer','_version_update'},'preparation_updates_pointer_invalid')
    initial=pointer['_initial_pointer'];base=saved_forms._verified_origin_row(db,initial,draft_id,client_id)
    require(base is not None and event['initial_pointer_sha256']==digest(initial) and event['record_id']==pointer['record_id'],'preparation_updates_origin_unavailable')
    row=db.execute(text('SELECT id,version_no,status,dataset_json,dataset_sha256 FROM record_datasets WHERE record_id=:rid ORDER BY version_no DESC LIMIT 1'),{'rid':pointer['record_id']}).mappings().first()
    require(row is not None and row['id']==event['dataset_id'] and row['version_no']==event['dataset_version'] and row['dataset_sha256']==event['dataset_sha256'],'preparation_updates_latest_dataset_changed')
    from app.domain.document_register.shipment_context import _decode_dataset
    data=_decode_dataset(row['dataset_json'],row['dataset_sha256']);meta=data.get('metadata',{})
    descriptor=meta.get('working_preparation_update_v1')
    require(type(descriptor) is dict and descriptor==descriptor_for(event,draft_id,client_id) and meta.get('preparation_source_v1')==event['source'],'preparation_updates_dataset_provenance_invalid')
    require(event['source'].get('draft_id')==draft_id and event['source'].get('client_id')==client_id and digest(meta.get('declaration_template'))==event['source'].get('saved_declaration_sha256'),'preparation_updates_saved_tree_changed')
    return {**base,'latest_dataset_id':row['id'],'latest_version_no':row['version_no'],'latest_dataset_status':row['status']}

def descriptor_for(event,draft_id,client_id):
    return dict(version=1,draft_id=draft_id,client_id=client_id,record_id=event['record_id'],request_id=event['request_id'],intent_sha256=event['intent_sha256'],previous_dataset_id=event['previous_dataset_id'],previous_dataset_sha256=event['previous_dataset_sha256'],initial_pointer_sha256=event['initial_pointer_sha256'],source_sha256=event['source_sha256'])

def append(db,draft,actor,request_id,intent,initial,row,dataset_id,dataset_sha,source):
    value=ledger(draft);require(len(value['entries'])<MAX_UPDATES and not any(e['request_id']==str(request_id) for e in value['entries']),'preparation_updates_limit_or_duplicate')
    event=dict(revision=value['revision']+1,request_id=str(request_id),intent_sha256=intent,record_id=initial['record_id'],dataset_id=dataset_id,dataset_version=row['version_no']+1,dataset_sha256=dataset_sha,previous_dataset_id=row['id'],previous_dataset_sha256=row['dataset_sha256'],initial_pointer_sha256=digest(initial),source=deepcopy(source),source_sha256=digest(source),created_by=actor.id,created_at=datetime.now(timezone.utc).isoformat(),previous_receipt_sha256=value['entries'][-1]['receipt_sha256'] if value['entries'] else None)
    event['receipt_sha256']=digest(event)
    draft.extracted_data={**draft.extracted_data,KEY:{'version':1,'revision':event['revision'],'entries':[*value['entries'],event]}}
    ledger(draft);db.flush();return event


def prepare(db,actor,record_id,payload):
    from app.domain.drafts.working_result import _context,target_sha
    from app.domain.preparation import saved_forms
    draft,link,order,client=_context(db,payload.preparation_source.draft_id,actor,lock=True)
    require(payload.request_id is not None,'preparation_update_request_required')
    intent=digest(payload.model_dump(mode='json'));value=ledger(draft)
    old=next((e for e in value['entries'] if e['request_id']==str(payload.request_id)),None)
    if old:
        require(old['intent_sha256']==intent and old['created_by']==actor.id and old['record_id']==record_id,'preparation_update_request_reused')
        pointer=current_pointer(db,draft,record_id,client)
        require(pointer.get('_version_update',{}).get('receipt_sha256')==old['receipt_sha256'],'preparation_update_replay_superseded')
        return dict(replayed=True,draft=draft,client_id=client,event=old)
    require(type(payload.expected_preparation_revision) is int and value['revision']==payload.expected_preparation_revision and digest(draft.extracted_data)==payload.expected_working_data_sha256 and target_sha(link,order)==payload.expected_order_target_sha256,'preparation_update_working_or_target_changed')
    from app.domain.drafts.working_text_evidence import ledger as text_ledger,unresolved
    pending=unresolved(text_ledger(draft));require(not pending['running'] and not pending['review_required'],'preparation_update_text_review_pending')
    pointers=[p for p in saved_forms._ledger(draft)['items'] if p['record_id']==record_id]
    require(len(pointers)==1,'preparation_update_record_not_linked')
    current_pointer(db,draft,record_id,client)
    links=db.execute(text('SELECT l.order_id,r.client_id FROM record_links l JOIN records r ON r.id=l.record_id WHERE l.record_id=:rid'),{'rid':record_id}).mappings().all()
    require(len(links)==1 and links[0]['order_id']==order.id and links[0]['client_id']==client,'preparation_update_order_link_changed')
    return dict(replayed=False,draft=draft,client_id=client,initial=deepcopy(pointers[0]),intent=intent,link=link,order=order)
