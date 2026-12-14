"""Named case authority and audited, version-bound blocked review requests.

There is no affirmative final-approval writer or authoritative coverage provider.
Granting authority never makes a declaration ready and never starts transport.
"""
from datetime import datetime,timezone
import json,re,unicodedata
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field,model_validator
from sqlalchemy import select,text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.models.user import User
from app.models.role import Role
from app.models.draft_document import DraftDocument
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import business_assessments as assessments,business_review,review_artifact

TABLE='preparation_final_authority_events'
CAPABILITY='preparation.final_approve'
MAX_EVENTS=500
SHA=r'^[0-9a-f]{64}$'
BASE_RECEIPT_KEYS=frozenset({'version','kind','draft_id','client_id','revision','request_id',
    'actor_id','target_user_id','recorded_at','intent_sha256','request'})
BLOCKED_RECEIPT_KEYS=frozenset({'outcome','approved','grant_revision','prerequisites_fingerprint',
    'record_id','dataset_id','binding_fingerprint','report_fingerprint','blockers'})

class AuthorityInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=False)
    request_id:str=Field(strict=True,min_length=36,max_length=36)
    expected_revision:int=Field(strict=True,ge=0,le=MAX_EVENTS)
    reason:str=Field(strict=True,min_length=3,max_length=1000)
    @model_validator(mode='before')
    @classmethod
    def portable(cls,value):
        def visit(item):
            if isinstance(item,str):
                try:item.encode('utf8')
                except UnicodeError:raise HTTPException(422,'final_authority_invalid_text')
            elif isinstance(item,dict):
                for key,child in item.items():visit(key);visit(child)
            elif isinstance(item,list):
                for child in item:visit(child)
        visit(value);return value
    @model_validator(mode='after')
    def literals(self):
        try:valid=str(UUID(self.request_id))==self.request_id
        except ValueError:valid=False
        if not valid:raise ValueError('canonical_request_uuid_required')
        if len(self.reason.strip())<3 or any(unicodedata.category(c).startswith('C') or c in '\u2028\u2029' for c in self.reason):
            raise ValueError('final_authority_reason_invalid')
        return self

class AuthorityChangeIn(AuthorityInput):
    target_user_id:int=Field(strict=True,gt=0)

class FinalApprovalRequestIn(AuthorityInput):
    record_id:int=Field(strict=True,gt=0)
    dataset_id:int=Field(strict=True,gt=0)
    expected_grant_revision:int=Field(strict=True,gt=0,le=MAX_EVENTS)
    expected_binding_fingerprint:str=Field(strict=True,pattern=SHA)
    expected_report_fingerprint:str=Field(strict=True,pattern=SHA)
    expected_prerequisites_fingerprint:str=Field(strict=True,pattern=SHA)
    reviewed_current_version:bool=Field(strict=True)
    @model_validator(mode='after')
    def reviewed(self):
        if self.reviewed_current_version is not True:raise ValueError('explicit_current_review_required')
        return self

def _conflict(code):raise packages.DeclarationAttachmentConflictError(code)
def _access():raise packages.DeclarationAttachmentAccessError('final_authority_access_denied')
def _enabled():return settings.PREPARATION_FINAL_AUTHORITY_ENABLED is True

def _table(db):
    if db.get_bind().dialect.name!='postgresql':_conflict('final_authority_postgresql_required')
    schema=db.execute(text('SELECT current_schema()')).scalar_one()
    if type(schema) is not str or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}',schema):_conflict('final_authority_schema_invalid')
    qualified=f'"{schema}"."{TABLE}"'
    if db.execute(text('SELECT to_regclass(:name)'),{'name':qualified}).scalar_one() is None:
        _conflict('final_authority_migration_required')
    return qualified

