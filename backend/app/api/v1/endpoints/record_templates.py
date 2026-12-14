import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, StrictInt
from sqlalchemy import text
from app.core.deps import get_current_user, get_db
from app.api.v1.endpoints.records import _is_admin_or_manager
from app.services.record_template import clean_tree, next_number, party
from app.services.record_xml_artifacts import persist_for_save, describe as describe_xml_artifact
from app.services.audit import log_event
from app.services.ex_editor_metadata import UNSET, FX_CONTEXT_KEY, reconcile_ex_metadata, copied_ex_metadata, metadata_present
from app.domain.preparation.contracts import PreparationFormSourceIn
from app.domain.document_register.shipment import ShipmentFormSourceIn

router=APIRouter(prefix='/record-templates')

class TemplateIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id: UUID
    record_type: Literal['EX','IM','TR','LSD','TIR']
    declaration: dict
    source_name: str = Field(max_length=255)
    goods_identity_v1: list[dict] | None = None
    mif_item_invoice_v1: list[dict] | None = None
    mif_non_insurance_costs_v1: dict | None = None
    valuation_fx_context_v1: dict | None = None


def _editor_fields(payload):
    fields = {}
    for name in ('goods_identity_v1', 'mif_item_invoice_v1', 'mif_non_insurance_costs_v1', FX_CONTEXT_KEY):
        if name in payload.model_fields_set:
            value = getattr(payload, name)
            if value is None:raise HTTPException(422, f'{name} negali būti null; praleiskite nežinomą šaltinį.')
            fields[name] = value
    return fields


def _editor_meta(form_id, tree, payload, old_meta=None, old_tree=None):
    fields = _editor_fields(payload)
    if form_id != 'ex-ie515-3.10':
        if fields:raise HTTPException(422, 'MIF prekės metaduomenys galimi tik EX IE515 formai.')
        return {}
    return reconcile_ex_metadata(tree, fields.get('goods_identity_v1', UNSET),
                                 fields.get('mif_item_invoice_v1', UNSET),
                                 fields.get('mif_non_insurance_costs_v1', UNSET), old_meta, old_tree,
                                 valuation_fx_context=fields.get(FX_CONTEXT_KEY, UNSET))

def staff(user):
    if not _is_admin_or_manager(user):raise HTTPException(403,'Reikalingos vadybininko teisės.')

def _editor_intent(meta):
    intent=dict(meta)
    if FX_CONTEXT_KEY in intent:
        intent[FX_CONTEXT_KEY]={k:v for k,v in intent[FX_CONTEXT_KEY].items() if k!='quote'}
    return intent

def _fx_history_text(value):
    if value is None:return 'Nenurodyta'
    purpose={'preparation_day':'Parengimo diena','expected_goods_presentation':'Numatomas prekių pateikimas'}[value['date_basis']]
    result=f"Preliminari data {value['lookup_date']}; {purpose}; {value['currency']}"
    quote=value.get('quote')
    if quote is None:return result+'; kursas nepatvirtintas'
    source=quote['source']
    return (result+f"; kursas {quote['rate']}; galioja {quote['valid_from']}–{quote['valid_to']}; "
            f"patikrinta {quote['checked_at']}; versija {quote['version']}; "
            f"šaltinis {source.get('rule') or source.get('url')}; SHA-256 {source.get('sha256') or 'netaikoma'}")

