"""Operator-saved exporter/MT snapshots and a fail-closed export boundary.

Draft editing remains possible. A checked archive entry is a technical workflow
prerequisite, never an assertion of legal representation or permission to send.
"""
from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import json
import re
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator
from sqlalchemy import text

from app.models.system_setting import SystemSetting
from app.services.audit import log_event_system

MAX_EVENTS = 500
MAX_HISTORY_BYTES = 2_000_000
PARTY_FIELDS = ('name','eori','country','city','street','postcode','role','active')
SCOPE = 'exporter_contract'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def fail(code, status=409):
    raise HTTPException(status, 'exporter_archive_' + code)


def clean(value):
    if value != value.strip() or re.search(r'[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]', value):
        raise ValueError('unsafe_text')
    return value


def uuid(value):
    if str(UUID(value)) != value:
        raise ValueError('uuid_required')
    return value


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class PartyFields(Strict):
    name: Annotated[StrictStr, Field(min_length=1,max_length=200)]
    eori: Annotated[StrictStr, Field(max_length=35)] = ''
    country: Annotated[StrictStr, Field(pattern=r'^([A-Z]{2})?$')] = ''
    city: Annotated[StrictStr, Field(max_length=100)] = ''
    street: Annotated[StrictStr, Field(max_length=200)] = ''
    postcode: Annotated[StrictStr, Field(max_length=35)] = ''
    role: Literal['sender','recipient','both'] = 'both'
    active: StrictBool = True
    _clean = field_validator('name','eori','country','city','street','postcode')(clean)


class Contract(Strict):
    mt_number: Annotated[StrictStr, Field(max_length=100)] = ''
    mt_date: Annotated[StrictStr, Field(max_length=10)] = ''
    valid_to: Annotated[StrictStr, Field(max_length=10)] | None = None
    _clean = field_validator('mt_number')(clean)

    @field_validator('mt_date','valid_to')
    @classmethod
    def dates(cls, value):
        if value not in ('',None) and date.fromisoformat(value).isoformat()!=value:
            raise ValueError('iso_date_required')
        return value


class SaveIn(Strict):
    request_id: StrictStr
    expected_revision: Annotated[StrictInt,Field(ge=0)]
    expected_party_version: Annotated[StrictInt,Field(ge=1)]
    party: PartyFields
    contract: Contract
    reason: Annotated[StrictStr,Field(min_length=3,max_length=1000)]
    _uuid = field_validator('request_id')(uuid)
    _reason = field_validator('reason')(clean)


class ConfirmIn(Strict):
    request_id: StrictStr
    expected_revision: Annotated[StrictInt,Field(ge=1)]
    expected_party_version: Annotated[StrictInt,Field(ge=1)]
    expected_party_sha256: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
    expected_contract_sha256: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
    reviewed: StrictBool
    reason: Annotated[StrictStr,Field(min_length=3,max_length=1000)]
    _uuid = field_validator('request_id')(uuid)
    _reason = field_validator('reason')(clean)
    @field_validator('reviewed')
    @classmethod
    def yes(cls,value):
        if value is not True:raise ValueError('explicit_review_required')
        return value


def lock(db, client):
    if db.get_bind().dialect.name == 'postgresql':
        db.execute(text('SELECT pg_advisory_xact_lock(694210,:cid)'), {'cid':client})


def key(client, party_id):
    uuid(party_id)
    return f'exporter_contract:{client}:{party_id}'


def archive_document_source(p):
    """Read the organization's MT reference without seeding or choosing a conflict.

    Equal legacy duplicate rows represent one reference; their physical rows are
    retained. A different number/date is an operator decision, never last-wins.
    """
    if p.get('archive_documents_invalid'):
        return None, ['mt_document_invalid']
    documents=p.get('archive_documents',[])
    if not documents:return None,['mt_document_missing']
    variants={(d['number'],d['date']) for d in documents}
    if len(variants)!=1:return None,['mt_document_ambiguous']
    number,day=next(iter(variants))
    contract={'mt_number':number,'mt_date':day,'valid_to':None}
    missing=[]
    if not number:missing.append('mt_document_number_missing')
    if not day:missing.append('mt_document_date_missing')
    return contract,missing


def archive_document_details(row):
    details=row.get('details_json') or {}
    try:details=json.loads(details) if isinstance(details,str) else deepcopy(details)
    except (TypeError,ValueError):fail('party_details_invalid')
    if not isinstance(details,dict):fail('party_details_invalid')
    return details


