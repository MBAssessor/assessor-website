"""Explicit staff-operated EC lookup, tenant/CAS scoped; never updates registry/form."""
import os
from uuid import uuid4,UUID
import json,base64,hashlib
from typing import Annotated
from urllib.parse import urlsplit
from fastapi import APIRouter,Depends,HTTPException,Request,Response
from pydantic import BaseModel,ConfigDict,Field,StrictStr
from sqlalchemy import text
from app.core.deps import get_db,get_current_user
from app.api.v1.endpoints.record_templates import staff
from app.services.audit import log_event
from app.services import eori_ec
router=APIRouter()
HEADERS={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}
def fail(code,status):raise HTTPException(status,code,headers=HEADERS)
def enabled():return os.getenv('EORI_EC_LIVE_ENABLED','false').lower()=='true'
def information_result(value):
 # Informational indicators only. They never satisfy a declaration or representation gate.
 tested=value.get('state')=='official_response_received' and bool(value.get('results'))
 results=[{**r,'tested':bool(tested),'passed':bool(tested and r.get('provider_status_code')==0 and r.get('provider_status_description')=='Valid')} for r in value.get('results',[])]
 return {**value,'results':results,'tested':bool(tested),'passed':bool(tested and all(r['passed'] for r in results)),'informational_only':True,'blocks_declaration':False}
class PartyIn(BaseModel):
 model_config=ConfigDict(extra='forbid')
 party_id:StrictStr=Field(min_length=1,max_length=36)
 expected_version:int=Field(gt=0,strict=True)
 expected_eori:StrictStr=Field(min_length=3,max_length=17)
class CheckIn(BaseModel):
 model_config=ConfigDict(extra='forbid')
 parties:list[PartyIn]=Field(min_length=1,max_length=10)
 consent:bool=Field(strict=True)
class ManualIn(BaseModel):
 model_config=ConfigDict(extra='forbid')
 numbers:list[Annotated[StrictStr,Field(min_length=3,max_length=17)]]=Field(min_length=1,max_length=10)
 consent:bool=Field(strict=True)

def origin_required(request):
 origin=urlsplit(request.headers.get('origin',''));target=urlsplit(str(request.base_url))
 if (request.headers.get('x-eori-action')!='check' or origin.scheme not in ('http','https') or origin.scheme!=target.scheme or origin.netloc!=target.netloc or origin.path or origin.query or origin.fragment):fail('eori_origin_required',403)

@router.get('/eori/manual-capabilities')
def manual_capabilities(response:Response,current_user=Depends(get_current_user)):
 response.headers.update(HEADERS)
 return {'live_enabled':enabled(),'max_numbers_per_request':10,'local_requests_per_second':1,'official_page':eori_ec.WEB,'automatic_registry_status':False}