@router.get('/next-lrn')
def preview(db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    try:return {**next_number(db),'preliminary':True}
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc

@router.post('')
def save(payload:TemplateIn, request:Request, db=Depends(get_db),current_user=Depends(get_current_user)):
    return _save_template(payload,request,db,current_user,current_user.client_id)

def form_representation_status(tree):
    rep=next((c for c in tree.get('children',[]) if c['tag']=='Representative'),{})
    status=next((c.get('text') or None for c in rep.get('children',[]) if c['tag']=='status'),None)
    if status not in (None,'2','3'):raise HTTPException(422,'Atstovavimo būdas turi būti 2 arba 3.')
    return status

def _preparation_form_source(db,user,client_id,form_id,tree,reference,editor_meta=None):
    from app.domain.preparation.form_source import validate_form_source
    from app.domain.declarations import attachment_packager as packages
    try:return validate_form_source(db,user.id,client_id,form_id,tree,reference,editor_metadata=editor_meta)
    except packages.DeclarationAttachmentAccessError as exc:raise HTTPException(403,'Parengimo šaltinio prieiga negalima.') from exc
    except packages.DeclarationAttachmentConflictError as exc:raise HTTPException(409,str(exc)) from exc
    except packages.DeclarationAttachmentValidationError as exc:raise HTTPException(422,exc.errors) from exc
    except packages.DeclarationAttachmentNotFoundError as exc:raise HTTPException(404,'Parengimo juodraštis nerastas.') from exc


def _preparation_target_client(db, user, reference):
    """Resolve only a verified preparation resource; never change the actor.

    No source row lock or original-file read here. The existing save validator
    still locks/revalidates the current proposal and every source before writes.
    """
    if reference is None:
        return user.client_id
    from app.core.client_resource_access import ResourceOwnershipError, require_draft_resource
    from app.models.order_draft import OrderDraft
    if type(reference.draft_id) is not int or reference.draft_id <= 0:
        raise HTTPException(422, 'preparation_source_draft_invalid')
    draft = db.get(OrderDraft, reference.draft_id)
    if draft is None:
        raise HTTPException(404, 'preparation_source_draft_not_found')
    try:
        client_id = require_draft_resource(db, draft, user)
    except ResourceOwnershipError as exc:
        raise HTTPException(403, 'preparation_source_access_denied') from exc
    if draft.status != 'draft':
        raise HTTPException(409, 'draft_not_packable')
    return client_id


def _preparation_order_id(db, client_id, preparation_meta):
    """Use the verified draft relation, never matching names or EORI."""
    if preparation_meta is None:
        return None
    row = db.execute(text('''SELECT d.order_id,o.client_id FROM order_drafts d
        LEFT JOIN orders o ON o.id=d.order_id WHERE d.id=:did'''),
        {'did': preparation_meta['draft_id']}).mappings().first()
    if row is None or (row['order_id'] is not None and row['client_id'] != client_id):
        raise HTTPException(409, 'preparation_order_source_changed')
    return row['order_id']


def _save_template(payload,request,db,current_user,client_id,form_id=None,import_source=None,metadata_presence=(),xml_sender_role=None,preparation_source=None,_completion=None):
    staff(current_user)
    raw=json.dumps(payload.declaration,ensure_ascii=False)
    if len(raw)>2000000:raise HTTPException(422,'Duomenų kiekis viršija ribą.')
    try:tree=clean_tree(payload.declaration)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    if form_id=='ex-ie515-3.10' and payload.record_type!='EX':
        raise HTTPException(422,'EX IE515 formai reikia EX įrašo tipo.')
    editor_meta=_editor_meta(form_id,tree,payload)
    status=form_representation_status(tree) if form_id else None
    if not db.execute(text('SELECT id FROM clients WHERE id=:cid'),{'cid':client_id}).first():raise HTTPException(422,'Klientas nerastas.')
    preparation_meta=(_preparation_form_source(db,current_user,client_id,form_id,tree,preparation_source,editor_meta)
                      if preparation_source is not None else None)
    fingerprint_parts=[payload.record_type,tree,payload.source_name]+([form_id] if form_id else [])
    if import_source is not None:fingerprint_parts.append(import_source)
    if preparation_meta is not None:fingerprint_parts.append(preparation_meta)
    if editor_meta:
        # Replay depends on intent, not a reference refresh or a client quote.
        fingerprint_parts.append(_editor_intent(editor_meta))
    null_presence=[key for key in metadata_presence if (key=='customs_form_id' and form_id is None) or (key=='import_source' and import_source is None)]
    if null_presence:fingerprint_parts.append(null_presence)
    if xml_sender_role is not None:fingerprint_parts.append(xml_sender_role)
    fingerprint=hashlib.sha256(json.dumps(fingerprint_parts,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    # One sequence lock serializes save, re-check and idempotency receipt together.
    yy=datetime.now(timezone.utc).strftime('%y')
    db.execute(text("INSERT INTO lrn_sequences(year_yy,user_code,last_seq) VALUES(:yy,'90',0) ON CONFLICT(year_yy,user_code) DO NOTHING"),{'yy':yy})
    lock=' FOR UPDATE' if db.get_bind().dialect.name=='postgresql' else ''
    db.execute(text("SELECT last_seq FROM lrn_sequences WHERE year_yy=:yy AND user_code='90'"+lock),{'yy':yy}).scalar_one()
    if preparation_meta is not None:
        current=_preparation_form_source(db,current_user,client_id,form_id,tree,preparation_source,editor_meta)
        if current!=preparation_meta:raise HTTPException(409,'preparation_form_source_changed')
    args={'key':str(payload.request_id),'uid':current_user.id,'cid':client_id}
    old=db.execute(text('''SELECT c.payload_hash,r.id,r.lrn,r.client_id,r.record_type FROM record_template_copies c
        JOIN records r ON r.id=c.record_id WHERE c.request_id=:key AND c.user_id=:uid'''),args).mappings().first()
    if old:
        if old['client_id']!=client_id or old['payload_hash']!=fingerprint:raise HTTPException(409,'Išsaugojimo užklausa jau naudota kitiems duomenims.')
        if _completion is None:db.rollback()
        else:
            _completion(old['id'])
            log_event(db,'record.working_copy_archive_reconciled',client_id,current_user.id,request,{'record_id':old['id']})
        return {'id':old['id'],'client_id':old['client_id'],'record_type':old['record_type'],'lrn':old['lrn'],'mrn':None,'status':'draft','replayed':True}
    if preparation_meta is not None:
        from app.domain.preparation.saved_forms import ensure_no_duplicate_form
        from app.domain.declarations.attachment_packager import DeclarationAttachmentConflictError, DeclarationAttachmentValidationError
        try:ensure_no_duplicate_form(db,preparation_meta['draft_id'],current_user.id,preparation_meta['proposal_fingerprint'])
        except DeclarationAttachmentConflictError as exc:raise HTTPException(409,str(exc)) from exc
        except DeclarationAttachmentValidationError as exc:raise HTTPException(422,exc.errors) from exc
    try:number=next_number(db)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc
    now=datetime.now(timezone.utc)
    db.execute(text("UPDATE lrn_sequences SET last_seq=:seq WHERE year_yy=:yy AND user_code='90'"),number)
    returning=' RETURNING id' if db.get_bind().dialect.name=='postgresql' else ''
    inserted=db.execute(text('''INSERT INTO records(client_id,record_type,status,lrn,mrn,declarant_snapshot_json,created_at,updated_at)
        VALUES(:cid,:type,'draft',:lrn,NULL,:declarant,:now,:now)'''+returning),
        {'cid':client_id,'type':payload.record_type,'lrn':number['lrn'],'declarant':json.dumps(party(tree,'Declarant')),'now':now})
    rid=inserted.scalar_one() if returning else db.execute(text('SELECT last_insert_rowid()')).scalar_one()
    representative=party(tree,'Representative')
    source_order_id = _preparation_order_id(db, client_id, preparation_meta)
    db.execute(text('''INSERT INTO record_links(record_id,representative_name,representative_eori,order_id,version,updated_at,updated_by_user_id)
        VALUES(:rid,:name,:eori,:oid,1,:now,:uid)'''),{'rid':rid,**representative,'oid':source_order_id,'now':now,'uid':current_user.id})
    if form_id:
        db.execute(text('UPDATE record_links SET representation_status=:status WHERE record_id=:rid'),{'status':status,'rid':rid})
    dataset={'schema_version':'v1','record_type':payload.record_type,'parties':{'declarant':party(tree,'Declarant')},'goods_items':[],
        'metadata':{'template_review_required':True,'declaration_template':tree,'source_name':payload.source_name}}
    if form_id or 'customs_form_id' in metadata_presence:dataset['metadata']['customs_form_id']=form_id
    if import_source is not None or 'import_source' in metadata_presence:dataset['metadata']['import_source']=import_source
    if xml_sender_role is not None:dataset['metadata']['xml_sender_role']=xml_sender_role
    if preparation_meta is not None:dataset['metadata']['preparation_source_v1']={**preparation_meta,
        'origin_record_id':rid,'origin_version_no':1}
    dataset['metadata'].update(editor_meta)
    encoded=json.dumps(dataset,ensure_ascii=False,sort_keys=True)
    if len(encoded)>2000000:raise HTTPException(422,'Per didelis duomenų kiekis.')
    db.execute(text('''INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,status,created_at,created_by_user_id)
        VALUES(:rid,1,:data,:hash,'draft',:now,:uid)'''),{'rid':rid,'data':encoded,'hash':hashlib.sha256(encoded.encode()).hexdigest(),'now':now,'uid':current_user.id})
    db.execute(text('INSERT INTO record_template_copies(request_id,user_id,record_id,payload_hash) VALUES(:key,:uid,:rid,:hash)'),
        {**args,'rid':rid,'hash':fingerprint})
    if preparation_meta is not None:
        current=_preparation_form_source(db,current_user,client_id,form_id,tree,preparation_source,editor_meta)
        if current!=preparation_meta:raise HTTPException(409,'preparation_form_source_changed')
        from app.domain.preparation.saved_forms import link_saved_form
        try:link_saved_form(db,preparation_meta['draft_id'],current_user.id,preparation_meta,rid)
        except DeclarationAttachmentConflictError as exc:raise HTTPException(409,str(exc)) from exc
        except DeclarationAttachmentValidationError as exc:raise HTTPException(422,exc.errors) from exc
    artifact=persist_for_save(db,rid,current_user.id)
    if _completion is not None:_completion(rid)
    log_event(db,'record.created_from_template',client_id,current_user.id,request,
        {'record_id':rid,'xml_artifact':artifact,'lrn':number['lrn'],'source_name':payload.source_name,'mrn_copied':False,'request_id':str(payload.request_id),
         'goods_identity_count':len(editor_meta.get('goods_identity_v1',[])),
          'mif_item_invoice_count':len(editor_meta.get('mif_item_invoice_v1',[])),
          'mif_non_insurance_cost_line_count':len(editor_meta.get('mif_non_insurance_costs_v1',{}).get('lines',[])),
          'valuation_fx_context_v1':editor_meta.get(FX_CONTEXT_KEY),
          **({'preparation_source_v1':{'draft_id':preparation_meta['draft_id'],
              'proposal_fingerprint':preparation_meta['proposal_fingerprint'],
              'evidence_fingerprint':preparation_meta['evidence_fingerprint']}} if preparation_meta is not None else {})})
    return {'id':rid,'client_id':client_id,'record_type':payload.record_type,'lrn':number['lrn'],'mrn':None,'status':'draft','replayed':False,'xml_artifact':artifact}


class FieldEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: list[int] = Field(min_length=1, max_length=35)
    value: str = Field(max_length=20000)

class GoodsRowOperation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['copy','remove']
    path: list[int] = Field(min_length=2, max_length=35)

class TemplateEdit(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    base_dataset_id: int = Field(gt=0)
    changes: list[FieldEdit] = Field(default_factory=list, max_length=2000)
    goods_operations: list[GoodsRowOperation] = Field(default_factory=list, max_length=100)
    reason: str = Field(min_length=3, max_length=500)

def template_state(db, user, rid, lock=False):
    from app.api.v1.endpoints.record_links import scope
    scope(db,user,rid)
    suffix=' FOR UPDATE' if lock and db.get_bind().dialect.name=='postgresql' else ''
    record=dict(db.execute(text('SELECT * FROM records WHERE id=:rid'+suffix),{'rid':rid}).mappings().one())
    row=db.execute(text('SELECT * FROM record_datasets WHERE record_id=:rid ORDER BY version_no DESC LIMIT 1'),{'rid':rid}).mappings().first()
    data=row['dataset_json'] if row else {}
    if isinstance(data,str):data=json.loads(data)
    tree=data.get('metadata',{}).get('declaration_template')
    can_edit=bool(tree and row and _is_admin_or_manager(user) and not record['is_archived'] and record['status']=='draft' and not record['mrn'] and row['status']=='draft')
    return record,row,data,tree,can_edit

@router.get('/{record_id}/collection-check')
def check_saved_ex1_collection(record_id:int,expected_dataset_id:int,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    record,row,data,tree,can_edit=template_state(db,current_user,record_id)
    if row is None or row['id']!=expected_dataset_id:raise HTTPException(409,'Deklaracijos duomenų versija pasikeitė; atnaujinkite peržiūrą.')
    identifier=data.get('metadata',{}).get('customs_form_id')
    if identifier!='ex-ie515-3.10' or not tree:raise HTTPException(422,'Surinkimo katalogas skirtas palaikomai EX1 deklaracijai.')
    from app.services.customs_forms import profile,inspect
    from app.domain.document_register.ex1_collection_catalog import evaluate
    result=inspect(identifier,tree)
    result['collection_report']=evaluate(profile(identifier),tree,result,editor_metadata=metadata_present(data.get('metadata',{})))
    initial=data.get('metadata',{}).get('preparation_source_v1') or {}
    if isinstance(initial,dict) and initial.get('source_kind')=='document_register_shipment' and type(initial.get('draft_id')) is int:
        from app.domain.preparation.current_shipment_source_freshness import inspect_current_shipment_sources_in_session
        from sqlalchemy.exc import SQLAlchemyError
        try:
            # A concurrent editor can hold the reviewed case lock. Roll back
            # only this read comparison instead of returning an HTTP 500 or
            # leaving the caller transaction unusable.
            with db.begin_nested():
                current=inspect_current_shipment_sources_in_session(db,initial['draft_id'],current_user.id,record_id)
        except SQLAlchemyError:
            current={'scope':'technical_selected_values_only','state':'unavailable',
                     'issues':['current_shipment_temporarily_unavailable_retry'],
                     'ready_for_submission':False,'can_send':False,'approved':False}
        result['collection_current_sources']=current
        transfer=current.get('collection_transfer')
        if transfer:
            result['collection_report']['transfer_groups']=deepcopy(transfer.get('groups',[]))
    result['collection_record']={'record_id':record_id,'dataset_id':row['id'],'version_no':row['version_no']}
    return result


@router.get('/{record_id}/draft')
def get_template_draft(record_id:int,db=Depends(get_db),current_user=Depends(get_current_user)):
    record,row,data,tree,can_edit=template_state(db,current_user,record_id)
    return {**metadata_present(data.get('metadata',{})),'declaration':tree,'can_edit':can_edit,'dataset_id':row['id'] if row else None,
            'version_no':row['version_no'] if row else None,'lrn':record['lrn'],
            'customs_form_id':data.get('metadata',{}).get('customs_form_id'),
            'import_source':data.get('metadata',{}).get('import_source'),
            'xml_sender_role':data.get('metadata',{}).get('xml_sender_role'),
            'xml_artifact':describe_xml_artifact(db,row['id']) if row else None,
            'can_start_form':bool(not row and _is_admin_or_manager(current_user) and not record['is_archived'] and record['status']=='draft' and not record['mrn'] and record['record_type'] in ('EX','IM','TR','LSD','TIR')),
            'read_only_reason':None if can_edit else ('Reikalingos darbuotojo teisės.' if not _is_admin_or_manager(current_user) else 'Įrašas archyvuotas.' if record['is_archived'] else 'Deklaracijai suteiktas MRN; keitimai rengiami atskiru pranešimu.' if record['mrn'] else 'Redaguojamas tik aktyvus juodraštis. Ši kortelė arba jos duomenų versija nebėra juodraštis.' if record['status']!='draft' or (row and row['status']!='draft') else 'Kortelėje dar nėra muitinės formos.'),
            'can_copy':bool(tree and _is_admin_or_manager(current_user) and record['record_type'] in ('EX','IM','TR','LSD','TIR')),
            'record_type':record['record_type'],'client_id':record['client_id'],
            'client_name':db.execute(text('SELECT name FROM clients WHERE id=:cid'),{'cid':record['client_id']}).scalar()}

@router.post('/{record_id}/draft')
def edit_template_draft(record_id:int,payload:TemplateEdit,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    from copy import deepcopy
    from sqlalchemy.exc import IntegrityError
    staff(current_user)
    record,row,data,tree,can_edit=template_state(db,current_user,record_id,lock=True)
    if not can_edit:raise HTTPException(409,'Redaguoti galima tik nearchyvuotą juodraštį be MRN.')
    if row['id']!=payload.base_dataset_id:raise HTTPException(409,'Yra naujesnė duomenų versija. Jūsų pakeitimai neišsaugoti; atnaujinkite kortelę ir palyginkite duomenis.')
    if data.get('metadata',{}).get('customs_form_id'):raise HTTPException(422,'Šį šabloną redaguokite muitinės laukų formoje.')
    changed=deepcopy(tree);audit_changes=[];seen=set()
    for edit in payload.changes:
        key=tuple(edit.path)
        if key in seen:raise HTTPException(422,'Laukas nurodytas daugiau nei vieną kartą.')
        seen.add(key);node=changed;tags=[]
        for i in edit.path:
            if i<0 or i>=len(node.get('children',[])):raise HTTPException(422,'Laukas nerastas.')
            node=node['children'][i];tags.append(node['tag'])
        if node.get('children'):raise HTTPException(422,'Galima keisti tik lauko reikšmę.')
        if node.get('text','')!=edit.value:
            audit_changes.append({'path':edit.path,'field':'/'.join(tags),'before':node.get('text',''),'after':edit.value})
            node['text']=edit.value
    from app.services.template_goods_rows import apply_goods_rows
    try:goods_audit=apply_goods_rows(changed,payload.goods_operations)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    if not audit_changes and not goods_audit:
        db.rollback();return get_template_draft(record_id,db,current_user)
    try:
        cleaned=clean_tree(changed)
        if cleaned!=changed:raise ValueError('Negalima redaguoti apsaugotų laukų.')
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    if len(json.dumps(changed,ensure_ascii=False))>2000000:raise HTTPException(422,'Duomenų kiekis viršija ribą.')
    data=deepcopy(data);data['metadata']['declaration_template']=changed
    data['metadata']['template_review_required']=True
    data.setdefault('parties',{})['declarant']=party(changed,'Declarant')
    now=datetime.now(timezone.utc)
    encoded=json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    try:
        db.execute(text("""INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,status,created_at,created_by_user_id)
            VALUES(:rid,:version,:data,:hash,'draft',:now,:uid)"""),{'rid':record_id,'version':row['version_no']+1,
            'data':encoded,'hash':hashlib.sha256(encoded.encode()).hexdigest(),'now':now,'uid':current_user.id})
    except IntegrityError as exc:
        db.rollback();raise HTTPException(409,'Duomenis jau pakeitė kitas naudotojas. Atnaujinkite kortelę.') from exc
    db.execute(text('UPDATE records SET declarant_snapshot_json=:party,updated_at=:now WHERE id=:rid'),
        {'party':json.dumps(party(changed,'Declarant'),ensure_ascii=False),'now':now,'rid':record_id})
    def representation_status(node):
        rep=next((n for n in node['children'] if n['tag']=='Representative'),{})
        return next((n.get('text') or None for n in rep.get('children',[]) if n['tag']=='status'),None)
    new_status=representation_status(changed)
    old_status=representation_status(tree)
    if new_status!=old_status:
        if new_status not in (None,'2','3'):raise HTTPException(422,'Atstovavimo būdas turi būti 2 arba 3.')
        db.execute(text('UPDATE record_links SET representation_status=:status,version=version+1,updated_at=:now,updated_by_user_id=:uid WHERE record_id=:rid'),
            {'status':new_status,'now':now,'uid':current_user.id,'rid':record_id})
    # Only update the representative summary when its copied fields were actually edited.
    if party(changed,'Representative')!=party(tree,'Representative'):
        db.execute(text("""UPDATE record_links SET representative_name=:name,representative_eori=:eori,
            version=version+1,updated_at=:now,updated_by_user_id=:uid WHERE record_id=:rid"""),
            {**party(changed,'Representative'),'rid':record_id,'now':now,'uid':current_user.id})
    artifact=persist_for_save(db,record_id,current_user.id)
    log_event(db,'record.template_edited',record['client_id'],current_user.id,request,
        {'record_id':record_id,'xml_artifact':artifact,'base_dataset_id':row['id'],'version_no':row['version_no']+1,'reason':payload.reason,'changes':audit_changes,'goods_operations':goods_audit})
    return get_template_draft(record_id,db,current_user)


@router.get('/{record_id}/history')
def template_history(record_id:int,before_id:int|None=Query(default=None,gt=0),limit:int=Query(default=20,ge=1,le=50),
                     db=Depends(get_db),current_user=Depends(get_current_user)):
    from app.api.v1.endpoints.record_links import scope
    record=scope(db,current_user,record_id)
    selector="CAST(a.meta_json AS jsonb)->>'record_id'" if db.get_bind().dialect.name=='postgresql' else "CAST(json_extract(a.meta_json,'$.record_id') AS TEXT)"
    rows=db.execute(text("""SELECT a.id,a.ts_utc,a.user_id,u.email,a.event_type,a.meta_json
        FROM audit_log a LEFT JOIN users u ON u.id=a.user_id
        WHERE a.client_id=:cid AND a.event_type IN ('record.created_from_template','record.template_edited')
        AND """+selector+"""=:rid AND (:before IS NULL OR a.id<:before)
        ORDER BY a.id DESC LIMIT :limit"""),{'cid':record['client_id'],'rid':str(record_id),'before':before_id,'limit':limit+1}).mappings().all()
    items=[]
    for row in rows[:limit]:
        meta=json.loads(row['meta_json']) if isinstance(row['meta_json'],str) else row['meta_json']
        changes=[{k:c.get(k) for k in ('field','path','before','after')} for c in meta.get('changes',[]) if isinstance(c,dict)]
        goods=[]
        for op in meta.get('goods_operations',[]):
            node=op.get('row',{})
            fields={c.get('tag'):c.get('text') for c in node.get('children',[]) if isinstance(c,dict)}
            goods.append({'action':op.get('action'),'number':fields.get('goodsItemNumber'),
                          'description':fields.get('descriptionOfGoods'),'source_path':op.get('source_path')})
        stamp=row['ts_utc']
        if isinstance(stamp,datetime):
            if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
            stamp=stamp.isoformat()
        elif isinstance(stamp,str) and '+' not in stamp and not stamp.endswith('Z'):stamp+='Z'
        items.append({'id':row['id'],'created_at':stamp,'user_id':row['user_id'],'user_email':row['email'],
            'event':row['event_type'],'version_no':meta.get('version_no',1 if row['event_type']=='record.created_from_template' else None),
            'reason':meta.get('reason'),'source_name':meta.get('source_name'),'changes':changes,'goods_operations':goods})
    return {'items':items,'next_before_id':items[-1]['id'] if len(rows)>limit and items else None}


class ArchiveCopyIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    source_dataset_id:int=Field(gt=0)

@router.post('/{record_id}/copy')
def copy_archive_template(record_id:int,payload:ArchiveCopyIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    from app.api.v1.endpoints.record_links import scope
    staff(current_user)
    record=scope(db,current_user,record_id)
    row=db.execute(text('SELECT dataset_json,version_no FROM record_datasets WHERE record_id=:rid AND id=:did'),
                   {'rid':record_id,'did':payload.source_dataset_id}).mappings().first()
    if not row:raise HTTPException(404,'Pasirinkta šaltinio versija nerasta.')
    data=json.loads(row['dataset_json']) if isinstance(row['dataset_json'],str) else row['dataset_json']
    tree=data.get('metadata',{}).get('declaration_template')
    if not tree or record['record_type'] not in ('EX','IM','TR','LSD','TIR'):raise HTTPException(422,'Šioje versijoje nėra palaikomos deklaracijos kopijos duomenų.')
    source_name=f"Archyvo įrašas #{record_id}, versija {row['version_no']} (dataset #{payload.source_dataset_id})"
    source=TemplateIn(request_id=payload.request_id,record_type=record['record_type'],declaration=tree,source_name=source_name)
    meta=data.get('metadata',{})
    known={'source_name','declaration_template','template_review_required','customs_form_id','import_source','form_init_request_id','customs_message_drafts','xml_sender_role','goods_identity_v1','mif_item_invoice_v1','mif_non_insurance_costs_v1',FX_CONTEXT_KEY}
    # Unknown metadata may contain record-bound state. Never discard it or
    # guess that it is safe to transfer. All guards precede _save_template/LRN.
    if set(meta)-known:raise HTTPException(409,'Šios versijos papildomų duomenų kopijavimo taisyklė neaprašyta. Originalas nepakeistas.')
    from app.services.record_presentation import saved_declaration_presentation
    if saved_declaration_presentation(record['record_type'],meta,tree).get('status')!='resolved':
        raise HTTPException(409,'Šio dokumento blanko negalima vienareikšmiškai nustatyti. Kopija nesukurta.')
    provenance=meta.get('import_source')
    if provenance is not None:
        try:
            checked=ImportSource.model_validate(provenance).model_dump()
            if checked!=provenance or record['record_type']!='EX':raise ValueError('provenance')
        except (ValueError,TypeError):raise HTTPException(409,'XML kilmės duomenų negalima saugiai perkelti. Originalas nepakeistas.')
    # source_name/new identity/review flag follow the existing copy contract.
    # Per-record initialization and message drafts remain on the source only.
    form_id=meta.get('customs_form_id')
    if form_id!='ex-ie515-3.10' and metadata_present(meta):raise HTTPException(422,'MIF metaduomenys tik EX IE515 formai.')
    copy_meta=copied_ex_metadata(meta,tree,payload.request_id) if form_id=='ex-ie515-3.10' else {}
    source=TemplateIn(request_id=payload.request_id,record_type=record['record_type'],declaration=tree,source_name=source_name,**copy_meta)
    presence=tuple(key for key in ('customs_form_id','import_source') if key in meta)
    return _save_template(source,request,db,current_user,record['client_id'],meta.get('customs_form_id'),import_source=provenance,metadata_presence=presence,xml_sender_role=meta.get('xml_sender_role'))


class ImportSource(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=255)
    sha256:str=Field(pattern=r'^[0-9a-fA-F]{64}$')
    omitted_paths:list[str]=Field(max_length=2000)

    @field_validator('name')
    @classmethod
    def filename_only(cls,value):
        if value in ('.','..') or any(char in value for char in '/\\:<>"|?*') or any(ord(char)<32 for char in value):
            raise ValueError('Nurodykite tik XML failo vardą be katalogo kelio.')
        return value

    @field_validator('omitted_paths')
    @classmethod
    def bounded_paths(cls,value):
        if any(not isinstance(path,str) or not path or len(path)>500 or any(ord(char)<32 for char in path) for path in value):
            raise ValueError('Netinkamas praleisto XML lauko kelias.')
        return value


class CustomsFormIn(BaseModel):
    xml_sender_role:Literal['declarant','representative']|None=None
    model_config=ConfigDict(extra='forbid')
    profile_id:str=Field(max_length=80)
    declaration:dict
    request_id:UUID
    import_source:ImportSource|None=None
    preparation_source:PreparationFormSourceIn|ShipmentFormSourceIn|None=None
    goods_identity_v1:list[dict]|None=None
    mif_item_invoice_v1:list[dict]|None=None
    mif_non_insurance_costs_v1:dict|None=None
    valuation_fx_context_v1:dict|None=None

class CustomsFormEdit(BaseModel):
    preparation_source:ShipmentFormSourceIn|None=None
    request_id:UUID|None=None
    expected_preparation_revision:StrictInt|None=Field(default=None,ge=0)
    expected_working_data_sha256:str|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')
    expected_order_target_sha256:str|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')
    xml_sender_role:Literal['declarant','representative']|None=None
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    declaration:dict
    base_dataset_id:int=Field(gt=0)
    reason:str=Field(min_length=3,max_length=500)
    goods_identity_v1:list[dict]|None=None
    mif_item_invoice_v1:list[dict]|None=None
    mif_non_insurance_costs_v1:dict|None=None
    valuation_fx_context_v1:dict|None=None

class InstructionCheck(BaseModel):
    model_config=ConfigDict(extra='forbid')
    profile_id:str=Field(min_length=1,max_length=100)
    dataset:str=Field(min_length=1,max_length=10)
    declaration_date:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    requested_procedure:str|None=Field(default=None,pattern=r'^\d{2}$')
    previous_procedure:str|None=Field(default=None,pattern=r'^\d{2}$')
    declaration:dict

@router.get('/forms/instructions')
def customs_instructions(current_user=Depends(get_current_user)):
    from app.services.customs_instruction_catalog import summary
    return summary()

@router.post('/forms/instructions/check')
def check_customs_instructions(payload:InstructionCheck,current_user=Depends(get_current_user)):
    staff(current_user)
    from app.services.customs_forms import profile,inspect
    from app.services.customs_instruction_catalog import evaluate
    spec=profile(payload.profile_id)
    try:
        result=evaluate(spec,payload.declaration,{},dataset=payload.dataset,
                        declaration_date=payload.declaration_date,
                        requested_procedure=payload.requested_procedure,
                        previous_procedure=payload.previous_procedure)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    checks=inspect(payload.profile_id,payload.declaration)
    return evaluate(spec,payload.declaration,checks,dataset=payload.dataset,
                    declaration_date=payload.declaration_date,
                    requested_procedure=payload.requested_procedure,
                    previous_procedure=payload.previous_procedure)

@router.get('/forms/catalog')
def customs_catalog(current_user=Depends(get_current_user)):
    from app.services.customs_forms import profiles
    return {'items':profiles()}

@router.get('/forms/catalog/{profile_id}')
def customs_profile(profile_id:str,current_user=Depends(get_current_user)):
    from app.services.customs_forms import profile,blank
    spec=profile(profile_id)
    from app.services.customs_instruction_catalog import build_catalog as instruction_catalog
    instructions=instruction_catalog(spec)
    from app.domain.document_register.ex1_collection_catalog import build_catalog
    catalogue=build_catalog(spec)
    return {**spec,'blank':blank(spec['tree']),'instruction_catalog':instructions,**({'collection_catalog':catalogue} if catalogue else {})}

@router.post('/forms/check')
def check_customs_form(payload:CustomsFormIn,current_user=Depends(get_current_user)):
    from app.services.customs_forms import inspect
    staff(current_user)
    if payload.preparation_source is not None:raise HTTPException(422,'Parengimo kilmė tikrinama išsaugant naują juodraštį.')
    if {'goods_identity_v1','mif_item_invoice_v1','mif_non_insurance_costs_v1',FX_CONTEXT_KEY} & payload.model_fields_set:
        raise HTTPException(422,'MIF metaduomenys perduodami išsaugant formą, ne tikrinant XML laukus.')
    if payload.import_source is not None:raise HTTPException(422,'Importo kilmė nurodoma tik išsaugant naują EX IE515 juodraštį.')
    result=inspect(payload.profile_id,payload.declaration)
    if payload.profile_id=='ex-ie515-3.10':
        from app.services.customs_forms import profile
        from app.domain.document_register.ex1_collection_catalog import evaluate
        result['collection_report']=evaluate(profile(payload.profile_id),payload.declaration,result)
    return result

@router.post('/forms/new')
def save_customs_form(payload:CustomsFormIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    return _save_customs_form(payload,request,db,current_user)


def _save_customs_form(payload:CustomsFormIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user),_completion=None):
    from app.services.customs_forms import profile,inspect
    staff(current_user);spec=profile(payload.profile_id)
    if payload.preparation_source is not None and (spec['id']!='ex-ie515-3.10' or payload.import_source is not None):
        raise HTTPException(422,'Parengimo kilmė galima tik naujam EX ruošiniui be XML importo kilmės.')
    early_editor_fields=_editor_fields(payload)
    if spec['id']!='ex-ie515-3.10' and early_editor_fields:
        raise HTTPException(422,'MIF prekės metaduomenys galimi tik EX IE515 formai.')
    client_id = _preparation_target_client(db, current_user, payload.preparation_source)
    from app.domain.preparation.form_operator_profiles import audit_binding
    audit_binding(db,current_user,request,payload.declaration)
    inspect(payload.profile_id,payload.declaration)
    if spec.get('mode')!='new_declaration':raise HTTPException(422,'Šis pranešimas rengiamas esamos deklaracijos kortelėje.')
    if payload.import_source is not None:
        if spec['id']!='ex-ie515-3.10':raise HTTPException(422,'XML importo kilmė galima tik EX IE515 formai.')
        try:cleaned=clean_tree(payload.declaration)
        except ValueError as exc:raise HTTPException(422,str(exc)) from exc
        if cleaned!=payload.declaration:raise HTTPException(422,'Importo deklaracijoje negali būti sistemos laukų.')
    provenance=payload.import_source.model_dump() if payload.import_source is not None else None
    source=TemplateIn(request_id=payload.request_id,record_type=spec['record_type'],declaration=payload.declaration,
                      source_name=provenance['name'] if provenance else f"Muitinės šablonas {spec['message']} v{spec['version']} ({spec['id']})",
                      **_editor_fields(payload))
    return _save_template(source,request,db,current_user,client_id,spec['id'],provenance,
                          xml_sender_role=payload.xml_sender_role,preparation_source=payload.preparation_source.model_dump() if payload.preparation_source is not None else None,_completion=_completion)

@router.post('/{record_id}/form')
def edit_customs_form(record_id:int,payload:CustomsFormEdit,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    return _edit_customs_form(record_id,payload,request,db,current_user)


def _edit_customs_form(record_id:int,payload:CustomsFormEdit,request:Request,db=Depends(get_db),current_user=Depends(get_current_user),_completion=None):
    from copy import deepcopy
    from app.services.customs_forms import inspect
    staff(current_user)
    preparation_update=None
    if payload.preparation_source is not None:
        from app.domain.preparation import form_updates
        from app.domain.drafts.working_sources import WorkingVersionConflict
        try:preparation_update=form_updates.prepare(db,current_user,record_id,payload)
        except WorkingVersionConflict as exc:raise HTTPException(409,str(exc)) from exc
        if preparation_update['replayed']:
            result=get_template_draft(record_id,db,current_user)
            response=__import__('fastapi.encoders',fromlist=['jsonable_encoder']).jsonable_encoder(result)
            db.rollback()
            return response
    elif {'request_id','expected_preparation_revision','expected_working_data_sha256','expected_order_target_sha256'} & payload.model_fields_set:
        raise HTTPException(422,'preparation_update_source_required')
    record,row,data,tree,can_edit=template_state(db,current_user,record_id,lock=True)
    if preparation_update is not None and record['client_id']!=preparation_update['client_id']:
        raise HTTPException(409,'preparation_update_record_owner_changed')
    if preparation_update is not None:
        from app.domain.document_register.shipment_context import _decode_dataset
        # Verify the actual selected latest bytes, not only its stored SHA label.
        _decode_dataset(row['dataset_json'],row['dataset_sha256'])
    from app.services.record_presentation import saved_declaration_presentation
    presentation=saved_declaration_presentation(record['record_type'],data.get('metadata',{}),tree)
    fid=presentation.get('id')
    if not fid or not can_edit:raise HTTPException(409,'Galima keisti tik aktyvų šio šablono juodraštį be MRN.')
    if row['id']!=payload.base_dataset_id:raise HTTPException(409,'Yra naujesnė versija. Atnaujinkite kortelę prieš išsaugodami.')
    early_editor_fields=_editor_fields(payload)
    if fid!='ex-ie515-3.10' and early_editor_fields:
        raise HTTPException(422,'MIF prekės metaduomenys galimi tik EX IE515 formai.')
    from app.domain.preparation.form_operator_profiles import audit_binding
    audit_binding(db,current_user,request,payload.declaration,tree,record_id)
    inspect(fid,payload.declaration)
    form_representation_status(payload.declaration)
    try:cleaned=clean_tree(payload.declaration)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    if cleaned!=payload.declaration:raise HTTPException(422,'Muitinės formoje negali būti sistemos laukų.')
    old_meta=data.get('metadata',{})
    editor_meta=_editor_meta(fid,cleaned,payload,old_meta,tree)
    old_editor=metadata_present(old_meta)
    role=payload.xml_sender_role if 'xml_sender_role' in payload.model_fields_set else old_meta.get('xml_sender_role')
    if preparation_update is None and payload.declaration==tree and editor_meta==old_editor and role==old_meta.get('xml_sender_role'):
        if _completion is not None:
            _completion(record_id)
            log_event(db,'record.working_copy_archive_noop',record['client_id'],current_user.id,request,{'record_id':record_id,'base_dataset_id':row['id']})
        return get_template_draft(record_id,db,current_user)
    data=deepcopy(data);data['metadata']['declaration_template']=payload.declaration;data['metadata']['template_review_required']=True
    data['metadata'].pop(FX_CONTEXT_KEY, None)
    data['metadata'].update(editor_meta)
    data['metadata']['xml_sender_role']=role
    data.setdefault('parties',{})['declarant']=party(payload.declaration,'Declarant')
    if preparation_update is not None:
        if fid!='ex-ie515-3.10' or _completion is not None:
            raise HTTPException(422,'preparation_update_context_invalid')
        source=_preparation_form_source(db,current_user,record['client_id'],fid,payload.declaration,
            payload.preparation_source.model_dump(),editor_meta)
        # An unchanged fresh source/tree does not justify another dataset.
        # Compare provenance as well as visible values; a real new text/source
        # fingerprint still requires a version, even if invoice values match.
        def source_content(value):
            return {k:v for k,v in value.items() if k not in
                {'snapshot_scope','origin_record_id','origin_version_no'}} if isinstance(value,dict) else None
        if (payload.declaration==tree and editor_meta==old_editor
                and role==old_meta.get('xml_sender_role')
                and source_content(source)==source_content(old_meta.get('preparation_source_v1'))):
            from fastapi.encoders import jsonable_encoder
            response=jsonable_encoder({**get_template_draft(record_id,db,current_user),
                'preparation_update_noop':True})
            db.rollback()
            return response
        source={**source,'snapshot_scope':'working_version_update','origin_record_id':record_id,
            'origin_version_no':row['version_no']+1}
        event_seed=dict(record_id=record_id,request_id=str(payload.request_id),
            intent_sha256=preparation_update['intent'],previous_dataset_id=row['id'],
            previous_dataset_sha256=row['dataset_sha256'],
            initial_pointer_sha256=form_updates.digest(preparation_update['initial']),
            source_sha256=form_updates.digest(source))
        data['metadata']['preparation_source_v1']=source
        data['metadata']['working_preparation_update_v1']=form_updates.descriptor_for(
            event_seed,preparation_update['draft'].id,preparation_update['client_id'])
    encoded=json.dumps(data,ensure_ascii=False,sort_keys=True)
    if len(encoded)>2000000:raise HTTPException(422,'Per didelis duomenų kiekis.')
    now=datetime.now(timezone.utc)
    inserted_dataset_id=db.execute(text("""INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,status,created_at,created_by_user_id)
        VALUES(:rid,:ver,:data,:hash,'draft',:now,:uid) RETURNING id"""),{'rid':record_id,'ver':row['version_no']+1,'data':encoded,'hash':hashlib.sha256(encoded.encode()).hexdigest(),'now':now,'uid':current_user.id}).scalar_one()
    if preparation_update is not None:
        update_event=form_updates.append(db,preparation_update['draft'],current_user,payload.request_id,preparation_update['intent'],preparation_update['initial'],row,inserted_dataset_id,hashlib.sha256(encoded.encode()).hexdigest(),source)
    db.execute(text('UPDATE records SET declarant_snapshot_json=:party,updated_at=:now WHERE id=:rid'),{'party':json.dumps(party(payload.declaration,'Declarant'),ensure_ascii=False),'now':now,'rid':record_id})
    def status_of(n):
        rep=next((c for c in n['children'] if c['tag']=='Representative'),{})
        return next((c.get('text') or None for c in rep.get('children',[]) if c['tag']=='status'),None)
    if status_of(tree)!=status_of(payload.declaration):
        db.execute(text('UPDATE record_links SET representation_status=:status,version=version+1,updated_at=:now,updated_by_user_id=:uid WHERE record_id=:rid'),
            {'status':status_of(payload.declaration),'now':now,'uid':current_user.id,'rid':record_id})
    rep=party(payload.declaration,'Representative')
    if rep!=party(tree,'Representative'):
        db.execute(text('UPDATE record_links SET representative_name=:name,representative_eori=:eori,version=version+1,updated_at=:now,updated_by_user_id=:uid WHERE record_id=:rid'),{**rep,'now':now,'uid':current_user.id,'rid':record_id})
    def flat(n,p='',ordinal=1):
        p=p+'/'+n['tag'];out={}
        if not n.get('children'):return {p:n.get('text','')}
        p+=f'[{ordinal}]'
        counts={}
        for c in n['children']:
            counts[c['tag']]=counts.get(c['tag'],0)+1;out.update(flat(c,p,counts[c['tag']]))
        return out
    old,new=flat(tree),flat(payload.declaration)
    changes=[{'field':k,'before':old.get(k),'after':new.get(k)} for k in sorted(old.keys()|new.keys()) if old.get(k)!=new.get(k)]
    if old_editor.get(FX_CONTEXT_KEY)!=editor_meta.get(FX_CONTEXT_KEY):
        changes.append({'field':'Preliminari kurso data ir šaltinis','path':[],
                        'before':_fx_history_text(old_editor.get(FX_CONTEXT_KEY)),
                        'after':_fx_history_text(editor_meta.get(FX_CONTEXT_KEY))})
    old_values={r['goods_id']:r['invoice_amount_text'] for r in old_editor.get('mif_item_invoice_v1',[])}
    new_values={r['goods_id']:r['invoice_amount_text'] for r in editor_meta.get('mif_item_invoice_v1',[])}
    old_paths={r['goods_id']:r['path'] for r in old_editor.get('goods_identity_v1',[])}
    new_paths={r['goods_id']:r['path'] for r in editor_meta.get('goods_identity_v1',[])}
    def goods_index_path(declaration, wanted):
        shipment_no=0
        for root_index,shipment in enumerate(declaration.get('children',[])):
            if shipment['tag']!='GoodsShipment':continue
            shipment_no+=1;item_no=0
            for child_index,item in enumerate(shipment.get('children',[])):
                if item['tag']!='GoodsItem':continue
                item_no+=1
                if wanted==f'Declaration/GoodsShipment[{shipment_no}]/GoodsItem[{item_no}]':
                    return [root_index,child_index]
        return []
    def amount_label(values,gid):
        if gid not in values:return 'Šaltinis nepasiekiamas'
        if values[gid] is None:return 'Žinomai tuščia'
        return values[gid]
    for gid in sorted(old_values.keys()|new_values.keys()):
        before=amount_label(old_values,gid)
        after=amount_label(new_values,gid)
        if before!=after:
            selected_path=new_paths.get(gid,old_paths.get(gid))
            selected_tree=payload.declaration if gid in new_paths else tree
            changes.append({'field':'MIF prekės faktūrinė vertė','path':goods_index_path(selected_tree,selected_path),
                            'before':before,'after':after})
    if ('mif_item_invoice_v1' in old_editor)!=('mif_item_invoice_v1' in editor_meta) and not old_values and not new_values:
        changes.append({'field':'MIF šaltinio būsena','path':[],
                        'before':'Nenurodyta' if 'mif_item_invoice_v1' not in old_editor else 'Tuščias sąrašas',
                        'after':'Tuščias sąrašas' if 'mif_item_invoice_v1' in editor_meta else 'Nenurodyta'})
    old_costs = old_editor.get('mif_non_insurance_costs_v1')
    new_costs = editor_meta.get('mif_non_insurance_costs_v1')
    if (old_costs is None) != (new_costs is None):
        changes.append({'field':'MIF ne draudimo išlaidų šaltinis','path':[],
                        'before':'Nenurodyta' if old_costs is None else 'Rankinis',
                        'after':'Nenurodyta' if new_costs is None else 'Rankinis'})
    old_cost_lines = {line['line_id']:line for line in old_costs['lines']} if old_costs else {}
    new_cost_lines = {line['line_id']:line for line in new_costs['lines']} if new_costs else {}
    def cost_line_history_text(line, identities, ordinal):
        if line is None:return 'Eilutės nėra'
        def amount_state(container, key):
            if key not in container:return 'Neįvesta'
            if container[key] is None:return 'Patvirtinta tuščia'
            return f"Įvesta {container[key]}"
        items={item['goods_id']:item for item in line['items']}
        goods=[]
        for identity in identities:
            number=identity['path'].rsplit('GoodsItem[',1)[1].split(']',1)[0]
            goods.append(f"Prekė {number}: {amount_state(items.get(identity['goods_id'],{}),'amount_text')}")
        return (f"Eilutė {ordinal}: {line['label']}; bendra suma: {amount_state(line,'total_amount_text')}; "
                + '; '.join(goods))
    old_ordinals={line['line_id']:index for index,line in enumerate(old_costs['lines'],1)} if old_costs else {}
    new_ordinals={line['line_id']:index for index,line in enumerate(new_costs['lines'],1)} if new_costs else {}
    for line_id in sorted(old_cost_lines.keys() | new_cost_lines.keys()):
        before, after = old_cost_lines.get(line_id), new_cost_lines.get(line_id)
        if before != after:
            changes.append({'field':'MIF ne draudimo išlaidų eilutė','path':[],
                            'before':cost_line_history_text(before,old_editor.get('goods_identity_v1',[]),old_ordinals.get(line_id)),
                            'after':cost_line_history_text(after,editor_meta.get('goods_identity_v1',[]),new_ordinals.get(line_id))})
    if old_costs and new_costs and list(old_cost_lines) != list(new_cost_lines):
        changes.append({'field':'MIF ne draudimo išlaidų eiliškumas','path':[],
                        'before':'; '.join(f"{i}. {line['label']}" for i,line in enumerate(old_costs['lines'],1)),
                        'after':'; '.join(f"{i}. {line['label']}" for i,line in enumerate(new_costs['lines'],1))})
    artifact=persist_for_save(db,record_id,current_user.id)
    if _completion is not None:_completion(record_id)
    if preparation_update is not None:
        # Readback/serialization before the existing process-lock protected commit.
        from fastapi.encoders import jsonable_encoder
        response=jsonable_encoder(get_template_draft(record_id,db,current_user))
        form_updates.current_pointer(db,preparation_update['draft'],record_id,preparation_update['client_id'])
        log_event(db,'record.preparation_version_updated',record['client_id'],current_user.id,request,
            {'record_id':record_id,'working_draft_id':preparation_update['draft'].id,
             'dataset_id':inserted_dataset_id,'base_dataset_id':row['id'],
             'request_id':str(payload.request_id),'receipt_sha256':update_event['receipt_sha256'],
             'version_no':row['version_no']+1,'source_sha256':update_event['source_sha256'],
             'reason':payload.reason,'xml_artifact':artifact},commit=True)
        return response
    log_event(db,'record.template_edited',record['client_id'],current_user.id,request,{'record_id':record_id,'xml_artifact':artifact,'base_dataset_id':row['id'],'version_no':row['version_no']+1,'reason':payload.reason,'changes':changes,'goods_operations':[],'customs_form_id':fid,'presentation_profile_id':fid,'presentation_profile_source':presentation['source']})
    return get_template_draft(record_id,db,current_user)


class CustomsMessageIn(CustomsFormIn):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    base_dataset_id:int=Field(gt=0)
    reason:str=Field(min_length=3,max_length=500)

@router.get('/{record_id}/messages')
def customs_messages(record_id:int,db=Depends(get_db),current_user=Depends(get_current_user)):
    record,row,data,tree,can_edit=template_state(db,current_user,record_id)
    return {'record_id':record_id,'record_type':record['record_type'],'lrn':record['lrn'],'mrn':record['mrn'],
            'dataset_id':row['id'] if row else None,'can_prepare':_is_admin_or_manager(current_user) and not record['is_archived'],
            'items':data.get('metadata',{}).get('customs_message_drafts',[])}

@router.post('/{record_id}/messages')
def save_customs_message(record_id:int,payload:CustomsMessageIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    from copy import deepcopy
    from app.services.customs_forms import profile,inspect
    staff(current_user)
    if payload.preparation_source is not None:raise HTTPException(422,'Parengimo kilmė galima tik išsaugant naują juodraštį.')
    if {'goods_identity_v1','mif_item_invoice_v1','mif_non_insurance_costs_v1',FX_CONTEXT_KEY} & payload.model_fields_set:
        raise HTTPException(422,'Šio susijusio pranešimo MIF metaduomenys nepalaikomi.')
    if payload.import_source is not None:raise HTTPException(422,'Importo kilmė nurodoma tik išsaugant naują EX IE515 juodraštį.')
    record,row,data,tree,can_edit=template_state(db,current_user,record_id,lock=True)
    spec=profile(payload.profile_id)
    if spec.get('mode')!='related_message' or spec.get('direction')!='outgoing':raise HTTPException(422,'Šis tipas nėra patvirtintas vartotojo rengiamas pranešimas.')
    if record['is_archived']:raise HTTPException(409,'Archyvuotame įraše nauji pranešimai nerengiami.')
    if spec.get('record_type') and spec['record_type']!=record['record_type'] and not(spec['record_type']=='TR' and record['record_type']=='TIR'):raise HTTPException(422,'Pranešimo tipas neatitinka deklaracijos.')
    if not row:raise HTTPException(409,'Pirmiausia išsaugokite deklaracijos duomenų versiją.')
    report=inspect(payload.profile_id,payload.declaration)
    key=str(payload.request_id);items=data.get('metadata',{}).get('customs_message_drafts',[])
    old=next((x for x in items if x['request_id']==key),None)
    if old:
        if old['profile_id']!=payload.profile_id or old['declaration']!=payload.declaration:raise HTTPException(409,'Užklausa jau panaudota kitam pranešimui.')
        return customs_messages(record_id,db,current_user)
    if row['id']!=payload.base_dataset_id:raise HTTPException(409,'Yra naujesnė duomenų versija. Atnaujinkite kortelę.')
    if len(items)>=100:raise HTTPException(422,'Pasiekta 100 pranešimų juodraščių riba šiame įraše.')
    data=deepcopy(data);now=datetime.now(timezone.utc)
    item={'request_id':key,'profile_id':payload.profile_id,'message':spec['message'],'declaration':payload.declaration,'created_at':now.isoformat(),'created_by_user_id':current_user.id,'reason':payload.reason,'status':'draft','source_dataset_id':row['id'],'related_lrn':record['lrn'],'related_mrn':record['mrn']}
    data.setdefault('metadata',{})['customs_message_drafts']=[*items,item]
    # Preserve prior versions and declaration contents; the new version is a message draft.
    encoded=json.dumps(data,ensure_ascii=False,sort_keys=True)
    if len(encoded)>2000000:raise HTTPException(422,'Per didelė duomenų versija.')
    db.execute(text("""INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,status,created_at,created_by_user_id)
        VALUES(:rid,:ver,:data,:hash,'draft',:now,:uid)"""),{'rid':record_id,'ver':row['version_no']+1,'data':encoded,'hash':hashlib.sha256(encoded.encode()).hexdigest(),'now':now,'uid':current_user.id})
    artifact=persist_for_save(db,record_id,current_user.id)
    log_event(db,'record.template_edited',record['client_id'],current_user.id,request,{'record_id':record_id,'xml_artifact':artifact,'base_dataset_id':row['id'],'version_no':row['version_no']+1,'reason':payload.reason,'changes':[{'field':'Pranešimo juodraštis','before':None,'after':spec['message']}],'goods_operations':[],'customs_message_id':key})
    return customs_messages(record_id,db,current_user)


@router.post('/{record_id}/form/start')
def start_record_form(record_id:int,payload:CustomsFormIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    return _start_record_form(record_id,payload,request,db,current_user)


def _start_record_form(record_id:int,payload:CustomsFormIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user),_completion=None):
    from app.services.customs_forms import profile,inspect
    staff(current_user)
    if payload.preparation_source is not None:raise HTTPException(422,'Parengimo kilmė galima tik išsaugant naują juodraštį.')
    if payload.import_source is not None:raise HTTPException(422,'Importo kilmė nurodoma tik išsaugant naują EX IE515 juodraštį.')
    record,row,data,tree,_=template_state(db,current_user,record_id,lock=True)
    spec=profile(payload.profile_id)
    if spec.get('mode')!='new_declaration' or spec.get('record_type')!=record['record_type']:
        raise HTTPException(422,'Pasirinkite šios kortelės tipo deklaracijos formą.')
    early_editor_fields=_editor_fields(payload)
    if spec['id']!='ex-ie515-3.10' and early_editor_fields:
        raise HTTPException(422,'MIF prekės metaduomenys galimi tik EX IE515 formai.')
    from app.domain.preparation.form_operator_profiles import audit_binding
    audit_binding(db,current_user,request,payload.declaration,record_id=record_id)
    inspect(payload.profile_id,payload.declaration)
    try:cleaned=clean_tree(payload.declaration)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    status=form_representation_status(cleaned)
    editor_meta=_editor_meta(payload.profile_id,cleaned,payload)
    key=str(payload.request_id)
    if row:
        meta=data.get('metadata',{})
        if (meta.get('form_init_request_id')==key and meta.get('customs_form_id')==payload.profile_id
                and tree==cleaned and _editor_intent(metadata_present(meta))==_editor_intent(editor_meta)):
            if _completion is not None:
                _completion(record_id)
                log_event(db,'record.working_copy_archive_reconciled',record['client_id'],current_user.id,request,{'record_id':record_id})
            return get_template_draft(record_id,db,current_user)
        raise HTTPException(409,'Kortelė jau turi duomenų versiją. Atnaujinkite ir tęskite jos redagavimą.')
    if record['is_archived'] or record['mrn'] or record['status']!='draft':
        raise HTTPException(409,'Pradėti pildyti galima tik aktyvią tuščią juodraščio kortelę be MRN.')
    now=datetime.now(timezone.utc)
    data={'schema_version':'v1','record_type':record['record_type'],'parties':{'declarant':party(cleaned,'Declarant')},'goods_items':[],
          'metadata':{'template_review_required':True,'declaration_template':cleaned,'customs_form_id':payload.profile_id,'form_init_request_id':key,'source_name':f"Muitinės forma {spec['message']} v{spec['version']}"}}
    data['metadata'].update(editor_meta)
    if payload.xml_sender_role is not None:data['metadata']['xml_sender_role']=payload.xml_sender_role
    encoded=json.dumps(data,ensure_ascii=False,sort_keys=True)
    if len(encoded)>2000000:raise HTTPException(422,'Per didelis duomenų kiekis.')
    db.execute(text("""INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,status,created_at,created_by_user_id)
      VALUES(:rid,1,:data,:hash,'draft',:now,:uid)"""),{'rid':record_id,'data':encoded,'hash':hashlib.sha256(encoded.encode()).hexdigest(),'now':now,'uid':current_user.id})
    db.execute(text('UPDATE records SET declarant_snapshot_json=:party,updated_at=:now WHERE id=:rid'),{'party':json.dumps(party(cleaned,'Declarant'),ensure_ascii=False),'now':now,'rid':record_id})
    rep=party(cleaned,'Representative')
    db.execute(text("""INSERT INTO record_links(record_id,representative_name,representative_eori,representation_status,version,updated_at,updated_by_user_id)
      VALUES(:rid,:name,:eori,:status,1,:now,:uid) ON CONFLICT(record_id) DO UPDATE SET representative_name=:name,representative_eori=:eori,representation_status=:status,version=record_links.version+1,updated_at=:now,updated_by_user_id=:uid"""),{**rep,'status':status,'rid':record_id,'now':now,'uid':current_user.id})
    artifact=persist_for_save(db,record_id,current_user.id)
    if _completion is not None:_completion(record_id)
    log_event(db,'record.template_edited',record['client_id'],current_user.id,request,{'record_id':record_id,'xml_artifact':artifact,'version_no':1,'reason':'Pradėtas tuščios kortelės pildymas','changes':[],'goods_operations':[],'customs_form_id':payload.profile_id,
        'goods_identity_count':len(editor_meta.get('goods_identity_v1',[])), 'mif_item_invoice_count':len(editor_meta.get('mif_item_invoice_v1',[])),
        'mif_non_insurance_cost_line_count':len(editor_meta.get('mif_non_insurance_costs_v1',{}).get('lines',[])),
        'valuation_fx_context_v1':editor_meta.get(FX_CONTEXT_KEY)})
    return get_template_draft(record_id,db,current_user)
