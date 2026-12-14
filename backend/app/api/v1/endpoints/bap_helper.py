"""Device-scoped cookie sessions for the Windows BAP signer; no general API access."""
import hashlib
import io
import secrets
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, Form, File
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.api.v1.endpoints.bap_test_login import scoped, identity, guard, role, confirm, confirm_record_intent
from app.core.deps import get_db
from app.domain.bap import test_login, record_test as one_xml, automatic_response_read as auto_read
from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.user import User
from app.services.audit import log_event

router = APIRouter(prefix='/admin/bap-cert-requests')
COOKIE = 'assessor_session'

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def event(db, request, user, rid, action):
    log_event(db=db, request=request, user_id=user.id, client_id=user.client_id,
              event_type='bap_user_cert.helper_' + action, meta_dict={'request_id': rid})

def locked(db, rid):
    row = db.execute(select(BapUserCertRequest).where(BapUserCertRequest.id == rid,
        BapUserCertRequest.archived_at.is_(None)).execution_options(populate_existing=True).with_for_update()).scalar_one_or_none()
    if not row: raise HTTPException(404, 'Prašymas nerastas.')
    return row

def auth(db, request, rid):
    guard(request)
    row = locked(db, rid)
    helper = (row.generation_meta_json or {}).get('signer_helper') or {}
    token = request.cookies.get(COOKIE, '')
    if (not token or helper.get('expires_at', 0) <= time.time()
        or not secrets.compare_digest(helper.get('session_hash', ''), digest(token))):
        raise HTTPException(401, 'Pagalbininką reikia susieti iš naujo.')
    user = db.execute(select(User).options(joinedload(User.role)).where(User.id == helper.get('user_id'))).scalar_one_or_none()
    if not user or not user.is_active or user.client_id != row.client_id or user.role.name not in ('admin','manager'):
        raise HTTPException(403, 'Susiejimas nebegalioja.')
    _, thumb = identity(row)
    if helper.get('thumbprint') != thumb: raise HTTPException(409, 'Pasikeitė sertifikatas; susiekite iš naujo.')
    return row, helper, user

class PairIn(BaseModel):
    code: str = Field(min_length=20, max_length=128)
    device_name: str = Field(min_length=1, max_length=100)
    thumbprint: str = Field(pattern=r'^[A-Fa-f0-9]{40}$')

class ResultIn(BaseModel):
    challenge_id: str = Field(min_length=24, max_length=24)
    signed_xml: str | None = Field(default=None, max_length=65536)
    error: str | None = Field(default=None, pattern=r'^(CERT_UNAVAILABLE|SIGN_FAILED)$')

def expire_record_job(row, db):
    meta=row.generation_meta_json or {};j=meta.get('signer_job') or {}
    if j.get('purpose') in one_xml.PURPOSES and j.get('expires_at',0)<=time.time() and ('ticket' in j or j.get('status') in {'queued','signing'}):
        j={k:v for k,v in j.items() if k!='ticket'};j['status']='expired'
        row.generation_meta_json={**meta,'signer_job':j};db.commit()


@router.get('/{request_id}/helper/status')
def status(request_id: int, db=Depends(get_db), user=Depends(role)):
    row = scoped(db,user,request_id,True)
    expire_record_job(row,db)
    row = scoped(db,user,request_id,True)
    meta = row.generation_meta_json or {}; h = meta.get('signer_helper') or {}; j = meta.get('signer_job') or {}
    owned = h.get('user_id') == user.id
    connected = owned and h.get('expires_at',0)>time.time() and time.time()-h.get('last_seen',0)<45
    state = j.get('status') if j.get('user_id') == user.id else None
    if state in ('queued','signing','confirming') and j.get('expires_at',0)<time.time(): state='expired'
    record_result = None
    if owned and j.get('purpose') in one_xml.PURPOSES:
        c=bound_job(row,j,user,request_id)
        context=one_xml.ManualIntent(db,None,user,request_id)
        context.sid=j['submission_id'];context.purpose=j['purpose'];context.purpose_hash=j['binding_sha256']
        _,_,intent_state=context.locked()
        label = (intent_state.get('latest_read') or {}).get('state') if j['purpose']=='record_read' else intent_state.get('phase')
        result=context.public_result({'state':label or intent_state.get('phase')})
        public_fields={'transport_submission_id','record_submission_id','record_id','dataset_id','dataset_version','state','delivery','recording','document_outcome','attempt_ref','doc_id','response_doc_id','xml_sha256','retryable','xml_source','download_filename','artifact_id','purpose','latest_read'}
        record_result={k:v for k,v in result.items() if k in public_fields}
    return {'record_result':record_result,'connected':connected, 'paired':owned and h.get('expires_at',0)>time.time(),
            'device_name':h.get('device_name') if owned else None, 'job_status':state,
            'last_error':j.get('error') if j.get('user_id') == user.id else None,
            'last_seen':h.get('last_seen') if owned else None}