def sync_archive_document(row,contract):
    """Explicit MT Save updates its one logical reference, preserving other data."""
    details=archive_document_details(row)
    p=party_snapshot(row)
    _,errors=archive_document_source(p)
    if any(e in errors for e in ('mt_document_invalid','mt_document_ambiguous')):
        raise HTTPException(409,{'reason':'exporter_archive_document_conflict','blockers':errors,
            'message':'Organizacijos Dokumentai kortelėje patikslinkite skirtingus arba netaisyklingus 9L32 įrašus. Esami įrašai neperrašyti.'})
    rows=deepcopy(details.get('documents',[]))
    found=False
    for item in rows:
        if item.get('code')=='9L32':
            item.update(number=contract['mt_number'],date=contract['mt_date']);found=True
    if not found and (contract['mt_number'] or contract['mt_date']):
        if len(rows)>=100:fail('document_limit')
        rows.append({'code':'9L32','number':contract['mt_number'],'date':contract['mt_date'],'note':''})
    if rows or 'documents' in details:details['documents']=rows
    return details


def party_snapshot(row):
    result={k: bool(row[k]) if k=='active' else row[k] for k in ('id','client_id',*PARTY_FIELDS,'version')}
    # Linux archive extensions are preserved. Bind the complete details by
    # digest, not raw private contact/bank/guarantee fields in this MT workflow.
    if 'registry_kind' in row:
        details=archive_document_details(row)
        result.update(registry_kind=row['registry_kind'],organization_id=row.get('organization_id'),
                      registry_details_sha256=digest(details),name2=details.get('name2',''))
        if not isinstance(result['name2'],str):fail('party_details_invalid')
        documents=details.get('documents',[]);selected=[];invalid=not isinstance(documents,list)
        if isinstance(documents,list):
            for document in documents:
                if not isinstance(document,dict):invalid=True;continue
                if document.get('code')!='9L32':continue
                number,day=document.get('number',''),document.get('date','')
                try:
                    if not isinstance(number,str) or len(number)>100:raise ValueError('number')
                    clean(number)
                    if not isinstance(day,str) or (day and date.fromisoformat(day).isoformat()!=day):raise ValueError('date')
                    selected.append({'code':'9L32','number':number,'date':day})
                except (ValueError,TypeError):invalid=True
        result.update(archive_documents=selected,archive_documents_invalid=invalid)
    return result


def party(db, client, party_id, *, for_update=False):
    try:uuid(party_id)
    except ValueError:fail('party_not_found',404)
    suffix=' FOR UPDATE' if for_update and db.get_bind().dialect.name=='postgresql' else ''
    row=db.execute(text('SELECT * FROM declaration_parties WHERE id=:id AND client_id=:cid'+suffix),{'id':party_id,'cid':client}).mappings().first()
    if row is None:fail('party_not_found',404)
    return party_snapshot(row)


def ledger(db, client, party_id):
    row=db.get(SystemSetting,key(client,party_id),populate_existing=True)
    raw=row.value_json if row else None
    if raw is None:return row, {'version':1,'revision':0,'events':[]}
    try:
        assert type(raw) is dict and set(raw)=={'version','revision','events'}
        assert raw['version']==1 and type(raw['revision']) is int and raw['revision']==len(raw['events'])<=MAX_EVENTS
        assert len(json.dumps(raw).encode())<=MAX_HISTORY_BYTES
        previous=None; seen=set()
        for index,event in enumerate(raw['events'],1):
            assert event['revision']==index and event['client_id']==client and event['party_id']==party_id
            assert event['previous_receipt_sha256']==previous and event['receipt_sha256']==digest({k:v for k,v in event.items() if k!='receipt_sha256'})
            assert event['operation'] in ('save','confirm') and event['request']['request_id'] not in seen
            assert event['intent_sha256']==digest({'client_id':client,'actor_id':event['actor_id'],'party_id':party_id,'operation':event['operation'],'request':event['request']})
            previous=event['receipt_sha256'];seen.add(event['request']['request_id'])
    except (AssertionError,KeyError,TypeError,ValueError):fail('history_invalid')
    return row,deepcopy(raw)


def current(history):
    saved=next((e for e in reversed(history['events']) if e['operation']=='save'),None)
    confirmation=history['events'][-1] if history['events'] and history['events'][-1]['operation']=='confirm' else None
    return saved,confirmation


