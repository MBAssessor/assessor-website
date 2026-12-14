"""Staff-only preparation description adapters with server-resolved PG schema.

These observations and human reviews do not approve wording, source roles,
business rules, customs submission, or handoff.
"""
import re
from typing import Annotated

from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_links as links
from . import description_sources as sources
from .description_facts import _Strict
from .description_revision_binding import bind_description_revision_in_session
from .description_context_binding import bind_description_context_in_session
from .description_context_links import preview_context_description_link_in_session
from . import description_context_reviews as reviews
from . import description_review_facts as review_facts
from . import description_review_composition as review_composition
from . import description_choices as choices
from . import description_apply as applies


_SCHEMA = re.compile(r'[a-z_][a-z0-9_]{0,62}\Z')


class EvidenceIn(_Strict):
    evidence: Annotated[links.TextSelection | links.CellSelection, Field(discriminator='kind')]


def _ids(*values):
    if any(type(value) is not int or not 1 <= value <= 2**63 - 1 for value in values):
        raise packages.DeclarationAttachmentValidationError(['description_identifier_invalid'])


def _authorized_schema(db, draft_id, actor_id):
    """Require PG READ COMMITTED, authorize draft, then resolve ORM schema."""
    if db.get_bind().dialect.name != 'postgresql':
        raise packages.DeclarationAttachmentConflictError('description_access_unavailable')
    try:
        if db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one() != 'read committed':
            raise packages.DeclarationAttachmentConflictError('description_access_isolation_unavailable')
        packages._context(db, draft_id, actor_id)
        schema = db.execute(text(
            'SELECT n.nspname FROM pg_catalog.pg_class c '
            'JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace '
            "WHERE c.oid=pg_catalog.to_regclass('draft_documents') "
            "AND c.relkind IN ('r','p')")).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise packages.DeclarationAttachmentConflictError('description_access_unavailable') from exc
    if type(schema) is not str or _SCHEMA.fullmatch(schema) is None:
        raise packages.DeclarationAttachmentConflictError('description_access_schema_unavailable')
    return schema


def targets(draft_id, actor_id, record_id):
    _ids(draft_id, actor_id, record_id)
    with packages.SessionLocal() as db:
        _authorized_schema(db, draft_id, actor_id)
        report, options = links._context(db, draft_id, actor_id, record_id)
        return {'record_id': record_id, 'dataset_id': report['dataset_id'],
                'dataset_sha256': report['dataset_sha256'],
                'preflight_fingerprint': report['fingerprint'],
                'targets': options, 'changed': False, 'approved': False,
                'ready_for_submission': False}


def evidence(draft_id, actor_id, payload):
    _ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        schema = _authorized_schema(db, draft_id, actor_id)
        request = EvidenceIn.model_validate(payload)
        source_payload = request.evidence.request
        kind = request.evidence.kind
        ingest = bind_description_revision_in_session(
            db, schema=schema, draft_id=draft_id, actor_user_id=actor_id,
            payload=source_payload, kind=kind)
        context = bind_description_context_in_session(
            db, schema=schema, draft_id=draft_id, actor_user_id=actor_id,
            payload=source_payload, kind=kind)
        if (ingest['state'] != 'revision_bound_untrusted' or ingest['receipt'] is None
                or ingest['receipt_sha256'] is None
                or context['state'] != 'context_bound_untrusted' or context['receipt'] is None
                or context['receipt_sha256'] is None
                or context['receipt']['content'] != ingest['receipt']['content']):
            raise packages.DeclarationAttachmentConflictError('description_evidence_context_unavailable')
        final_ingest = bind_description_revision_in_session(
            db, schema=schema, draft_id=draft_id, actor_user_id=actor_id,
            payload=source_payload, kind=kind)
        if final_ingest != ingest:
            raise packages.DeclarationAttachmentConflictError('description_evidence_ingest_changed')
        final_context = bind_description_context_in_session(
            db, schema=schema, draft_id=draft_id, actor_user_id=actor_id,
            payload=source_payload, kind=kind)
        if final_context != context:
            raise packages.DeclarationAttachmentConflictError('description_evidence_context_changed')
        return {'contract_version': 3, 'scope': 'description_ingest_context_evidence_observation',
                'content': ingest['receipt']['content'],
                'content_revision': ingest['receipt'],
                'content_revision_sha256': ingest['receipt_sha256'],
                'content_context': context['receipt'],
                'content_context_sha256': context['receipt_sha256'],
                'changed': False, 'same_item_verified': False,
                'source_role_verified': False, 'semantic_fact_verified': False,
                'source_evidence_verified': False, 'source_change_history_verified': False,
                'context_change_history_verified': False, 'protection_verified': False,
                'approved': False, 'eligible_for_mapping': False,
                'business_rules_checked': False, 'ready_for_submission': False,
                'handoff_available': False, 'requires_reverification': True}