@router.post('/{request_id}/helper/pair-code')
def pair_code(request_id: int, request: Request, db=Depends(get_db), user=Depends(role)):
    guard(request);row=scoped(db,user,request_id,True);meta,thumb=identity(row)
    code=secrets.token_urlsafe(24)
    row.generation_meta_json={**meta,'signer_pair':{'hash':digest(code),'expires_at':time.time()+300,'user_id':user.id,'thumbprint':thumb}}
    db.commit();event(db,request,user,request_id,'pair_code_created')
    return Response(__import__('json').dumps({'code':code,'thumbprint':thumb,'expires_in':300}),media_type='application/json',headers={'Cache-Control':'no-store'})

@router.post('/{request_id}/helper/pair')
def pair(request_id: int, payload: PairIn, request: Request, response: Response, db=Depends(get_db)):
    guard(request);row=locked(db,request_id);meta,thumb=identity(row);p=meta.get('signer_pair') or {}
    if p.get('expires_at',0)<time.time() or not secrets.compare_digest(p.get('hash',''),digest(payload.code)) or payload.thumbprint.upper()!=thumb:
        raise HTTPException(401,'Kodas netinkamas arba pasibaigęs.')
    user=db.execute(select(User).options(joinedload(User.role)).where(User.id==p.get('user_id'))).scalar_one_or_none()
    if not user or not user.is_active or user.client_id!=row.client_id or user.role.name not in ('admin','manager'):
        raise HTTPException(403,'Susiejimas neleidžiamas.')
    retained_job=auto_read.before_pair_change(db,row)
    meta=row.generation_meta_json or {}
    token=secrets.token_urlsafe(32)
    row.generation_meta_json={**meta,'signer_pair':{},'signer_job':retained_job,'signer_helper':{
        'session_hash':digest(token),'user_id':user.id,'thumbprint':thumb,'device_name':payload.device_name,
        'expires_at':time.time()+7*86400,'last_seen':time.time()}}
    db.commit();event(db,request,user,request_id,'paired')
    # This token is intentionally NOT a sessions-table token; all general API routes reject it.
    response.set_cookie(COOKIE,token,httponly=True,secure=True,samesite='strict',max_age=7*86400,
                        path=f'/api/admin/bap-cert-requests/{request_id}/helper')
    response.headers['Cache-Control']='no-store'
    return {'paired':True}

@router.post('/{request_id}/helper/disconnect')
def disconnect(request_id: int, request: Request, db=Depends(get_db), user=Depends(role)):
    guard(request);row=scoped(db,user,request_id,True)
    retained_job=auto_read.before_pair_change(db,row)
    row.generation_meta_json={**row.generation_meta_json,'signer_helper':{},'signer_pair':{},'signer_job':retained_job}
    db.commit();event(db,request,user,request_id,'disconnected');return {'disconnected':True}