def blockers(p, saved, confirmed):
    result=[]
    if not p['active']:result.append('party_inactive')
    if p['role'] not in ('sender','both'):result.append('party_role_not_exporter')
    # Technical archive completeness. Postcode is conditional in the EX schema.
    for name in ('name','eori','country','city','street'):
        if not p[name]:result.append('missing_'+name)
    if p['eori'] and not re.fullmatch(r'[A-Z]{2}[!-~]{1,15}',p['eori']):result.append('eori_format')
    if p.get('registry_kind')=='representative':result.append('party_role_not_exporter')
    if (p.get('registry_kind')=='lt' and p['country']!='LT') or (p.get('registry_kind')=='foreign' and p['country'] in ('','LT')):
        result.append('party_registry_country_mismatch')
    source,source_errors=archive_document_source(p)
    result.extend(source_errors)
    if saved is None:return result+['mt_not_saved','operator_confirmation_required']
    contract=saved['request']['contract']
    if source and (source['mt_number']!=contract['mt_number'] or source['mt_date']!=contract['mt_date']):
        result.append('mt_document_contract_mismatch')
    if not contract['mt_number']:result.append('missing_mt_number')
    if not contract['mt_date']:result.append('missing_mt_date')
    today=datetime.now(ZoneInfo('Europe/Vilnius')).date()
    if contract['mt_date'] and date.fromisoformat(contract['mt_date'])>today:result.append('mt_date_in_future')
    if contract['valid_to']:
        if contract['valid_to']<contract['mt_date']:result.append('mt_date_range')
        if date.fromisoformat(contract['valid_to'])<today:result.append('mt_expired')
    if saved['party_sha256']!=digest(p):result.append('party_changed_since_save')
    if not confirmed or confirmed['party_sha256']!=digest(p) or confirmed['contract_sha256']!=digest(contract):result.append('operator_confirmation_required')
    return result


def response(db,client,actor,party_id,*,event=None,replayed=False):
    p=party(db,client,party_id);_,history=ledger(db,client,party_id);saved,confirmation=current(history)
    missing=blockers(p,saved,confirmation)
    contract=saved['request']['contract'] if saved else None
    archive_contract,archive_errors=archive_document_source(p)
    receipt=None if event is None else {k:event[k] for k in ('revision','intent_sha256','receipt_sha256')}|{'request_id':event['request']['request_id'],'operation':'exporter_contract_'+event['operation']}
    return {'contract_version':1,'scope':SCOPE,'client_id':client,'actor_id':actor,'party':p,'revision':history['revision'],
            'saved':deepcopy(contract),'archive_contract':archive_contract,'archive_document_blockers':archive_errors,
            'party_sha256':digest(p),'contract_sha256':digest(contract) if contract else None,
            'confirmed':not missing,'blockers':missing,'data_blockers':[b for b in missing if b!='operator_confirmation_required'],'can_edit':True,'operation_receipt':receipt,
            'changed':event is not None and not replayed,'replayed':replayed,
            'history':[{'revision':e['revision'],'operation':e['operation'],'actor_id':e['actor_id'],'recorded_at':e['recorded_at'],'receipt_sha256':e['receipt_sha256']} for e in history['events']]}