def _context(db,draft_id,actor_id,target_id=None):
    draft,docs,client_id=packages._context(db,draft_id,actor_id)
    ids=sorted({actor_id,target_id or actor_id})
    users=list(db.scalars(select(User).where(User.id.in_(ids)).order_by(User.id)
        .with_for_update(read=True).execution_options(populate_existing=True)))
    role_ids=sorted({u.role_id for u in users})
    list(db.scalars(select(Role).where(Role.id.in_(role_ids)).order_by(Role.id)
        .with_for_update(read=True).execution_options(populate_existing=True)))
    for user in users:db.expire(user,['role'])
    people={u.id:u for u in users};actor=people.get(actor_id);target=people.get(target_id or actor_id)
    if (not actor or not actor.is_active or actor.client_id!=client_id or not actor.role
            or actor.role.name not in {'admin','manager'}):_access()
    if target is None or target.client_id!=client_id:_access()
    return draft,docs,client_id,actor,target

def _events(db,table,draft_id,client_id):
    rows=db.execute(text(f'SELECT * FROM {table} WHERE draft_id=:d ORDER BY revision LIMIT {MAX_EVENTS+1}'),{'d':draft_id}).mappings().all()
    if len(rows)>MAX_EVENTS:_conflict('final_authority_limit')
    events=[]
    for revision,row in enumerate(rows,1):
        value=row['payload_json']
        if not isinstance(value,dict) or len(packages._json(value).encode('utf8'))>100_000:_conflict('final_authority_history_invalid')
        if (row['client_id']!=client_id or row['revision']!=revision or value.get('revision')!=revision
            or value.get('version')!=1 or value.get('draft_id')!=draft_id or value.get('client_id')!=client_id
            or value.get('kind') not in {'grant','revoke','approval_blocked'}
            or value.get('kind')!=row['event_kind'] or value.get('actor_id')!=row['actor_user_id']
            or value.get('target_user_id')!=row['target_user_id'] or value.get('request_id')!=str(row['request_id'])
            or value.get('intent_sha256')!=row['intent_sha256'] or packages._digest(value)!=row['receipt_sha256']):
            _conflict('final_authority_history_invalid')
        request=value.get('request')
        try:
            model=(FinalApprovalRequestIn if value['kind']=='approval_blocked' else AuthorityChangeIn).model_validate(request)
        except (ValueError,TypeError,HTTPException):_conflict('final_authority_history_invalid')
        if packages._digest(model.model_dump(mode='json'))!=packages._digest(request):_conflict('final_authority_history_invalid')
        blocked=value['kind']=='approval_blocked'
        expected_keys=BASE_RECEIPT_KEYS | (BLOCKED_RECEIPT_KEYS if blocked else frozenset())
        if (set(value)!=expected_keys or request['expected_revision']!=revision-1
                or request['request_id']!=value['request_id']
                or any(type(value.get(k)) is not int or value[k]<1 for k in
                       ('version','draft_id','client_id','revision','actor_id','target_user_id'))):
            _conflict('final_authority_history_invalid')
        try:
            timestamp=datetime.fromisoformat(value['recorded_at'])
            if timestamp.tzinfo is None or timestamp.utcoffset().total_seconds()!=0:raise ValueError()
        except (TypeError,ValueError,AttributeError):_conflict('final_authority_history_invalid')
        if blocked:
            grant=_grant(events,value['actor_id'])
            if (value['outcome']!='blocked' or value['approved'] is not False
                    or value['target_user_id']!=value['actor_id']
                    or not grant or grant['kind']!='grant'
                    or type(value['grant_revision']) is not int
                    or value['grant_revision']!=grant['revision']
                    or value['grant_revision']!=request['expected_grant_revision']
                    or any(value[k]!=request[v] for k,v in {
                        'record_id':'record_id','dataset_id':'dataset_id',
                        'binding_fingerprint':'expected_binding_fingerprint',
                        'report_fingerprint':'expected_report_fingerprint',
                        'prerequisites_fingerprint':'expected_prerequisites_fingerprint'}.items())
                    or type(value['blockers']) is not list or not 1<=len(value['blockers'])<=103
                    or any(type(code) is not str or not re.fullmatch(r'[a-z][a-z0-9_]{0,99}',code) for code in value['blockers'])
                    or value['blockers']!=sorted(set(value['blockers']))
                    or 'affirmative_final_approval_writer_unavailable' not in value['blockers']):
                _conflict('final_authority_history_invalid')
        elif value['target_user_id']!=request['target_user_id']:
            _conflict('final_authority_history_invalid')
        intent={'draft_id':draft_id,'client_id':client_id,'actor_id':value['actor_id'],'kind':value['kind'],'request':request}
        if packages._digest(intent)!=value['intent_sha256']:_conflict('final_authority_history_invalid')
        events.append(value)
    return events