@router.post('/{request_id}/helper/start')
def start(request_id: int, request: Request, refresh_messages: bool=False, db=Depends(get_db), user=Depends(role), *, purpose: str='login_only', intent: str | None=Form(None), xml_file: UploadFile | None=File(None)):
    guard(request);row=scoped(db,user,request_id,True);meta,thumb=identity(row);h=meta.get('signer_helper') or {};old=meta.get('signer_job') or {}
    if purpose == 'record_submit':
        one_xml.enabled()
        if refresh_messages:
            raise HTTPException(422, 'BAP_ONE_XML_REFRESH_OUT_OF_SCOPE')
        parsed = one_xml.parse_intent(purpose, intent)
        one_xml.exact_form(request, {'intent'} if parsed.source == 'archive_artifact' else {'intent','xml_file'})
        context = one_xml.ManualIntent(db, request, user, request_id)
        replay = context.replay_submit(parsed)
        if replay is not None:
            return replay
    if purpose == 'record_read':
        one_xml.enabled()
        if refresh_messages:
            raise HTTPException(422, 'BAP_ONE_XML_REFRESH_OUT_OF_SCOPE')
        parsed = one_xml.parse_intent(purpose, intent)
        one_xml.exact_form(request, {'intent'})
        context = one_xml.ManualIntent(db, request, user, request_id)
        replay = context.replay_read(parsed)
        if replay is not None:
            return replay
    one_xml.block_legacy(row)
    if h.get('user_id')!=user.id or h.get('expires_at',0)<time.time() or time.time()-h.get('last_seen',0)>45:
        raise HTTPException(409,'Windows pagalbininkas neprisijungęs. Paleiskite arba susiekite jį.')
    if old.get('status') in ('queued','signing','confirming') and old.get('expires_at',0)>time.time():
        raise HTTPException(409,'Ankstesnė pasirašymo užduotis dar vykdoma.')
    if time.time()-(meta.get('test_login_challenge') or {}).get('created_at',0)<15:
        raise HTTPException(429,'Palaukite 15 sekundžių.')
    if purpose == 'record_submit':
        one_xml.enabled()
        if refresh_messages:
            raise HTTPException(422, 'BAP_ONE_XML_REFRESH_OUT_OF_SCOPE')
        parsed = one_xml.parse_intent(purpose, intent)
        archive = parsed.source == 'archive_artifact'
        one_xml.exact_form(request, {'intent'} if archive else {'intent', 'xml_file'})
        if not archive and not hasattr(xml_file, 'file'):
            raise HTTPException(422, 'BAP_ONE_XML_FILE_REQUIRED')
        context = one_xml.ManualIntent(db, request, user, request_id)
        try:
            if archive:
                return context.prepare_archive_submit(parsed)
            return context.prepare_submit(parsed, xml_file.file.read(1_048_577), delivery='helper')
        except HTTPException as exc:
            pre_start=context.sid is None and not context.commit_attempted
            context.abort_before_commit()
            if archive and pre_start:
                detail=exc.detail if isinstance(exc.detail,dict) else {'code':str(exc.detail),'message':str(exc.detail)}
                raise HTTPException(exc.status_code,{**detail,'state':'NOT_STARTED','auth_started':False,'submit_attempted':False}) from None
            raise
        except one_xml.RecordingFailure:
            return Response(content='{"detail":"BAP_RECORD_PREPARATION_COMMIT_UNKNOWN"}', status_code=503, media_type='application/json', headers={'Cache-Control':'no-store'})
        except Exception:
            context.abort_before_commit()
            raise
    if purpose == 'record_read':
        try:
            return context.prepare_read(parsed, delivery='helper')
        except one_xml.RecordingFailure:
            raise HTTPException(503, 'BAP_RECORD_PREPARATION_COMMIT_UNKNOWN') from None
        except Exception:
            context.abort_before_commit()
            raise
    if purpose != 'login_only' or isinstance(intent, str) or hasattr(xml_file, 'file'):
        raise HTTPException(422, 'BAP_HELPER_PURPOSE_INVALID')
    try: ticket=test_login.initiate()
    except test_login.LoginError as exc: raise HTTPException(502,str(exc)) from exc
    cid=secrets.token_hex(12);expires=time.time()+120
    row.generation_meta_json={**meta,'test_login_error':None,
        'test_login_challenge':{'id':cid,'user_id':user.id,'ticket_hash':digest(ticket),'thumbprint':thumb,
            'created_at':time.time(),'expires_at':expires,'refresh_messages':refresh_messages},
        'signer_job':{'id':cid,'user_id':user.id,'ticket':ticket,'thumbprint':thumb,'expires_at':expires,'status':'queued'}}
    db.commit();event(db,request,user,request_id,'queued');return {'queued':True}

def bound_job(row, job, user, request_id):
    c = (row.generation_meta_json or {}).get('test_login_challenge') or {}
    if (job.get('purpose') not in one_xml.PURPOSES or c.get('purpose') != job.get('purpose')
        or job.get('id') != c.get('id') or job.get('user_id') != user.id
        or job.get('client_id') != user.client_id or job.get('bap_request_id') != request_id
        or c.get('client_id') != user.client_id or c.get('bap_request_id') != request_id
        or c.get('user_id') != user.id or job.get('thumbprint') != c.get('thumbprint')
        or job.get('submission_id') != c.get('submission_id')
        or job.get('record_submission_id') != c.get('record_submission_id')
        or job.get('binding_sha256') != c.get('binding_sha256')
        or job.get('submission_binding_sha256') != c.get('submission_binding_sha256')):
        raise HTTPException(409, 'BAP_RECORD_HELPER_BINDING_MISMATCH')
    return c