def write(db,client,actor,party_id,operation,payload):
    request=(SaveIn if operation=='save' else ConfirmIn).model_validate(payload).model_dump(mode='json')
    lock(db,client);p=party(db,client,party_id,for_update=True);row,history=ledger(db,client,party_id)
    intent=digest({'client_id':client,'actor_id':actor,'party_id':party_id,'operation':operation,'request':request})
    prior=next((e for e in history['events'] if e['request']['request_id']==request['request_id']),None)
    if prior:
        if prior['intent_sha256']!=intent:fail('request_reused')
        return response(db,client,actor,party_id,event=prior,replayed=True)
    if history['revision']!=request['expected_revision'] or p['version']!=request['expected_party_version']:fail('revision_changed')
    if history['revision']>=MAX_EVENTS:fail('history_limit')
    saved,confirmation=current(history)
    if operation=='save':
        fields=request['party']
        if (p.get('registry_kind')=='lt' and fields['country']!='LT') or (p.get('registry_kind')=='foreign' and fields['country'] in ('','LT')):
            raise HTTPException(409,{'reason':'exporter_archive_registry_kind_conflict','blockers':['party_registry_country_mismatch'],
                'message':'Šalies pakeitimas nesuderinamas su archyvo kortelės rūšimi. Pirmiausia patikslinkite įmonę bendrame archyve.'})
        contract=request['contract']
        original=db.execute(text('SELECT * FROM declaration_parties WHERE id=:id AND client_id=:cid'),{'id':party_id,'cid':client}).mappings().one()
        if 'details_json' not in original:fail('document_storage_unavailable')
        details=sync_archive_document(original,contract)
        if any(p[k]!=fields[k] for k in PARTY_FIELDS) or details!=archive_document_details(original):
            updated=db.execute(text('''UPDATE declaration_parties SET name=:name,eori=:eori,country=:country,city=:city,street=:street,
                postcode=:postcode,role=:role,active=:active,details_json=:details,version=version+1,updated_at=:now,updated_by=:actor
                WHERE id=:id AND client_id=:cid AND version=:version'''),
                {**fields,'details':json.dumps(details,ensure_ascii=False),'active':int(fields['active']),'now':datetime.now(timezone.utc),'actor':actor,'id':party_id,'cid':client,'version':p['version']})
            if updated.rowcount!=1:fail('revision_changed')
            p=party(db,client,party_id)
    else:
        if saved is None:fail('mt_not_saved')
        contract=saved['request']['contract']
        if request['expected_party_sha256']!=digest(p) or request['expected_contract_sha256']!=digest(contract):fail('source_changed')
        errors=[b for b in blockers(p,saved,None) if b!='operator_confirmation_required']
        if errors:raise HTTPException(409,{'reason':'exporter_archive_incomplete','blockers':errors,
            'message':'Pirmiausia užpildykite ir išsaugokite privalomus eksportuotojo bei MT sutarties duomenis.'})
    event={'revision':history['revision']+1,'operation':operation,'actor_id':actor,'client_id':client,'party_id':party_id,
           'recorded_at':datetime.now(timezone.utc).isoformat(),'request':request,'intent_sha256':intent,
           'party_sha256':digest(p),'contract_sha256':digest(contract),
           'previous_receipt_sha256':history['events'][-1]['receipt_sha256'] if history['events'] else None}
    event['receipt_sha256']=digest(event)
    updated_history={'version':1,'revision':event['revision'],'events':[*history['events'],event]}
    if len(json.dumps(updated_history).encode())>MAX_HISTORY_BYTES:fail('history_limit')
    if row is None:row=SystemSetting(key=key(client,party_id));db.add(row)
    row.value_json=updated_history;row.updated_by_user_id=actor
    db.flush()
    result=response(db,client,actor,party_id,event=event)
    log_event_system(db,'exporter_archive.'+operation,client_id=client,user_id=actor,
                     meta_dict={'party_id':party_id,'revision':event['revision'],'party_sha256':event['party_sha256'],
                                'contract_sha256':event['contract_sha256'],'receipt_sha256':event['receipt_sha256']})
    return result


def exporter_identity(tree):
    if not isinstance(tree,dict):return None
    meta=tree.get('metadata')
    if isinstance(meta,dict):tree=meta.get('declaration_template')
    if not isinstance(tree,dict) or tree.get('tag')!='Declaration':return None
    exporters=[n for n in tree.get('children',[]) if isinstance(n,dict) and n.get('tag')=='Exporter']
    if len(exporters)!=1:return None
    exporter=exporters[0]
    def leaf(node,tag):
        values=[n for n in node.get('children',[]) if isinstance(n,dict) and n.get('tag')==tag]
        if len(values)>1:raise ValueError('ambiguous_exporter')
        if not values:return ''
        if values[0].get('children') or not isinstance(values[0].get('text'),str):raise ValueError('invalid_exporter')
        return values[0]['text'].strip()
    try:
        addresses=[n for n in exporter.get('children',[]) if isinstance(n,dict) and n.get('tag')=='Address']
        if len(addresses)>1:return None
        address=addresses[0] if addresses else {'children':[]}
        result={'name':leaf(exporter,'name'),'eori':leaf(exporter,'identificationNumber'),'country':leaf(address,'country'),
                'city':leaf(address,'city'),'street':leaf(address,'streetAndNumber'),'postcode':leaf(address,'postcode')}
        if 'registry_snapshot' in exporter:
            snapshot=exporter['registry_snapshot']
            if not isinstance(snapshot,dict):return None
            result['registry_snapshot']=snapshot
        return result
    except (ValueError,TypeError):return None


