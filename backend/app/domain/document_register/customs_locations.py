"""Audited, client-scoped location choices and contractual suggestions, never submission."""
from copy import deepcopy
from datetime import date,datetime,timezone
from typing import Annotated,Literal
import re
from pydantic import Field,StrictBool,StrictInt,StrictStr,field_validator
from sqlalchemy import select,text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview,reviews,location_rules as rules,goods_locations
from app.domain.document_register.contracts import StrictContract,_uuid
from app.domain.preparation import clarifications,evidence
from app.models.system_setting import SystemSetting
from app.models.user import User
from app.models.inbound_message import InboundMessage
from app.services.customs_forms import profile,inspect

KEY='_document_customs_locations_v1'
SCOPE='document_customs_locations'
SHA=Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
Reason=Annotated[StrictStr,Field(min_length=3,max_length=1000)]
Target=Literal['goods_location','presentation_office','export_office','exit_office']
PROFILE='ex-ie515-3.10'

def fail(code):raise packages.DeclarationAttachmentConflictError('customs_locations_'+code)
def now():return datetime.now(timezone.utc).isoformat()
def normalized_reason(v):return rules.safe_text(v,1000)

class Context(StrictContract):
    reply_id: Annotated[StrictInt,Field(gt=0)]|None=None
    carrier: Annotated[StrictStr,Field(max_length=100)]=''
    transport_mode: Annotated[StrictStr,Field(max_length=32)]=''
    direction: Literal['EX']='EX'
    @field_validator('carrier','transport_mode')
    @classmethod
    def clean(cls,v):return rules.safe_text(v,100,True)

class ChoiceSource(StrictContract):
    kind:Literal['manual','candidate']
    candidate_id:SHA|None=None

class Choice(StrictContract):
    target:Target
    value:StrictStr|dict[str,StrictStr]
    source:ChoiceSource
    reason:Reason
    replace:StrictBool=False
    _reason=field_validator('reason')(normalized_reason)

class ApplyIn(StrictContract):
    request_id:StrictStr
    expected_revision:Annotated[StrictInt,Field(ge=0)]
    expected_source_fingerprint:SHA
    expected_settings_revision:Annotated[StrictInt,Field(ge=0)]
    context:Context=Field(default_factory=Context)
    choices:Annotated[list[Choice],Field(min_length=1,max_length=4)]
    reviewed:Literal[True]
    _uuid=field_validator('request_id')(_uuid)

class Rule(StrictContract):
    rule_id:StrictStr
    label:Annotated[StrictStr,Field(min_length=1,max_length=100)]
    carrier:Annotated[StrictStr,Field(min_length=1,max_length=100)]
    transport_mode:Annotated[StrictStr,Field(min_length=1,max_length=32)]
    direction:Literal['EX']
    valid_from:StrictStr
    valid_to:StrictStr
    enabled:StrictBool=False
    contract_reference:Reason
    values:dict[str,StrictStr|dict[str,StrictStr]]
    _uuid=field_validator('rule_id')(_uuid)

class DefaultsIn(StrictContract):
    request_id:StrictStr
    expected_revision:Annotated[StrictInt,Field(ge=0)]
    rules:Annotated[list[Rule],Field(max_length=20)]
    reason:Reason
    reviewed:Literal[True]
    _uuid=field_validator('request_id')(_uuid)
    _reason=field_validator('reason')(normalized_reason)

def _setting_key(client):return 'customs_location_defaults:'+str(client)

def _lock_settings(db,client):
    if db.get_bind().dialect.name=='postgresql':
        db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:key,0))'),{'key':_setting_key(client)})