@router.post('/{request_id}/helper/next')
def next_job(request_id: int, request: Request, response: Response, db=Depends(get_db)):
    row,h,user=auth(db,request,request_id);expire_record_job(row,db);row=locked(db,request_id);meta=row.generation_meta_json;j=meta.get('signer_job') or {};result=None
    if (meta.get('test_login_challenge') or {}).get('purpose') in one_xml.PURPOSES and j.get('purpose')!=(meta.get('test_login_challenge') or {}).get('purpose'):
        raise HTTPException(409,'BAP_ONE_XML_PURPOSE_MISMATCH')
    if j.get('purpose') in one_xml.PURPOSES:
        c=bound_job(row,j,user,request_id)
        if j.get('status')=='queued' and (c.get('used') or c.get('phase')!='SIGNING'):
            raise HTTPException(409,'BAP_RECORD_HELPER_CHALLENGE_CONSUMED')
    if j.get('user_id')==user.id and j.get('status')=='queued' and j.get('expires_at',0)>time.time():
        if not auto_read.helper_claim(db,row,user):
            response.headers['Cache-Control']='no-store'
            return None
        # Claim commits its audit; refresh the current JSON before job update.
        row=locked(db,request_id);meta=row.generation_meta_json;h=meta.get('signer_helper') or {};j=meta.get('signer_job') or {}
        result={k:j[k] for k in ('id','ticket','thumbprint','expires_at')}
        j={k:v for k,v in j.items() if k!='ticket'};j['status']='signing'
    elif j.get('expires_at',0)<time.time() and j.get('status') in ('queued','signing','confirming'):
        j={k:v for k,v in j.items() if k!='ticket'};j['status']='expired'
    row.generation_meta_json={**meta,'signer_helper':{**h,'last_seen':time.time()},'signer_job':j}
    db.commit();response.headers['Cache-Control']='no-store';return result

@router.post('/{request_id}/helper/result')
def result(request_id: int, payload: ResultIn, request: Request, db=Depends(get_db)):
    row,h,user=auth(db,request,request_id);expire_record_job(row,db);row=locked(db,request_id);j=row.generation_meta_json.get('signer_job') or {}
    c = row.generation_meta_json.get('test_login_challenge') or {}
    if j.get('purpose') in one_xml.PURPOSES:
        c=bound_job(row,j,user,request_id)
        if j.get('id')!=payload.challenge_id or j.get('status')!='signing' or j.get('expires_at',0)<=time.time() or c.get('expires_at',0)<=time.time() or c.get('used') or c.get('phase')!='SIGNING':
            raise HTTPException(409,'BAP_RECORD_HELPER_RESULT_CONFLICT')
        if payload.error or not payload.signed_xml:
            if c.get('automatic'):
                auto_read.helper_failure(db,row,user,payload.error or 'SIGN_FAILED')
                return {'status':'failed','error':payload.error or 'SIGN_FAILED'}
            raise HTTPException(422,'BAP_RECORD_HELPER_SIGNATURE_REQUIRED')
        # This internal entry is authenticated by helper cookie, original actor,
        # BAP/client/cert and the server-owned job binding. No HTTP form spoofing.
        j={k:v for k,v in j.items() if k!='ticket'};j['status']='confirming'
        row.generation_meta_json={**row.generation_meta_json,'signer_job':j}
        db.flush()
        try:
            response=confirm_record_intent(request_id,request,payload.signed_xml.encode(),c['id'],c['binding_sha256'],db,user)
        except HTTPException as exc:
            # A durable pre-submit auth failure has already committed its
            # terminal proof. Reflect that terminal state in helper metadata;
            # never turn another error/uncertain confirmation into "failed".
            if exc.detail == 'BAP_ONE_XML_AUTH_FAILED_PRE_SUBMIT':
                db.expire_all();row=scoped(db,user,request_id,True)
                closed=(row.generation_meta_json or {}).get('test_login_challenge') or {}
                current=(row.generation_meta_json or {}).get('signer_job') or {}
                if current.get('id') == payload.challenge_id and closed.get('id') == payload.challenge_id and closed.get('phase') == 'FAILED':
                    current={k:v for k,v in current.items() if k!='ticket'};current['status']='failed'
                    row.generation_meta_json={**row.generation_meta_json,'signer_job':current};db.commit()
            raise
        db.expire_all();row=scoped(db,user,request_id,True);current=row.generation_meta_json.get('signer_job') or {}
        if current.get('id')==payload.challenge_id:
            current={k:v for k,v in current.items() if k!='ticket'};current['status']='done' if response.status_code==200 else 'failed'
            row.generation_meta_json={**row.generation_meta_json,'signer_job':current};db.commit()
        return response
    if c.get('purpose') in one_xml.PURPOSES:
        raise HTTPException(409, 'BAP_ONE_XML_PURPOSE_MISMATCH')
    if j.get('id')!=payload.challenge_id or j.get('user_id')!=user.id or j.get('status')!='signing' or j.get('expires_at',0)<time.time():
        raise HTTPException(409,'Užduotis nebegalioja.')
    if payload.error:
        row.generation_meta_json={**row.generation_meta_json,'signer_job':{**j,'status':'failed','error':payload.error}}
        db.commit();event(db,request,user,request_id,'failed');return {'status':'failed'}
    if not payload.signed_xml: raise HTTPException(422,'Trūksta parašo.')
    row.generation_meta_json={**row.generation_meta_json,'signer_job':{**j,'status':'confirming','expires_at':time.time()+180}}
    db.commit()
    # Existing confirmation checks signature, one-use challenge, certificate and customs identity.
    try:
        output=confirm(request_id,request,UploadFile(filename='signed.xml',file=io.BytesIO(payload.signed_xml.encode())),db,user)
    except HTTPException:
        db.rollback();row=scoped(db,user,request_id,True)
        if (row.generation_meta_json.get('signer_job') or {}).get('id')==payload.challenge_id:
            row.generation_meta_json={**row.generation_meta_json,'signer_job':{**j,'status':'failed','error':'Patikra nepavyko. Pradėkite iš naujo.'}}
            db.commit()
        raise
    row=scoped(db,user,request_id,True)
    if (row.generation_meta_json.get('signer_job') or {}).get('id')==payload.challenge_id:
        row.generation_meta_json={**row.generation_meta_json,'signer_job':{**j,'status':'done'}};db.commit()
    event(db,request,user,request_id,'completed');return {'status':'done','result':output}

