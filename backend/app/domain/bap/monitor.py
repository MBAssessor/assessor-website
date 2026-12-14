import json
from datetime import datetime, timezone
from sqlalchemy import select, or_
from app.core.config import settings
from app.domain.integrations.integration_modules_repo import get_module
from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.audit_log import AuditLog

EVENTS = {
    'bap_user_cert.helper_pair_code_created': 'Sukurtas Windows pagalbininko susiejimo kodas',
    'bap_user_cert.helper_paired': 'Susietas Windows pagalbininkas',
    'bap_user_cert.helper_disconnected': 'Atsietas Windows pagalbininkas',
    'bap_user_cert.helper_queued': 'Automatinio pasirašymo užduotis perduota pagalbininkui',
    'bap_user_cert.helper_completed': 'Automatinis pasirašymas ir muitinės patikra baigti',
    'bap_user_cert.helper_failed': 'Automatinis pasirašymas nepavyko',

    'bap_user_cert.bundle_downloaded': 'Atsisiųstas sertifikato diegimo paketas',
    'bap_user_cert.crt_uploaded': 'Įkeltas muitinės CRT sertifikatas',
    'bap_user_cert.csr_uploaded': 'Įkeltas CSR prašymas',
    'bap_user_cert.request_created': 'Sukurtas sertifikato prašymas',
    'bap_user_cert.test_identity_registered': 'Užregistruotas testinis naudotojas',
    'bap_user_cert.test_login_verified': 'Patvirtinta testinio prisijungimo patikra',
    'bap_user_cert.windows_inf_downloaded': 'Atsisiųstas Windows INF',
    'bap_user_cert.windows_inf_generated': 'Paruoštas Windows INF',

    'bap_user_cert.test_message_list_failed': 'Pranešimų sąrašo patikra nepavyko',
    'admin.integrations.modules.update': 'Pakeisti integracijos modulio nustatymai',
    'bap_user_cert.test_login_started': 'Pradėta testinio prisijungimo patikra',
    'bap_user_cert.test_login_confirmed': 'Muitinė patvirtino prisijungimą ir atstovavimą',
    'bap_user_cert.test_login_failed': 'Prisijungimo patikra nepavyko',
    'bap_user_cert.test_message_list_checked': 'Patikrintas testinių pranešimų sąrašas',
    'admin.em_vartai.sync.run_once': 'Paleistas siuntimų eilės tikrinimas',
}

def pick(value, keys):
    return {k: value[k] for k in keys if k in value} if isinstance(value, dict) else None

def worker_state(module, sync, network):
    reasons = []
    if not sync: reasons.append('Serverio nustatymuose automatinis eilės tikrinimas išjungtas.')
    if module and not module.enabled: reasons.append('Integracijos modulis išjungtas.')
    if module and not module.sync_enabled: reasons.append('Modulio eilės tikrinimas išjungtas.')
    effective_network = bool(network and (module is None or module.network_enabled))
    if not network: reasons.append('Serverio nustatymuose šios eilės tinklo ryšys išjungtas.')
    if module and not module.network_enabled: reasons.append('Modulio tinklo ryšys išjungtas.')
    enabled = bool(sync and (module is None or (module.enabled and module.sync_enabled)))
    return {'enabled': enabled, 'network_enabled': effective_network,
            'mode': 'disabled' if not enabled else ('real_stub' if effective_network else 'dry_run'),
            'reasons': reasons,
            'note': 'Šis eilės tikrinimas yra atskiras nuo BAP prisijungimo patikros. Jo įjungimas nepatvirtina deklaracijų siuntimo veikimo.'}

def certificate_summary(crt):
    result = pick(crt, ['thumbprint_sha1', 'csr_public_key_matches', 'trust_chain_verified']) or {}
    for line in str(crt.get('openssl_details', '')).splitlines():
        if line.startswith('notAfter='):
            try:
                result['expires_at'] = datetime.strptime(line[9:].strip(), '%b %d %H:%M:%S %Y GMT').replace(tzinfo=timezone.utc).isoformat()
            except ValueError:
                pass
    return result

def snapshot(db, user):
    records = db.execute(select(BapUserCertRequest).where(
        BapUserCertRequest.client_id == user.client_id,
        BapUserCertRequest.archived_at.is_(None)).order_by(BapUserCertRequest.id.desc())).scalars().all()
    identities = []
    for row in records:
        meta, crt = row.generation_meta_json or {}, row.crt_parse_meta_json or {}
        identities.append({'id': row.id, 'name': row.full_name, 'email': row.email,
            'environment': meta.get('environment', 'unspecified'), 'status': row.status,
            'rin': meta.get('rin'), 'eori': meta.get('represented_eori'), 'company': meta.get('represented_name'),
            'certificate': certificate_summary(crt),
            'csr_uploaded': bool(meta.get('csr_uploaded')), 'crt_uploaded': bool(meta.get('crt_uploaded')),
            'private_key_location': meta.get('private_key_location'),
            'login': pick(meta.get('test_login_result'), ['checked_at_utc','environment','company','eori','rin','imdas_profiles','ntks_profiles','business_profiles']),
            'login_error': meta.get('test_login_error'), 'messages_error': meta.get('test_message_list_error'),
            'messages': pick(meta.get('test_message_list_result'), ['checked_at_utc','environment','operation','http_status','result_code','date_from_utc','date_to_utc','message_count','content_retrieval_tested','submission_tested'])})
    events = db.execute(select(AuditLog).where(AuditLog.client_id == user.client_id,
        or_(AuditLog.event_type.like('bap_user_cert.%'), AuditLog.event_type.in_(['admin.em_vartai.sync.run_once', 'admin.integrations.modules.update'])))
        .order_by(AuditLog.id.desc()).limit(100)).scalars().all()
    history = []
    for event in events:
        try: meta = json.loads(event.meta_json or '{}')
        except (ValueError, TypeError): meta = {}
        if not isinstance(meta, dict): meta = {}
        stamp = event.ts_utc
        if stamp and stamp.tzinfo is None: stamp = stamp.replace(tzinfo=timezone.utc)
        history.append({'id': event.id, 'at': stamp, 'request_id': meta.get('request_id'),
            'action': EVENTS.get(event.event_type, 'Sertifikato veiksmas'), 'event_type': event.event_type,
            'user_id': event.user_id, 'result': pick(meta, ['mode','processed_count','message_count','result_code','enabled','sync_enabled','network_enabled'])})
    return {'database': db.get_bind().dialect.name, 'client_id': user.client_id, 'checked_at_utc': datetime.now(timezone.utc), 'identities': identities, 'history': history,
            'worker': worker_state(get_module(db, module_name='em_vartai'), bool(settings.EM_VARTAI_SYNC_ENABLED), bool(settings.EM_VARTAI_NETWORK_ENABLED))}