def _ledger(raw,client,*,draft_id=None):
    if raw is None:return {'version':1,'revision':0,'entries':[]}
    if type(raw) is not dict or set(raw)!={'version','revision','entries'} or raw['version']!=1 or type(raw['entries']) is not list or raw['revision']!=len(raw['entries']) or len(raw['entries'])>40:fail('ledger_invalid')
    previous=None;seen=set()
    for revision,entry in enumerate(raw['entries'],1):
        if (entry.get('client_id')!=client or entry.get('revision')!=revision or entry.get('previous_receipt_sha256')!=previous or
            entry.get('receipt_sha256')!=packages._digest({k:v for k,v in entry.items() if k!='receipt_sha256'}) or
            (draft_id is not None and entry.get('draft_id')!=draft_id) or entry['request']['request_id'] in seen):fail('ledger_invalid')
        previous=entry['receipt_sha256'];seen.add(entry['request']['request_id'])
    reviews._bounded(raw);return deepcopy(raw)

def _settings(db,client):
    row=db.get(SystemSetting,_setting_key(client))
    ledger=_ledger(row.value_json if row else None,client)
    return row,ledger

def _selected(ledger):return deepcopy(ledger['entries'][-1]['selected']) if ledger['entries'] else {}

def _context_sources(db,draft,docs,client,context):
    # Caller has already locked/authorized the draft; use the same existing private-source gate.
    chunks=[];bindings=[]
    for identity,kind in [(draft.inbound_message_id,'inbound_email'),(context['reply_id'],'reply_email')]:
        if identity is None:continue
        try:body=clarifications.read_inbound_body(db,identity,client)
        except packages.DeclarationAttachmentError:
            if kind=='reply_email':raise
            bindings.append({'kind':kind,'unavailable':True});continue
        bindings.append({'kind':kind,'inbound_message_id':identity,'raw_sha256':body['raw_sha256']})
        chunks.append((body['body_text'],bindings[-1]))
    for doc in docs[:30]:
        try:review,_=preview._source(db,draft,doc,client)
        except (ValueError,OSError):bindings.append({'document_id':doc.id,'unavailable':True});continue
        bindings.append({'document_id':doc.id,'sha256':doc.sha256})
        for page in review['pages'][:20]:
            if page['text_available']:
                chunks.append((review['text'][page['start']:page['end']],{'kind':'document','document_id':doc.id,'page':page['page'],'original_sha256':doc.sha256,'page_start':page['start']}))
    return chunks,bindings

