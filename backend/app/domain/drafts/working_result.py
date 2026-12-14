"""Explicit versioned publication of existing module results to the SAME Order.

Canonical declaration fields stay in Records/dataset, not flattened into the
unrelated legacy OrderDraftField store. This table retains selected references,
checked display snapshot and immutable publication receipts for Order readback.
"""
from copy import deepcopy
from datetime import datetime,timezone
from sqlalchemy import select,text
from app.core.client_resource_access import require_draft_resource,can_access_client,ResourceOwnershipError
from app.models.order import Order
from app.models.order_draft import OrderDraft
from app.models.preparation_working_version import PreparationWorkingVersion
from app.models.order_status_event import OrderStatusEvent
from app.domain.drafts.working_sources import require,positive,digest,lineage_snapshot
from app.services.audit import log_event

def _context(db,working_id,actor,*,lock=False):
    query=select(OrderDraft).where(OrderDraft.id==working_id)
    if lock:query=query.with_for_update().execution_options(populate_existing=True)
    draft=db.scalar(query);require(draft is not None,'working_version_not_found')
    client_id=require_draft_resource(db,draft,actor)
    link=db.get(PreparationWorkingVersion,working_id)
    require(link is not None and link.state=='active' and draft.status=='draft'
        and link.client_id==client_id and link.order_id==draft.order_id,'working_result_context_invalid')
    order_query=select(Order).where(Order.id==link.order_id)
    if lock:order_query=order_query.with_for_update().execution_options(populate_existing=True)
    order=db.scalar(order_query)
    require(order is not None and order.client_id==client_id,'working_result_order_owner_mismatch')
    lineage_snapshot(db,draft,client_id)
    return draft,link,order,client_id

def order_sha(order):
    return digest(dict(order_id=order.id,client_id=order.client_id,order_no=order.order_no,
        title=order.title,status=order.status))

def target_sha(link,order):
    return digest(dict(order_sha256=order_sha(order),result_revision=link.result_revision,published_result=link.published_result))

def validated_history(link):
    history=deepcopy(link.published_result or {'version':1,'entries':[]})
    require(type(history) is dict and set(history)=={'version','entries'} and type(history['version']) is int and history['version']==1
        and type(history['entries']) is list and type(link.result_revision) is int
        and len(history['entries'])==link.result_revision and 0<=link.result_revision<=20,'working_result_history_invalid')
    previous=None;seen=set()
    for revision,entry in enumerate(history['entries'],1):
        require(type(entry) is dict and set(entry)=={'revision','request_id','intent_sha256','actor_user_id',
            'actor_organization_client_id','target_client_id','recorded_at','result','previous_receipt_sha256','receipt_sha256'},'working_result_history_invalid')
        require(type(entry['revision']) is int and entry['revision']==revision and entry['request_id'] not in seen
            and positive(entry['actor_user_id']) and positive(entry['actor_organization_client_id'])
            and type(entry['target_client_id']) is int and entry['target_client_id']==link.client_id
            and entry['previous_receipt_sha256']==previous
            and entry['receipt_sha256']==digest({k:v for k,v in entry.items() if k!='receipt_sha256'}),'working_result_receipt_invalid')
        result=entry['result']
        require(type(result) is dict and result['order_id']==link.order_id and result['client_id']==link.client_id
            and result['working_draft_id']==link.working_draft_id and result['parent_draft_id']==link.parent_draft_id,'working_result_owner_mismatch')
        previous=entry['receipt_sha256'];seen.add(entry['request_id'])
    digest(history)
    return history

