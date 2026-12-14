"""Authenticated content plus observed PG ingest revision, never history approval.

Internal optional adapter; existing content/link/review contracts are unchanged.
Caller owns the transaction and must reverify the result before later use.
"""
from copy import deepcopy
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from . import description_sources as sources
from .ingest_history_observation import observe_ingest_revision_in_session
from .ingest_protection_snapshot import inspect_ingest_protection_snapshot_in_session


def _unavailable():
    return {'scope': 'content_with_observed_ingest_revision_only', 'state': 'unavailable',
            'receipt': None, 'receipt_sha256': None, 'protection_verified': False,
            'source_change_history_verified': False, 'approved': False, 'eligible_for_mapping': False,
            'requires_reverification': True}


def _build_description_revision_binding(*, schema, content, row, revision, catalog):
    """Build the unchanged untrusted receipt from checked plain observations."""
    base = _unavailable()
    binding = {'schema': schema, 'schema_oid': row['schema_oid'], 'database_oid': row['database_oid'],
               'source_relation_oid': row['source_oid'], 'ingest_id': row['id'], 'token': row['token'],
               'epoch': revision['epoch'], 'insertion_revision': revision['insertion_revision'],
               'revision': revision['revision'], 'catalog_snapshot_sha256': catalog['snapshot_sha256'],
               'content_receipt_sha256': content['receipt_sha256']}
    receipt = {'contract_version': 1, 'scope': base['scope'], 'content': deepcopy(content),
               'binding': deepcopy(binding), 'requires_reverification': True,
               'protection_verified': False, 'source_change_history_verified': False,
               'approved': False, 'eligible_for_mapping': False}
    return {**base, 'state': 'revision_bound_untrusted', 'receipt': receipt,
            'receipt_sha256': sources.artifact_digest(receipt)}


def bind_description_revision_in_session(db, *, schema, draft_id, actor_user_id, payload, kind='text'):
    base = _unavailable()
    if (type(schema) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', schema)
            or any(type(value) is not int or not 1 <= value <= 2**63-1 for value in (draft_id, actor_user_id))
            or type(kind) is not str or kind not in {'text', 'cell'}
            or db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql'):
        return base
    verify = sources.verify_text_evidence_in_session if kind == 'text' else sources.verify_cell_evidence_in_session
    try:
        with db.begin_nested():
            # Expiring ORM state cannot repair an old repeatable-read snapshot.
            if db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one() != 'read committed':
                return base
            first = verify(db, draft_id=draft_id, actor_user_id=actor_user_id, payload=payload)
            relation = '"' + schema + '"."document_ingests"'
            matches = db.execute(text("SELECT pg_catalog.to_regclass('document_ingests')="
                                      'pg_catalog.to_regclass(:relation)'), {'relation': relation}).scalar_one()
            if matches is not True:
                return base
            row = db.execute(text(f'SELECT s.id,s.token,s.tableoid::bigint AS source_oid,'
                '(SELECT oid::bigint FROM pg_catalog.pg_namespace WHERE nspname=:schema) AS schema_oid,'
                '(SELECT oid::bigint FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database()) AS database_oid '
                f'FROM {relation} s WHERE s.id=:id FOR UPDATE OF s'),
                {'schema': schema, 'id': first['ingest_id']}).mappings().first()
            if row is None:
                return base
            before = observe_ingest_revision_in_session(db, schema=schema, ingest_id=row['id'], token=row['token'])
            if before['state'] != 'observed_untrusted':
                return {**base, 'state': 'legacy_or_unavailable_history'}
            current = verify(db, draft_id=draft_id, actor_user_id=actor_user_id, payload=payload)
            after = observe_ingest_revision_in_session(db, schema=schema, ingest_id=row['id'], token=row['token'])
            if first != current or before != after or current['ingest_id'] != row['id']:
                return base
            catalog = inspect_ingest_protection_snapshot_in_session(db, schema=schema)
            if not catalog['current_checks_match']:
                return base
            if catalog['identity_binding'] != {'database_oid': row['database_oid'], 'schema_oid': row['schema_oid'],
                                               'source_relation_oid': row['source_oid']}:
                return base
            return _build_description_revision_binding(
                schema=schema, content=current, row=dict(row), revision=after, catalog=catalog)
    except SQLAlchemyError:
        return base