def _state(db,draft,docs,client,actor,context,*,entry=None,replayed=False):
    ledger=_ledger((draft.extracted_data or {}).get(KEY),client,draft_id=draft.id)
    _,settings=_settings(db,client)
    defaults=deepcopy(settings['entries'][-1]['request']['rules']) if settings['entries'] else []
    source=preview.inspect_register_in_session(db,draft_id=draft.id,actor_user_id=actor)
    chunks,bindings=_context_sources(db,draft,docs,client,context)
    _,place_ledger,places=goods_locations.in_session(db,client)
    fingerprint_basis={'source':source['source_fingerprint'],'sources':bindings,'context':context}
    place_binding=goods_locations.binding(place_ledger)
    # Preserve existing requests and fingerprints exactly until this client creates a register.
    if place_binding is not None:fingerprint_basis['goods_location_register']=place_binding
    fingerprint=packages._digest(fingerprint_basis)
    proposed=[]
    for content,binding in chunks:
        proposed.extend(rules.candidates(content,binding))
        if len(proposed)>=100:proposed=proposed[:100];break
    # A bare code answers a specific bound question, not every office field.
    # The original EML, question freshness and explicit reply selection remain gates.
    if context['reply_id'] is not None:
        ledger_view=clarifications._public(db,client,clarifications._ledger(draft),
            clarifications._source_fingerprint(draft,docs),
            context_source_fingerprint=clarifications._source_context_fingerprint(db,draft,docs,client),
            draft_id=draft.id)
        for question in ledger_view['items']:
            answer=question.get('answer') or {}
            if (question.get('effective_status') not in {'answer_received','answer_reviewed'}
                    or question.get('fields')!=['customs_office_of_exit']
                    or answer.get('inbound_message_id')!=context['reply_id']
                    or answer.get('binding')!='explicit_staff_selection'):
                continue
            code=answer.get('text','')
            if not rules.OFFICE.fullmatch(code):continue
            candidate={'target':'exit_office','value':code,'requires_review':True,
                'official_codes_verified':False,'source':{'kind':'reply_email',
                    'inbound_message_id':context['reply_id'],'question_id':question['id'],
                    'raw_sha256':answer['raw_eml_sha256'],'body_sha256':answer['body_sha256'],
                    'question_source_fingerprint':question['source_fingerprint'],
                    'raw_value':code,'quote':code,'rule':'bound_exit_question_exact_code_v1'}}
            candidate['candidate_id']=packages._digest(candidate)
            proposed.append(candidate)
            fingerprint_basis.setdefault('bound_exit_answers',[]).append(candidate['candidate_id'])
        fingerprint=packages._digest(fingerprint_basis)
    for rule in defaults:
        if rules.matching(rule,context):
            for target,value in rule['values'].items():
                item={'target':target,'value':value,'source':{'kind':'contract_default','rule_id':rule['rule_id'],'settings_revision':settings['revision'],'contract_reference':rule['contract_reference']}}
                item['candidate_id']=packages._digest(item);proposed.append(item)
    proposed.extend(goods_locations.candidates(place_ledger,places))
    selected=_selected(ledger)
    for item in proposed:item['conflicts_with_selected']=item['target'] in selected and selected[item['target']]['value']!=item['value']
    latest=ledger['entries'][-1] if ledger['entries'] else None
    current=not latest or (latest['request']['expected_source_fingerprint']==fingerprint and latest['request']['expected_settings_revision']==settings['revision'])
    if current:
        for target,choice in selected.items():
            if choice['source'].get('kind') in {'contract_default','goods_location_register'} and not any(c['target']==target and c['value']==choice['value'] and c['candidate_id']==choice['source'].get('candidate_id') for c in proposed):current=False
    user=db.get(User,actor)
    return {'contract_version':1,'scope':SCOPE,'draft_id':draft.id,'client_id':client,'actor_id':actor,
      'revision':ledger['revision'],'source_fingerprint':fingerprint,'settings_revision':settings['revision'],'context':context,
      'goods_location_register_revision':place_ledger['revision'],
      'selected':selected,'source_current':current,'candidates':proposed,'questions':rules.questions(selected,proposed),
      'defaults':defaults,'reply_candidates':[{'id':r.id,'subject':r.subject,'from_email':r.from_email,'received_at':r.received_at.isoformat() if r.received_at else None} for r in db.scalars(select(InboundMessage).where(InboundMessage.client_id==client).order_by(InboundMessage.id.desc()).limit(50))],'can_manage_defaults':user.role.name=='admin',
      'history':[{k:e[k] for k in ('revision','actor_id','recorded_at','receipt_sha256')} for e in ledger['entries']],
      'operation_receipt':_receipt(entry,'locations_apply') if entry else None,'replayed':replayed,'changed':entry is not None and not replayed,
      'ready_for_submission':False,'official_codes_verified':False}

def _receipt(entry,operation):return {k:entry[k] for k in ('revision','actor_id','receipt_sha256','intent_sha256')}|{'request_id':entry['request']['request_id'],'operation':operation}

def inspect_locations(draft_id,actor_id,context=None):
    context=Context.model_validate(context or {}).model_dump(mode='json')
    with packages.SessionLocal() as db:
        draft,docs,client=packages._context(db,draft_id,actor_id)
        return _state(db,draft,docs,client,actor_id,context)

def _entry(ledger,client,actor,request,**extra):
    item={'revision':ledger['revision']+1,'client_id':client,'actor_id':actor,'recorded_at':now(),'request':request,
      'intent_sha256':packages._digest({'client_id':client,'actor_id':actor,'request':request,**({'draft_id':extra['draft_id']} if 'draft_id' in extra else {})}),
      'previous_receipt_sha256':ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None,**extra}
    item['receipt_sha256']=packages._digest(item)
    return item