@router.get('/{request_id}/helper/download')
def download(request_id: int, db=Depends(get_db), user=Depends(role)):
    row=scoped(db,user,request_id);_,thumb=identity(row)
    folder=Path(__file__).parents[3]/'domain'/'bap'
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
        for name in ('AssessorSigner.ps1','InstallSigner.ps1'):
            content=(folder/name).read_text(encoding='utf-8-sig').replace('__REQUEST_ID__',str(request_id)).replace('__THUMBPRINT__',thumb)
            z.writestr(name,b'\xef\xbb\xbf'+content.encode())
        z.writestr('1_IDIEGTI.cmd','@echo off\r\nif not exist "%~dp0InstallSigner.ps1" (\r\necho Isskleiskite visa ZIP.\r\npause\r\nexit /b 1\r\n)\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0InstallSigner.ps1"\r\npause\r\n')
        z.writestr('SKAITYTI.txt','Vienkartinis diegimas: isskleiskite ZIP ir paleiskite 1_IDIEGTI.cmd. Suveskite puslapyje parodyta susiejimo koda. Privatus raktas lieka CurrentUser/My.\r\nPagalbininkas paleidziamas prisijungus prie Windows. Susiejimas galioja 7 dienas; naujam susiejimui paleiskite darbalaukio nuoroda Susieti Web Assessor.\r\nAtsieti galima Web Assessor puslapyje. Pasalinti: istrinkite savo Startup ir Desktop Web Assessor nuorodas bei LocalAppData/WebAssessorSigner aplanka, sustabde jo procesa.\r\n')
    return Response(output.getvalue(),media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="WebAssessorSigner_{request_id}.zip"','Cache-Control':'no-store'})


@router.get('/{request_id}/response-read-settings')
def response_read_settings(request_id: int, response: Response, db=Depends(get_db), user=Depends(role)):
    response.headers['Cache-Control'] = 'no-store'
    return auto_read.get_settings(db,user,request_id)


@router.put('/{request_id}/response-read-settings')
def update_response_read_settings(request_id: int, payload: auto_read.SettingsIn, request: Request, response: Response, db=Depends(get_db), user=Depends(role)):
    # Turning off must work even while runtime/login flags or helper are off.
    from urllib.parse import urlsplit
    origin=request.headers.get('origin')
    if request.headers.get('x-bap-action')!='test-login' or (origin and urlsplit(origin).netloc!=request.headers.get('host')):
        raise HTTPException(403,'AUTOMATIC_READ_ORIGIN_REQUIRED')
    response.headers['Cache-Control']='no-store'
    return auto_read.put_settings(db,request,user,request_id,payload)
