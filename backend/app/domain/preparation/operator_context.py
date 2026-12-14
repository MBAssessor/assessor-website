"""Public TEST operator defaults for form entry; no signing or network authority."""
from datetime import datetime, timezone
import re
from sqlalchemy import select

from app.domain.declarations import attachment_packager as packages
from app.domain.bap.monitor import certificate_summary
from app.models import User
from app.models.bap_user_cert_request import BapUserCertRequest


def _identity(row, actor, now):
    if (row.client_id != actor.client_id or row.created_by_user_id != actor.id
            or row.archived_at is not None or row.status != 'crt_uploaded'):
        return None
    meta, crt = row.generation_meta_json or {}, row.crt_parse_meta_json or {}
    if not isinstance(meta, dict) or not isinstance(crt, dict):
        return None
    login = meta.get('test_login_result')
    certificate = certificate_summary(crt)
    if (meta.get('environment') != 'test' or not isinstance(login, dict)
            or login.get('environment') != 'test' or not meta.get('crt_uploaded')
            or certificate.get('csr_public_key_matches') is not True
            or not re.fullmatch(r'[0-9a-fA-F]{40}', certificate.get('thumbprint_sha1') or '')
            or not re.fullmatch(r'[A-Z]{2}[!-~]{1,15}', meta.get('represented_eori') or '')
            or login.get('eori') != meta.get('represented_eori')
            or login.get('rin') != meta.get('rin') or not meta.get('rin')
            or login.get('company') != meta.get('represented_name')
            or not isinstance(meta.get('represented_name'), str) or not meta['represented_name'].strip()):
        return None
    try:
        expires = datetime.fromisoformat(certificate.get('expires_at', ''))
        if expires.tzinfo is None or expires <= now:
            return None
    except (ValueError, TypeError):
        return None
    if (not isinstance(row.full_name, str) or not 1 <= len(row.full_name.strip()) <= 70
            or not isinstance(row.email, str) or len(row.email) > 256
            or row.email.count('@') != 1):
        return None
    return {'bap_request_id': row.id, 'name': row.full_name, 'email': row.email,
            'company': meta['represented_name'], 'eori': meta['represented_eori'], 'environment': 'test',
            'certificate_thumbprint': certificate['thumbprint_sha1'], 'expires_at': certificate['expires_at'],
            'last_login_check': login.get('checked_at_utc'), 'updated_at': row.updated_at.isoformat() if row.updated_at else None,
            'trust_chain_verified': certificate.get('trust_chain_verified') is True}


def inspect_operator(actor_id):
    """Only the caller's own single eligible TEST profile is a default."""
    with packages.SessionLocal() as db:
        actor = db.get(User, actor_id)
        if (not actor or not actor.is_active or not actor.role or actor.role.name not in {'admin', 'manager'}):
            raise packages.DeclarationAttachmentAccessError('operator_context_access_denied')
        rows = list(db.scalars(select(BapUserCertRequest).where(
            BapUserCertRequest.client_id == actor.client_id,
            BapUserCertRequest.created_by_user_id == actor.id,
            BapUserCertRequest.archived_at.is_(None)).order_by(BapUserCertRequest.id).limit(21)))
        identities = [value for row in rows if (value := _identity(row, actor, datetime.now(timezone.utc))) is not None]
        selected = identities[0] if len(rows) <= 20 and len(identities) == 1 else None
        return {'scope': 'form_operator_context', 'contract_version': 1, 'actor_id': actor.id,
                'client_id': actor.client_id, 'profile': selected, 'changed': False,
                'issue': None if selected else 'operator_test_profile_not_unique_or_unavailable',
                'authenticated_to_customs': False, 'can_sign': False, 'can_send': False}