def apply_locations(draft_id,actor_id,payload):
    request=ApplyIn.model_validate(payload).model_dump(mode='json');reviews._bounded(request)
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name=='sqlite':db.execute(text('BEGIN IMMEDIATE'))
        draft,docs,client=packages._context(db,draft_id,actor_id);_lock_settings(db,client)
        ledger=_ledger((draft.extracted_data or {}).get(KEY),client,draft_id=draft.id)
        previous=next((e for e in ledger['entries'] if e['request']['request_id']==request['request_id']),None)
        if previous:
            if previous['intent_sha256']!=packages._digest({'client_id':client,'actor_id':actor_id,'request':request,'draft_id':draft_id}):fail('request_reused')
            try:
                with db.begin_nested():return _state(db,draft,docs,client,actor_id,request['context'],entry=previous,replayed=True)
            except (packages.DeclarationAttachmentError,SQLAlchemyError,OSError):
                return {'contract_version':1,'scope':SCOPE,'draft_id':draft_id,'client_id':client,'actor_id':actor_id,'revision':ledger['revision'],'source_current':False,'replayed':True,'changed':False,'operation_receipt':_receipt(previous,'locations_apply'),'ready_for_submission':False}
        if ledger['revision']!=request['expected_revision'] or ledger['revision']>=40:fail('revision_changed')
        state=_state(db,draft,docs,client,actor_id,request['context'])
        if state['source_fingerprint']!=request['expected_source_fingerprint'] or state['settings_revision']!=request['expected_settings_revision']:fail('source_changed')
        selected=state['selected'];targets=set()
        if not state['source_current'] and not set(selected).issubset({c['target'] for c in request['choices']}):fail('all_existing_choices_require_review')
        for choice in request['choices']:
            target=choice['target']
            if target in targets:raise ValueError('locations_duplicate_target')
            targets.add(target);value=rules.value(target,choice['value']);source=choice['source']
            if source['kind']=='candidate':
                candidate=next((c for c in state['candidates'] if c['candidate_id']==source['candidate_id'] and c['target']==target),None)
                if candidate is None or candidate['value']!=value:fail('candidate_changed')
                provenance=deepcopy(candidate['source'])|{'candidate_id':candidate['candidate_id']}
            else:
                provenance={'kind':'manual','actor_id':actor_id}
                if source['candidate_id'] is not None:
                    candidate=next((c for c in state['candidates'] if c['candidate_id']==source['candidate_id'] and c['target']==target),None)
                    if candidate is None:fail('candidate_changed')
                    provenance.update({'manual_completion_of_candidate_id':candidate['candidate_id'],'original_candidate_source':deepcopy(candidate['source'])})
            if target in selected and selected[target]['value']!=value and not choice['replace']:fail('selection_conflict')
            selected[target]={'value':value,'source':provenance,'reason':choice['reason']}
        item=_entry(ledger,client,actor_id,request,draft_id=draft_id,selected=selected)
        updated={'version':1,'revision':item['revision'],'entries':[*ledger['entries'],item]};reviews._bounded(updated)
        draft.extracted_data={**(draft.extracted_data or {}),KEY:updated};db.flush()
        # Sources/settings are checked again before audit and COMMIT; own ledger is excluded from source fingerprints.
        fresh=_state(db,draft,docs,client,actor_id,request['context'])
        if fresh['source_fingerprint']!=request['expected_source_fingerprint'] or fresh['settings_revision']!=request['expected_settings_revision']:fail('source_changed')
        fresh.update(operation_receipt=_receipt(item,'locations_apply'),changed=True,replayed=False)
        packages.log_event_system(db,'document_customs_locations_applied',client_id=client,user_id=actor_id,meta_dict={'draft_id':draft_id,'revision':item['revision'],'receipt_sha256':item['receipt_sha256']})
        db.commit()
        return fresh