def declaration_document_blockers(tree,contract):
    """Require the reviewed MT reference in the actual declaration, not metadata.

    The concrete IE515 schema supports shared shipment references or item
    references. The UI projects per item. A single correct shared reference is
    accepted for existing declarations; mixed/duplicate/wrong rows fail closed.
    Registry snapshots themselves are not emitted XML and never satisfy this.
    """
    if isinstance(tree,dict) and isinstance(tree.get('metadata'),dict):
        tree=tree['metadata'].get('declaration_template')
    def rows(node,tag):
        return [n for n in node.get('children',[]) if isinstance(n,dict) and n.get('tag')==tag] if isinstance(node,dict) else []
    shipments=rows(tree,'GoodsShipment')
    if len(shipments)!=1:return ['mt_document_projection_missing']
    shipment=shipments[0];items=rows(shipment,'GoodsItem')
    if not items:return ['mt_document_projection_missing']
    def references(parent):
        selected=[]
        for document in rows(parent,'SupportingDocument'):
            kinds=rows(document,'type')
            if any(n.get('text')=='9L32' for n in kinds):selected.append(document)
        return selected
    shared=references(shipment)
    groups=[references(item) for item in items]
    errors=[]
    if len(shared)>1 or any(len(group)>1 for group in groups) or (shared and any(groups)):
        errors.append('mt_document_projection_duplicate')
    if not shared and any(not group for group in groups):errors.append('mt_document_projection_missing')
    for document in shared+[d for group in groups for d in group]:
        for tag,expected in (('type','9L32'),('referenceNumber',contract['mt_number'])):
            leaves=rows(document,tag)
            if len(leaves)!=1 or leaves[0].get('children') or leaves[0].get('text')!=expected:
                errors.append('mt_document_projection_mismatch');break
        # DE12 03 011 000 is the end of validity, never the contract issue date.
        # Retain legacy nodes for explicit review; do not silently rewrite them.
        validity=rows(document,'dateOfValidity')
        expected=contract.get('valid_to') or ''
        if (len(validity)>1 or any(n.get('children') for n in validity)
                or (validity[0].get('text','') if validity else '')!=expected):
            errors.append('mt_document_validity_mismatch')
    return list(dict.fromkeys(errors))


def check(db,client,tree,*,actor=None,for_update=False):
    identity=exporter_identity(tree)
    result={'contract_version':1,'scope':'exporter_archive_check','client_id':client,'actor_id':actor,'changed':False,
            'ready':False,'party_id':None,'blockers':[],'binding':None}
    if not identity or not identity['eori']:
        result['blockers']=['exporter_not_identified'];return result
    if for_update:lock(db,client)
    suffix=' FOR UPDATE' if for_update and db.get_bind().dialect.name=='postgresql' else ''
    rows=db.execute(text('SELECT * FROM declaration_parties WHERE client_id=:cid AND eori=:eori'+suffix),{'cid':client,'eori':identity['eori']}).mappings().all()
    if len(rows)!=1:
        result['blockers']=['exporter_not_in_archive' if not rows else 'exporter_archive_ambiguous'];return result
    p=party_snapshot(rows[0]);result['party_id']=p['id']
    _,history=ledger(db,client,p['id']);saved,confirmation=current(history)
    missing=blockers(p,saved,confirmation)
    if saved:missing.extend(declaration_document_blockers(tree,saved['request']['contract']))
    # Archive labels can be longer than XML fields when the catalog permits
    # identification-only XML. Enforce XML lengths on emitted leaves only.
    if any(len(identity[k])>limit for k,limit in (('name',70),('city',35),('street',70),('postcode',17))):
        missing.append('party_ex_field_length')
    for k,v in identity.items():
        if k=='registry_snapshot':continue
        expected=' '.join(v for v in (p['name'],p.get('name2','')) if v) if k=='name' else p[k]
        if v and v!=expected:missing.append('exporter_'+k+'_mismatch')
    snapshot=identity.get('registry_snapshot')
    if snapshot is not None:
        if snapshot.get('id')!=p['id'] or snapshot.get('version')!=p['version']:
            missing.append('exporter_archive_snapshot_stale')
        if any(snapshot.get(k,'')!=p[k] for k in ('name','eori','country','city','street','postcode')):
            missing.append('exporter_archive_snapshot_mismatch')
        if 'registry_kind' in p and snapshot.get('registry_kind')!=p['registry_kind']:
            missing.append('exporter_archive_snapshot_mismatch')
        details=snapshot.get('details',{})
        if not isinstance(details,dict) or details.get('name2','')!=p.get('name2',''):
            missing.append('exporter_archive_snapshot_mismatch')
    result['blockers']=missing;result['ready']=not missing
    if not missing:result['binding']={'party_id':p['id'],'party_version':p['version'],'party_sha256':digest(p),
        'contract_revision':history['revision'],'contract_sha256':confirmation['contract_sha256'],'confirmation_receipt_sha256':confirmation['receipt_sha256']}
    return result


def require_exporter(db,client,tree,*,for_update=True):
    result=check(db,client,tree,for_update=for_update)
    if not result['ready']:raise HTTPException(409,{'reason':'exporter_archive_not_ready','blockers':result['blockers'],
        'message':'Įforminimas blokuojamas: užpildykite, išsaugokite ir patvirtinkite eksportuotojo archyvą bei MT sutartį.'})
    return result['binding']