def _grant(events,target):
    return next((e for e in reversed(events) if e['target_user_id']==target and e['kind'] in {'grant','revoke'}),None)

def _current(db,draft_id,actor_id):
    # Reuse the actual frozen-reader / assessment gate in this SAME transaction.
    artifact=review_artifact._read(db,draft_id,actor_id)
    report=business_review._inventory(artifact,draft_id)
    draft,docs,client_id=packages._context(db,draft_id,actor_id)
    ledger,latest=assessments._ledger(draft,client_id)
    assessments._verify_current_receipts(report,ledger,assessments._selected_originals(artifact,docs))
    return assessments._public_response(report,ledger,latest)['approval_prerequisites']

def _state(db,draft_id,client_id,actor,events,projection=None,projection_issue=None):
    grant=_grant(events,actor.id)
    active=bool(_enabled() and len(events)<MAX_EVENTS and grant and grant['kind']=='grant' and actor.is_active and actor.client_id==client_id
                and actor.role and actor.role.name in {'admin','manager'})
    history=[]
    for e in events:
        current=False
        if e['kind']=='approval_blocked' and projection and e['target_user_id']==actor.id and active:
            current=(e['grant_revision']==grant['revision'] and e['prerequisites_fingerprint']==projection['fingerprint'])
        history.append({'receipt':e,'historical_request_current':current,'approved':False})
    return {'scope':'case_named_final_preparation_authority','capability':CAPABILITY,'draft_id':draft_id,
        'client_id':client_id,'enabled':_enabled(),'revision':len(events),'active_for_actor':active,
        'grant_revision':grant['revision'] if grant else None,'can_record_request':active and projection is not None,
        'approval_prerequisites':projection,'projection_issue':projection_issue,'events':history,
        'affirmative_writer_available':False,'can_approve':False,'approved':False,
        'business_rules_checked':False,'ready_for_submission':False,'handoff':False,'handoff_available':False}

def inspect_final_authority(draft_id,actor_id):
    with packages.SessionLocal() as db:
        _,_,client_id,actor,_=_context(db,draft_id,actor_id)
        if not _enabled():return _state(db,draft_id,client_id,actor,[],projection_issue='final_authority_disabled')
        events=_events(db,_table(db),draft_id,client_id)
        try:projection=_current(db,draft_id,actor_id);issue=None
        except (packages.DeclarationAttachmentConflictError,packages.DeclarationAttachmentValidationError):
            projection=None;issue='final_review_not_current'
        return _state(db,draft_id,client_id,actor,events,projection,issue)