def _build(db,draft,link,order,client_id,actor,record_id):
    from app.domain.preparation import saved_forms
    from app.domain.document_register import shipment,reviews,shipment_context
    from app.domain.document_register.order_invoice import resolve_for_confirm
    from app.domain.drafts.working_text_evidence import ledger as text_ledger,unresolved
    pending=unresolved(text_ledger(draft))
    require(not pending['running'] and not pending['review_required'],'working_result_text_review_pending')
    require(positive(record_id),'working_result_record_id_invalid')
    suffix=' FOR UPDATE' if db.get_bind().dialect.name=='postgresql' else ''
    record=db.execute(text('SELECT id,client_id,status,mrn FROM records WHERE id=:rid'+suffix),{'rid':record_id}).mappings().first()
    require(record is not None and record['client_id']==client_id and record['status']=='draft'
        and record['mrn'] in (None,''),'working_result_record_not_editable')
    order_links=db.execute(text('SELECT order_id FROM record_links WHERE record_id=:rid'),{'rid':record_id}).scalars().all()
    require(order_links==[order.id],'working_result_record_order_link_mismatch')
    pointers=[p for p in saved_forms._ledger(draft)['items'] if p['record_id']==record_id]
    require(len(pointers)==1,'working_result_record_not_linked')
    from app.domain.preparation.form_updates import current_pointer
    pointer=current_pointer(db,draft,record_id,client_id)
    record_view=shipment_context._latest(db,pointer,draft.id,client_id)
    require(record_view['latest_dataset_status']=='draft','working_result_dataset_not_editable')
    proposal=shipment.build_proposal_in_session(db,draft.id,actor.id)
    require(pointer['proposal_fingerprint']==proposal['proposal_fingerprint']
        and pointer['evidence_fingerprint']==proposal['evidence_fingerprint'],'working_result_saved_proposal_stale')
    invoice=resolve_for_confirm(db,draft,actor.id)
    require(invoice is not None,'working_result_invoice_review_required')
    ledger=reviews._ledger(draft,client_id)
    review=next((r for r in reversed(ledger['entries']) if r['operation']=='review'),None)
    rows=[r for r in review['request']['documents'] if r['logical_id']==invoice['source']['logical_id']] if review else []
    require(len(rows)==1 and rows[0]['confirmed'] is True and rows[0].get('document_number'),'working_result_invoice_number_required')
    binding=deepcopy(proposal['binding'])
    result=dict(order_id=order.id,client_id=client_id,working_draft_id=draft.id,parent_draft_id=link.parent_draft_id,order_source_sha256=order_sha(order),
        parent_source_sha256=link.parent_source_sha256,working_data_sha256=digest(draft.extracted_data),
        record_id=record_id,dataset_id=record_view['latest_dataset_id'],dataset_version=record_view['latest_version_no'],
        dataset_sha256=record_view['dataset_sha256'],proposal_fingerprint=proposal['proposal_fingerprint'],
        source_fingerprint=proposal['evidence_fingerprint'],binding=binding,
        invoice={'invoice_number':rows[0]['document_number'],'invoice_date':invoice['fields']['invoice_date'],
            'invoice_total_amount':invoice['fields']['total_amount'],'invoice_currency':invoice['fields']['currency']},
        invoice_source=deepcopy(invoice['source']),declaration_fields=deepcopy(record_view['fields']),
        goods_count=record_view['goods_count'],canonical_store='record_datasets.dataset_json.metadata.declaration_template',
        order_display_store='preparation_working_versions.published_result',
        legacy_order_draft_fields_written=False,ready_for_submission=False,new_order_permitted=False)
    require(len(__import__('json').dumps(result,ensure_ascii=True).encode())<=1_000_000,'working_result_budget')
    return result

def preview(db,working_id,actor,record_id):
    draft,link,order,client_id=_context(db,working_id,actor,lock=True)
    result=_build(db,draft,link,order,client_id,actor,record_id)
    return dict(result=result,preview_sha256=digest(result),expected_target_sha256=target_sha(link,order),
        expected_result_revision=link.result_revision,requires_explicit_review=True)