def save_defaults(draft_id,actor_id,payload):
    request=DefaultsIn.model_validate(payload).model_dump(mode='json');reviews._bounded(request)
    seen=set()
    for rule in request['rules']:
        for name in ('label','carrier','transport_mode','contract_reference'):rules.safe_text(rule[name],1000)
        if date.fromisoformat(rule['valid_from'])>date.fromisoformat(rule['valid_to']):raise ValueError('locations_rule_dates')
        if rule['rule_id'] in seen or not rule['values'] or set(rule['values'])-set(rules.TARGETS):raise ValueError('locations_rule_invalid')
        seen.add(rule['rule_id']);rule['values']={k:rules.value(k,v) for k,v in rule['values'].items()}
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name=='sqlite':db.execute(text('BEGIN IMMEDIATE'))
        draft,_,client=packages._context(db,draft_id,actor_id)
        if db.get(User,actor_id).role.name!='admin':raise packages.DeclarationAttachmentAccessError('locations_defaults_admin_required')
        _lock_settings(db,client);row,ledger=_settings(db,client)
        previous=next((e for e in ledger['entries'] if e['request']['request_id']==request['request_id']),None)
        intent=packages._digest({'client_id':client,'actor_id':actor_id,'request':request})
        if previous:
            if previous['intent_sha256']!=intent:fail('request_reused')
            return _defaults_response(client,actor_id,ledger,previous,True)
        if ledger['revision']!=request['expected_revision'] or ledger['revision']>=40:fail('settings_revision_changed')
        item=_entry(ledger,client,actor_id,request)
        updated={'version':1,'revision':item['revision'],'entries':[*ledger['entries'],item]};reviews._bounded(updated)
        if row is None:row=SystemSetting(key=_setting_key(client));db.add(row)
        row.value_json=updated;row.updated_by_user_id=actor_id;db.flush()
        packages.log_event_system(db,'document_customs_location_defaults_saved',client_id=client,user_id=actor_id,meta_dict={'revision':item['revision'],'receipt_sha256':item['receipt_sha256']})
        db.commit();return _defaults_response(client,actor_id,updated,item,False)

def _defaults_response(client,actor,ledger,entry,replayed):return {'contract_version':1,'scope':'document_customs_location_defaults','client_id':client,'actor_id':actor,'revision':ledger['revision'],'rules':ledger['entries'][-1]['request']['rules'],'operation_receipt':_receipt(entry,'locations_defaults'),'replayed':replayed,'changed':not replayed,'ready_for_submission':False}

def augment_proposal(db,draft,docs,client,actor,proposal):
    """Only the existing current choices; defaults are never applied implicitly."""
    ledger=_ledger((draft.extracted_data or {}).get(KEY),client,draft_id=draft.id)
    if not ledger['entries']:return proposal
    _lock_settings(db,client)
    entry=ledger['entries'][-1];state=_state(db,draft,docs,client,actor,entry['request']['context'])
    if not state['source_current']:fail('projection_stale')
    from app.domain.preparation.declaration_proposal import _set_leaf
    spec=profile(PROFILE);tree=deepcopy(proposal['declaration']);mapped=[]
    for target,choice in state['selected'].items():
        values=rules.value(target,choice['value'])
        fields=[(rules.OFFICE_PATHS[target],values)] if target!='goods_location' else [(('GoodsShipment','Consignment','LocationOfGoods',*rules.GOODS_PATHS[k]),v) for k,v in values.items()]
        for path,value in fields:
            _set_leaf(tree,spec['tree'],path,value)
            mapped.append({'field':target,'path':'Declaration/'+'/'.join(path),'value':value,'choice':deepcopy(choice)})
    inspect(PROFILE,tree) # Partial declarations remain partial; this is structural catalog reuse only.
    proposal['declaration']=tree;proposal['location_fields']=mapped;proposal['inspection']=inspect(PROFILE,tree)
    proposal['location_binding']={'revision':ledger['revision'],'receipt_sha256':entry['receipt_sha256'],'source_fingerprint':state['source_fingerprint'],'settings_revision':state['settings_revision']}
    return proposal