def _write(draft_id,actor_id,kind,raw):
    model=(FinalApprovalRequestIn if kind=='approval_blocked' else AuthorityChangeIn).model_validate(raw)
    request=model.model_dump(mode='json')
    with packages.SessionLocal() as db:
        _,docs,client_id,actor,target=_context(db,draft_id,actor_id,request.get('target_user_id'))
        if not _enabled():_conflict('final_authority_disabled')
        if kind!='approval_blocked' and actor.role.name!='admin':_access()
        table=_table(db);events=_events(db,table,draft_id,client_id)
        intent=packages._digest({'draft_id':draft_id,'client_id':client_id,'actor_id':actor_id,'kind':kind,'request':request})
        prior=db.execute(text(f'SELECT intent_sha256,draft_id,client_id,actor_user_id FROM {table} WHERE request_id=CAST(:r AS uuid)'),{'r':request['request_id']}).mappings().first()
        if prior:
            if (prior['draft_id']!=draft_id or prior['client_id']!=client_id or prior['actor_user_id']!=actor_id or prior['intent_sha256']!=intent):
                _conflict('final_authority_request_conflict')
            receipt=next((e for e in events if e['request_id']==request['request_id']),None)
            if receipt is None:_conflict('final_authority_history_invalid')
            return {'receipt':receipt,'replayed':True,'changed':False,'historical_acknowledgement':True,
                    'approved':False,'ready_for_submission':False,'handoff':False}
        if len(events)>=MAX_EVENTS:_conflict('final_authority_limit')
        if request['expected_revision']!=len(events):_conflict('final_authority_revision_stale')
        projection=None;grant=None
        if kind=='approval_blocked':
            grant=_grant(events,actor_id)
            if not grant or grant['kind']!='grant':_access()
            if grant['revision']!=request['expected_grant_revision']:_conflict('final_authority_grant_stale')
            list(db.scalars(select(DraftDocument).where(DraftDocument.id.in_([d.id for d in docs]))
                            .order_by(DraftDocument.id).with_for_update()))
            projection=_current(db,draft_id,actor_id)
            expected={'record_id':'record_id','dataset_id':'dataset_id','expected_binding_fingerprint':'binding_fingerprint',
                      'expected_report_fingerprint':'report_fingerprint','expected_prerequisites_fingerprint':'fingerprint'}
            if any(request[k]!=projection[v] for k,v in expected.items()):_conflict('final_approval_review_stale')
            fresh=_current(db,draft_id,actor_id)
            if packages._digest(fresh)!=packages._digest(projection):_conflict('final_approval_review_stale')
        elif kind=='grant' and (not target.is_active or not target.role or target.role.name not in {'admin','manager'}):_access()
        receipt={'version':1,'kind':kind,'draft_id':draft_id,'client_id':client_id,'revision':len(events)+1,
            'request_id':request['request_id'],'actor_id':actor_id,'target_user_id':target.id,
            'recorded_at':datetime.now(timezone.utc).isoformat(),'intent_sha256':intent,'request':request}
        if projection is not None:
            # Deliberate closed boundary: no fake positive authority/coverage provider.
            receipt.update({'outcome':'blocked','approved':False,'grant_revision':grant['revision'],
                'prerequisites_fingerprint':projection['fingerprint'],'record_id':projection['record_id'],
                'dataset_id':projection['dataset_id'],'binding_fingerprint':projection['binding_fingerprint'],
                'report_fingerprint':projection['report_fingerprint'],
                'blockers':sorted(set(projection['hard_blockers']+projection['prerequisites']+['affirmative_final_approval_writer_unavailable']))})
        try:
            db.execute(text(f'INSERT INTO {table} (draft_id,client_id,revision,request_id,event_kind,actor_user_id,target_user_id,intent_sha256,receipt_sha256,payload_json) '
                'VALUES (:d,:c,:v,CAST(:r AS uuid),:k,:a,:t,:i,:s,CAST(:p AS jsonb))'),
                {'d':draft_id,'c':client_id,'v':receipt['revision'],'r':request['request_id'],'k':kind,'a':actor_id,
                 't':target.id,'i':intent,'s':packages._digest(receipt),'p':packages._json(receipt)})
            packages.log_event_system(db,'preparation.final_'+('approval_blocked' if kind=='approval_blocked' else 'authority_'+kind),
                client_id=client_id,user_id=actor_id,meta_dict={'draft_id':draft_id,'target_user_id':target.id,
                    'request_id':request['request_id'],'revision':receipt['revision'],'receipt_sha256':packages._digest(receipt)})
        except IntegrityError as exc:
            raise packages.DeclarationAttachmentConflictError('final_authority_request_conflict') from exc
        return {'receipt':receipt,'replayed':False,'changed':True,'historical_acknowledgement':False,
                'approved':False,'ready_for_submission':False,'handoff':False}

def grant_final_authority(draft_id,actor_id,request):return _write(draft_id,actor_id,'grant',request)
def revoke_final_authority(draft_id,actor_id,request):return _write(draft_id,actor_id,'revoke',request)
def request_final_approval(draft_id,actor_id,request):return _write(draft_id,actor_id,'approval_blocked',request)