def preview(draft_id, actor_id, record_id, payload):
    _ids(draft_id, actor_id, record_id)
    with packages.SessionLocal() as db:
        schema = _authorized_schema(db, draft_id, actor_id)
        return preview_context_description_link_in_session(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, payload=payload)


def _schema_for_journal(draft_id, actor_id):
    _ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        return _authorized_schema(db, draft_id, actor_id)


def inspect_reviews(draft_id, actor_id):
    schema = _schema_for_journal(draft_id, actor_id)
    return reviews.inspect_description_context_reviews(schema, draft_id, actor_id)


def record_review(draft_id, actor_id, record_id, payload):
    _ids(draft_id, actor_id, record_id)
    schema = _schema_for_journal(draft_id, actor_id)
    return reviews.record_description_context_review(schema, draft_id, actor_id, record_id, payload)


def freshness(draft_id, actor_id, receipt_sha256):
    schema = _schema_for_journal(draft_id, actor_id)
    return reviews.inspect_description_context_review_freshness(
        schema, draft_id, actor_id, receipt_sha256)


def fact_policy(draft_id, actor_id, record_id, payload):
    _ids(draft_id, actor_id, record_id)
    with packages.SessionLocal() as db:
        schema = _authorized_schema(db, draft_id, actor_id)
        return review_facts.preview_review_fact_policy_in_session(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, payload=payload)


def composition_preview(draft_id, actor_id, record_id, payload):
    _ids(draft_id, actor_id, record_id)
    with packages.SessionLocal() as db:
        schema = _authorized_schema(db, draft_id, actor_id)
        return review_composition.preview_review_composition_in_session(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, payload=payload)


def inspect_choices(draft_id, actor_id):
    schema = _schema_for_journal(draft_id, actor_id)
    return choices.inspect_description_choices(schema, draft_id, actor_id)


def record_choice(draft_id, actor_id, record_id, payload):
    _ids(draft_id, actor_id, record_id)
    schema = _schema_for_journal(draft_id, actor_id)
    return choices.record_description_choice(
        schema, draft_id, actor_id, record_id, payload)


def choice_freshness(draft_id, actor_id, receipt_sha256):
    schema = _schema_for_journal(draft_id, actor_id)
    return choices.inspect_description_choice_freshness(
        schema, draft_id, actor_id, receipt_sha256)


def inspect_applies(draft_id, actor_id):
    schema = _schema_for_journal(draft_id, actor_id)
    return applies.inspect_description_applies(schema, draft_id, actor_id)


def apply_choice(draft_id, actor_id, record_id, payload):
    _ids(draft_id, actor_id, record_id)
    schema = _schema_for_journal(draft_id, actor_id)
    request = applies.DescriptionApplyIn.model_validate(payload)
    result = applies.apply_description_choice(
        schema, draft_id, actor_id, record_id, request)
    return {**result, 'request': request.model_dump(mode='json')}