def publish(db,working_id,actor,request,payload,*,audit=None):
    draft,link,order,client_id=_context(db,working_id,actor,lock=True)
    intent=digest(payload.model_dump(mode='json'))
    history=validated_history(link)
    for entry in history['entries']:
        if entry['request_id']==str(payload.request_id):
            require(entry['intent_sha256']==intent and entry['actor_user_id']==actor.id,'working_result_request_reused')
            if audit is not None:audit.replay()
            return dict(replayed=True,publication=entry,result_revision=entry['revision'],current_result_revision=link.result_revision,
                historical_replay=entry['revision']!=link.result_revision)
    require(payload.reviewed_mapping is True and payload.expected_result_revision==link.result_revision
        and payload.expected_target_sha256==target_sha(link,order),'working_result_target_changed')
    require(link.result_revision<20,'working_result_history_limit')
    result=_build(db,draft,link,order,client_id,actor,payload.record_id)
    require(digest(result)==payload.expected_preview_sha256 and result['dataset_id']==payload.expected_dataset_id
        and result['dataset_sha256']==payload.expected_dataset_sha256,'working_result_source_or_dataset_changed')
    entry=dict(revision=link.result_revision+1,request_id=str(payload.request_id),intent_sha256=intent,
        actor_user_id=actor.id,actor_organization_client_id=actor.client_id,target_client_id=client_id,
        recorded_at=datetime.now(timezone.utc).isoformat(),result=result,
        previous_receipt_sha256=history['entries'][-1]['receipt_sha256'] if history['entries'] else None)
    entry['receipt_sha256']=digest(entry)
    link.result_revision=entry['revision'];link.published_result={'version':1,'entries':[*history['entries'],entry]};db.flush()
    db.add(OrderStatusEvent(order_id=order.id,client_id=client_id,actor_user_id=actor.id,
        event_type='order.preparation_result_applied',comment=f"Darbo versija #{draft.id}; Records #{result['record_id']}, duomenų versija {result['dataset_version']}; kvitas {entry['receipt_sha256']}"))
    (audit.record if audit is not None else log_event)(db,'preparation.working_version.result_applied',client_id,actor.id,request,
        {'actor_client_id':actor.client_id,'order_id':order.id,'working_draft_id':draft.id,
         'parent_draft_id':link.parent_draft_id,'record_id':result['record_id'],'dataset_id':result['dataset_id'],
         'dataset_sha256':result['dataset_sha256'],'result_revision':entry['revision'],
         'receipt_sha256':entry['receipt_sha256']},commit=False)
    return dict(replayed=False,publication=entry,result_revision=link.result_revision)

def read_for_order(db,order_id,actor):
    require(positive(order_id),'working_result_order_id_invalid')
    order=db.get(Order,order_id)
    if order is None or not can_access_client(actor,order.client_id,staff_only=True,db=db):
        raise ResourceOwnershipError('working_result_access_denied')
    link=db.scalar(select(PreparationWorkingVersion).where(PreparationWorkingVersion.order_id==order_id))
    if link is None or not link.published_result:return dict(order_id=order_id,status='NOT_PUBLISHED',publication=None)
    require(link.client_id==order.client_id,'working_result_owner_mismatch')
    history=validated_history(link)
    require(link.result_revision>0,'working_result_history_invalid')
    latest=history['entries'][-1];result=latest['result'];draft=db.get(OrderDraft,link.working_draft_id)
    require(result['order_id']==order_id and result['client_id']==order.client_id
        and result['working_draft_id']==link.working_draft_id and result['parent_draft_id']==link.parent_draft_id,'working_result_owner_mismatch')
    owner=db.execute(text('SELECT client_id FROM records WHERE id=:rid'),{'rid':result['record_id']}).scalar()
    require(owner==order.client_id,'working_result_record_owner_changed')
    row=db.execute(text('SELECT id,dataset_sha256 FROM record_datasets WHERE record_id=:rid ORDER BY version_no DESC LIMIT 1'),{'rid':result['record_id']}).mappings().first()
    actual_link=db.execute(text('SELECT order_id FROM record_links WHERE record_id=:rid'),{'rid':result['record_id']}).scalars().all()
    try:lineage_snapshot(db,draft,order.client_id);lineage_current=True
    except ValueError:lineage_current=False
    current=bool(lineage_current and order_sha(order)==result['order_source_sha256'] and link.state=='active' and draft is not None and draft.status=='draft'
        and digest(draft.extracted_data)==result['working_data_sha256'] and row is not None
        and row['id']==result['dataset_id'] and row['dataset_sha256']==result['dataset_sha256'] and actual_link==[order_id])
    return dict(order_id=order_id,status='PUBLISHED_METADATA_CURRENT' if current else 'PUBLISHED_HISTORY_REVIEW_REQUIRED',
        publication=deepcopy(latest),result_revision=link.result_revision,
        source_bytes_rechecked=False,ready_for_submission=False,legacy_order_draft_fields_written=False)
