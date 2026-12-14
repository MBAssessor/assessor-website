"""Internal metadata observation, NOT authorization or trusted source history.

No HTTP/runtime caller. A future caller must authorize and bind the real source
schema/job. Protection-at-insertion and context/file continuity remain unproven.
"""
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


def observe_ingest_revision_in_session(db, *, schema, ingest_id, token):
    base = {'scope': 'untrusted_ingest_database_revision_observation', 'state': 'unavailable',
            'epoch': None, 'revision': None, 'insertion_revision': None,
            'protection_verified': False, 'source_change_history_verified': False,
            'approved': False, 'eligible_for_mapping': False}
    if (type(schema) is not str or not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,62}', schema)
            or type(ingest_id) is not int or not 1 <= ingest_id <= 2**63 - 1
            or type(token) is not str or not re.fullmatch('[0-9a-f]{32}', token)
            or db.new or db.dirty or db.deleted):
        return base
    dialect = db.get_bind().dialect.name
    if dialect not in {'sqlite', 'postgresql'} or dialect == 'sqlite' and schema != 'main':
        return base
    quote = db.get_bind().dialect.identifier_preparer.quote
    prefix = quote(schema) + '.'
    try:
        with db.begin_nested():
            lock = ' FOR UPDATE' if dialect == 'postgresql' else ''
            source = db.execute(text(f'SELECT id,token FROM {prefix}document_ingests WHERE id=:id' + lock),
                                {'id': ingest_id}).mappings().first()
            if source is None or source['token'] != token:
                return base
            epoch_row = db.execute(text(f'SELECT contract_version,epoch FROM {prefix}preparation_ingest_history_epoch '
                                       'WHERE singleton=1')).mappings().first()
            if (epoch_row is None or type(epoch_row['contract_version']) is not int or epoch_row['contract_version'] != 1
                    or type(epoch_row['epoch']) is not str or not re.fullmatch('[0-9a-f]{32}', epoch_row['epoch'])):
                return base
            params = {'id': ingest_id, 'token': token, 'epoch': epoch_row['epoch']}
            where = ' WHERE ingest_id=:id AND token=:token AND epoch=:epoch'
            latest = db.execute(text(f'SELECT revision,operation FROM {prefix}preparation_ingest_events' + where +
                                     ' ORDER BY revision DESC LIMIT 1'), params).mappings().first()
            inserted = db.execute(text(f'SELECT revision FROM {prefix}preparation_ingest_events' + where +
                                       " AND operation='INSERT' ORDER BY revision DESC LIMIT 1"), params).scalar_one_or_none()
            if latest is None:
                return {**base, 'state': 'legacy_history_unavailable', 'epoch': epoch_row['epoch']}
            if (type(latest['revision']) is not int or latest['revision'] <= 0
                    or latest['operation'] not in {'INSERT', 'UPDATE'}
                    or inserted is not None and (type(inserted) is not int or not 0 < inserted <= latest['revision'])):
                return base
            return {**base, 'state': 'observed_untrusted' if inserted is not None else 'legacy_history_unavailable',
                    'epoch': epoch_row['epoch'], 'revision': latest['revision'], 'insertion_revision': inserted,
                    'permission_isolation': 'untrusted_no_role_isolation' if dialect == 'sqlite' else 'not_attested'}
    except (SQLAlchemyError, ValueError, TypeError, OverflowError):
        return base
