import hashlib
import os
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, JSONResponse
from sqlalchemy import select

from app.core.deps import get_db, require_roles
from app.domain.bap import test_login, record_test as one_xml, automatic_response_read as auto_read
from app.models.bap_user_cert_request import BapUserCertRequest
from app.services.audit import log_event

router = APIRouter(prefix='/admin/bap-cert-requests')
role = require_roles('admin', 'manager')

def scoped(db, user, request_id, lock=False):
    query = select(BapUserCertRequest).where(BapUserCertRequest.id == request_id,
                                            BapUserCertRequest.client_id == user.client_id)
    query = query.execution_options(populate_existing=True)
    row = db.execute(query.with_for_update() if lock else query).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, 'Prašymas nerastas.')
    return row

def guard(request):
    origin = request.headers.get('origin')
    if request.headers.get('x-bap-action') != 'test-login' or (origin and urlsplit(origin).netloc != request.headers.get('host')):
        raise HTTPException(403, 'Neleistina užklausos kilmė.')
    if os.getenv('BAP_TEST_LOGIN_ENABLED') != '1':
        raise HTTPException(503, 'Testinė prisijungimo patikra neįjungta.')

def identity(row):
    meta = row.generation_meta_json or {}
    thumbprint = (row.crt_parse_meta_json or {}).get('thumbprint_sha1', '')
    if meta.get('environment') != 'test' or not meta.get('rin') or not meta.get('represented_eori') or len(thumbprint) != 40:
        raise HTTPException(409, 'Pirmiausia užregistruokite testinio naudotojo sertifikatą, RIN ir EORI.')
    return meta, thumbprint

@router.get('/{request_id}/test-login')
def get_status(request_id: int, db=Depends(get_db), user=Depends(role)):
    row = scoped(db, user, request_id)
    meta = row.generation_meta_json or {}
    return {'available': os.getenv('BAP_TEST_LOGIN_ENABLED') == '1' and meta.get('environment') == 'test',
            'record_test_available': os.getenv('BAP_RECORD_TEST_ENABLED') == '1' and meta.get('environment') == 'test',
            'last_result': meta.get('test_login_result'), 'last_error': meta.get('test_login_error')}

@router.post('/{request_id}/test-login/start')
def start(request_id: int, request: Request, refresh_messages: bool = False, db=Depends(get_db), user=Depends(role),
          *, purpose: str = 'login_only', intent: str | None = Form(None), xml_file: UploadFile | None = File(None)):
    guard(request)
    row = scoped(db, user, request_id, True)
    meta, thumbprint = identity(row)
    job = meta.get('signer_job') or {}
    if job.get('status') in ('queued', 'signing', 'confirming') and job.get('expires_at', 0) > time.time():
        raise HTTPException(409, 'Automatinė pasirašymo užduotis dar vykdoma.')
    if purpose in one_xml.PURPOSES:
        one_xml.enabled()
        if refresh_messages:
            raise HTTPException(422, 'BAP_ONE_XML_REFRESH_OUT_OF_SCOPE')
        one_xml.exact_form(request, {'intent', 'xml_file'} if purpose == 'record_submit' else {'intent'})
        parsed = one_xml.parse_intent(purpose, intent)
        context = one_xml.ManualIntent(db, request, user, request_id)
        try:
            if purpose == 'record_submit':
                if not isinstance(xml_file, UploadFile) and not hasattr(xml_file, 'file'):
                    raise HTTPException(422, 'BAP_ONE_XML_FILE_REQUIRED')
                content = xml_file.file.read(1_048_577)
                package, headers = context.prepare_submit(parsed, content)
            else:
                if hasattr(xml_file, 'file'):
                    raise HTTPException(422, 'BAP_ONE_XML_READ_HAS_NO_XML')
                package, headers = context.prepare_read(parsed)
        except one_xml.RecordingFailure:
            return JSONResponse({'one_xml_result': context.public_result({'state': 'POST_SEND_AUDIT_FAILURE'})},
                                status_code=503, headers={'Cache-Control': 'no-store'})
        except Exception:
            context.abort_before_commit()
            raise
        return Response(package, media_type='application/zip', headers={**headers,
            'Content-Disposition': f'attachment; filename="BAP_{request_id}_pasirasymas.zip"'})
    if purpose != 'login_only':
        raise HTTPException(422, 'BAP_TEST_PURPOSE_INVALID')
    if isinstance(intent, str) or hasattr(xml_file, 'file'):
        raise HTTPException(422, 'BAP_LOGIN_ONLY_HAS_NO_XML_INTENT')
    one_xml.block_legacy(row)
    prior = meta.get('test_login_challenge') or {}
    if time.time() - prior.get('created_at', 0) < 15:
        raise HTTPException(429, 'Palaukite 15 sekundžių prieš naują patikrą.')
    try:
        ticket = test_login.initiate()
        cid = secrets.token_hex(12)
        content = test_login.package(ticket, thumbprint, request_id, cid)
    except test_login.LoginError as exc:
        raise HTTPException(502, str(exc)) from exc
    row.generation_meta_json = {**meta, 'test_login_error': None, 'test_login_challenge': {
        'refresh_messages': refresh_messages, 'id': cid, 'user_id': user.id, 'ticket_hash': hashlib.sha256(ticket.encode()).hexdigest(),
        'thumbprint': thumbprint, 'created_at': time.time(), 'expires_at': time.time() + 600}}
    db.commit()
    log_event(db=db, event_type='bap_user_cert.test_login_started', client_id=user.client_id,
              user_id=user.id, request=request, meta_dict={'request_id': request_id})
    return Response(content, media_type='application/zip', headers={
        'Content-Disposition': f'attachment; filename="BAP_{request_id}_pasirasymas.zip"', 'Cache-Control': 'no-store'})