@router.get('/eori/case-information/{draft_id}')
def case_information(draft_id:int,response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
 staff(current_user);response.headers.update(HEADERS)
 from app.domain.declarations import attachment_packager as packages
 from app.services.eori_automation import inspect_information
 try:
  _,_,client_id=packages._context(db,draft_id,current_user.id,lock=False)
 except packages.DeclarationAttachmentAccessError:fail('eori_case_not_accessible',403)
 except packages.DeclarationAttachmentNotFoundError:fail('eori_case_not_found',404)
 return {'draft_id':draft_id,**inspect_information(db,client_id,draft_id=draft_id)}

@router.get('/eori/capabilities')
def capabilities(response:Response,current_user=Depends(get_current_user)):
 staff(current_user);response.headers.update(HEADERS)
 return {'live_enabled':enabled(),'max_numbers_per_request':10,'local_requests_per_second':1,'official_max_requests_per_second':100,'official_page':eori_ec.WEB,'automatic_registry_status':False}

def scoped(db,user,items):
 if len({p.party_id for p in items})!=len(items):fail('eori_duplicate_party',422)
 found=[]
 for p in items:
  r=db.execute(text('select id,version,eori from declaration_parties where id=:id and client_id=:cid and active=1'),{'id':p.party_id,'cid':user.client_id}).mappings().first()
  if not r:fail('eori_party_not_found',404)
  if r['version']!=p.expected_version or r['eori']!=p.expected_eori:fail('eori_party_changed',409)
  found.append(dict(r))
 try:eori_ec.numbers([r['eori'] for r in found])
 except ValueError:fail('eori_number_invalid',422)
 return found

def reserve(db,user,request,receipt,bindings):
 # Shared across processes/clients. One lookup start per second, much less than
 # the EC ceiling; future DDS2 providers must use the same 694211/0 lock.
 if not db.execute(text('select pg_try_advisory_xact_lock(694211,0)')).scalar():fail('eori_busy_retry_later',429)
 recent=db.execute(text("select exists(select 1 from audit_log where event_type in ('eori.ec.started','rex.ec.started','cd.ec.started','aeo.ec.started') and coalesce((meta_json::jsonb->>'reserved_at_db')::timestamptz,ts_utc at time zone 'UTC') > clock_timestamp() - interval '1 second')")).scalar()
 if recent:fail('eori_rate_limited',429)
 reserved=db.execute(text('select clock_timestamp()')).scalar().isoformat()
 log_event(db,'eori.ec.started',user.client_id,user.id,request,{'receipt_id':receipt,'source_url':eori_ec.ENDPOINT,'bindings':bindings,'reserved_at_db':reserved})

@router.post('/eori/check')
def check_eori(payload:CheckIn,request:Request,response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
 staff(current_user);response.headers.update(HEADERS)
 origin_required(request)
 if not payload.consent:fail('eori_explicit_lookup_required',422)
 bindings=scoped(db,current_user,payload.parties)
 return lookup(db,current_user,request,bindings,postcheck=lambda:scoped(db,current_user,payload.parties),mode='registry')

def lookup(db,current_user,request,bindings,postcheck=None,mode='manual'):
 if not enabled():return information_result({'state':'disabled','notice':'Informacinė patikra neįjungta. Numeriai neišsiųsti; darbas su deklaracija nestabdomas.','official_page':eori_ec.WEB,'sent':False})
 receipt=str(uuid4());reserve(db,current_user,request,receipt,bindings)
 try:
  result=eori_ec.check([r['eori'] for r in bindings])
 except eori_ec.EoriUnavailable:
  log_event(db,'eori.ec.unavailable',current_user.client_id,current_user.id,request,{'receipt_id':receipt,'source_url':eori_ec.ENDPOINT,'state':'unknown_not_invalid'})
  return information_result({'state':'unavailable','receipt_id':receipt,'notice':'NEPATIKRINTA: išorinė paslauga nepasiekiama arba atsakymas nepatikimas. Tai nereiškia, kad EORI negalioja. Darbas su deklaracija nestabdomas.','automatic_registry_status':False})
 try:
  if postcheck:postcheck()
 except HTTPException:
  log_event(db,'eori.ec.discarded_stale',current_user.client_id,current_user.id,request,{'receipt_id':receipt,'bindings':bindings,**result});raise
 result['lookup_mode']=mode
 result=information_result(result)
 log_event(db,'eori.ec.received',current_user.client_id,current_user.id,request,{'receipt_id':receipt,'bindings':bindings,**result})
 public={k:v for k,v in result.items() if k!='response_base64'}
 return {**public,'receipt_id':receipt,'notice':'Informacinis oficialios patikros atsakymas. Registro ir deklaracijos duomenys nepakeisti; ši patikra jų pildymo ar išsaugojimo neblokuoja.'}

@router.post('/eori/manual-check')
def manual_check(payload:ManualIn,request:Request,response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
 response.headers.update(HEADERS);origin_required(request)
 if not payload.consent:fail('eori_explicit_lookup_required',422)
 try:values=eori_ec.numbers(payload.numbers)
 except ValueError:fail('eori_number_invalid',422)
 # Public lookup only, not access to any other user's organisation records.
 return lookup(db,current_user,request,[{'eori':v,'source':'manual_input'} for v in values])

def own_receipt(db,user,receipt):
 row=db.execute(text("select meta_json from audit_log where event_type='eori.ec.received' and user_id=:uid and client_id is not distinct from :cid and meta_json::jsonb->>'receipt_id'=:receipt order by id"),{'uid':user.id,'cid':user.client_id,'receipt':str(receipt)}).scalars().all()
 if len(row)!=1:fail('eori_receipt_not_found',404)
 try:
  data=json.loads(row[0]);raw=base64.b64decode(data['response_base64'],validate=True)
  if hashlib.sha256(raw).hexdigest()!=data['response_sha256']:raise ValueError('digest')
 except (ValueError,KeyError,TypeError):fail('eori_receipt_integrity_failed',409)
 return data,raw

@router.get('/eori/checks')
def recent_receipts(response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
 response.headers.update(HEADERS)
 rows=db.execute(text("select meta_json from audit_log where event_type='eori.ec.received' and user_id=:uid and client_id is not distinct from :cid order by id desc limit 20"),{'uid':current_user.id,'cid':current_user.client_id}).scalars().all()
 items=[]
 for raw in rows:
  data=json.loads(raw);items.append(information_result({k:data[k] for k in ('receipt_id','retrieved_at','results','state')}))
 return {'items':items}

@router.get('/eori/checks/{receipt_id}')
def get_receipt(receipt_id:UUID,response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
 response.headers.update(HEADERS);data,_=own_receipt(db,current_user,receipt_id)
 fields=('receipt_id','state','provider_request_date','results','source_url','retrieved_at','response_sha256','automatic_registry_status','ready_for_submission','lookup_mode')
 return information_result({k:data[k] for k in fields if k in data})

@router.get('/eori/checks/{receipt_id}/response.xml')
def download_receipt(receipt_id:UUID,db=Depends(get_db),current_user=Depends(get_current_user)):
 data,raw=own_receipt(db,current_user,receipt_id)
 return Response(raw,media_type='application/xml',headers={**HEADERS,'Content-Disposition':f'attachment; filename="eori-{receipt_id}.xml"','X-Content-SHA256':data['response_sha256']})