def confirm_record_intent(request_id, request, data, challenge_id, binding_sha256, db, user):
    one_xml.enabled()
    row = scoped(db, user, request_id, True)
    meta, _ = identity(row)
    context = one_xml.ManualIntent(db, request, user, request_id)
    try:
        context.claim_confirmation(data, challenge_id, binding_sha256)
        result = test_login.confirm(data, meta['rin'], meta['represented_eori'], _one_xml_consumer=context.consume,
                                    _before_auth_step=context.before_auth_step)
        internal = result.pop('one_xml_result', {'state': 'POST_SEND_AUDIT_FAILURE'})
        result['checked_at_utc'] = datetime.now(timezone.utc).isoformat()
        context.finish_confirmation(result)
        receipt = context.public_result(internal)
    except one_xml.RecordingFailure:
        return JSONResponse({'one_xml_result': context.public_result({'state': 'POST_SEND_AUDIT_FAILURE'})},
                            status_code=503, headers={'Cache-Control': 'no-store'})
    except auto_read.ReadStopped as exc:
        auto_read.cancel(context, exc.detail)
        return JSONResponse({'one_xml_result': context.public_result({'state':'READ_CANCELLED'})},
                            headers={'Cache-Control':'no-store'})
    except test_login.LoginError:
        # No remote error text, signed envelope or bearer ticket in storage.
        try:
            context.finish_confirmation(None)
        except one_xml.RecordingFailure:
            return JSONResponse({'one_xml_result': context.public_result({'state': 'POST_SEND_AUDIT_FAILURE'})},
                                status_code=503, headers={'Cache-Control': 'no-store'})
        raise HTTPException(502, 'BAP_ONE_XML_AUTH_FAILED_PRE_SUBMIT') from None
    except Exception:
        context.abort_before_commit()
        raise
    return JSONResponse({**result, 'one_xml_result': receipt},
                        status_code=200 if receipt['recording'] == 'COMMITTED' else 503,
                        headers={'Cache-Control': 'no-store'})


@router.post('/{request_id}/test-login/confirm')
def confirm(request_id: int, request: Request, file: UploadFile = File(...), db=Depends(get_db), user=Depends(role),
            *, challenge_id: str | None = Form(None), binding_sha256: str | None = Form(None)):
    guard(request)
    row = scoped(db, user, request_id, True)
    meta, thumbprint = identity(row)
    challenge = meta.get('test_login_challenge') or {}
    if challenge.get('purpose') in one_xml.PURPOSES:
        one_xml.enabled()
        one_xml.exact_form(request, {'file', 'challenge_id', 'binding_sha256'})
        if not isinstance(challenge_id, str) or not isinstance(binding_sha256, str):
            raise HTTPException(422, 'BAP_ONE_XML_CONFIRMATION_FIELDS_REQUIRED')
        return confirm_record_intent(request_id, request, file.file.read(65537), challenge_id, binding_sha256, db, user)
    if isinstance(challenge_id, str) or isinstance(binding_sha256, str):
        raise HTTPException(409, 'BAP_ONE_XML_PURPOSE_MISMATCH')
    if (challenge.get('user_id') != user.id or challenge.get('expires_at', 0) < time.time()
            or challenge.get('used') or challenge.get('thumbprint') != thumbprint):
        raise HTTPException(409, 'Patikra pasibaigė arba jau panaudota. Pradėkite iš naujo.')
    data = file.file.read(65537)
    try:
        test_login.validate_signed(data, challenge)
    except test_login.LoginError as exc:
        raise HTTPException(422, str(exc)) from exc
    # Consume before the network call, under the PostgreSQL row lock: no replay.
    row.generation_meta_json = {**meta, 'test_login_challenge': {**challenge, 'used': True}}
    db.commit()
    try:
        result = test_login.confirm(data, meta['rin'], meta['represented_eori'], **({'refresh_messages': True} if challenge.get('refresh_messages') else {}))
    except test_login.LoginError as exc:
        row = scoped(db, user, request_id, True)
        row.generation_meta_json = {**row.generation_meta_json, 'test_login_error': str(exc)}
        db.commit()
        log_event(db=db, event_type='bap_user_cert.test_login_failed', client_id=user.client_id,
                  user_id=user.id, request=request, meta_dict={'request_id': request_id})
        raise HTTPException(502, str(exc)) from exc
    message_result = result.pop('message_list_result', None)
    message_error = result.pop('message_list_error', None)
    result['checked_at_utc'] = datetime.now(timezone.utc).isoformat()
    row = scoped(db, user, request_id, True)
    row.generation_meta_json = {**row.generation_meta_json, 'test_login_result': result,
                               'test_login_error': None, 'remote_login_verified': True}
    if challenge.get('refresh_messages'):
        row.generation_meta_json = {**row.generation_meta_json, 'test_message_list_error': message_error,
            **({'test_message_list_result': message_result} if message_result else {})}
    db.commit()
    if challenge.get('refresh_messages'):
        log_event(db=db, event_type='bap_user_cert.test_message_list_checked' if message_result else 'bap_user_cert.test_message_list_failed',
                  client_id=user.client_id, user_id=user.id, request=request,
                  meta_dict={'request_id': request_id, **(message_result or {})})
    log_event(db=db, event_type='bap_user_cert.test_login_confirmed', client_id=user.client_id,
              user_id=user.id, request=request, meta_dict={'request_id': request_id, **result})
    return result
