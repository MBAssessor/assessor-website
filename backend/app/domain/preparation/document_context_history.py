"""Observe current document-context revisions as untrusted internal metadata.

The caller must authorize the source and bind its actual relation before use.
There is no runtime/API caller, history attestation, or approval in this module.
"""
import re

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


_SCHEMA = re.compile(r'[a-z_][a-z0-9_]{0,62}\Z')
_EPOCH = re.compile(r'[0-9a-f]{32}\Z')
_TABLES = frozenset({'draft_documents', 'inbound_message_attachments', 'order_documents'})


def observe_document_context_revision_in_session(db, *, schema, source_table, source_id):
    """Lock one current source row and observe its epoch-bound event position."""
    base = {'scope': 'untrusted_document_context_database_revision_observation',
            'state': 'unavailable', 'source_table': None, 'source_id': None,
            'relation_oid': None, 'epoch': None, 'revision': None,
            'insertion_revision': None, 'protection_verified': False,
            'source_change_history_verified': False, 'context_change_history_verified': False,
            'approved': False, 'eligible_for_mapping': False,
            'ready_for_submission': False, 'handoff_available': False,
            'requires_reverification': True}
    if (type(schema) is not str or _SCHEMA.fullmatch(schema) is None
            or type(source_table) is not str or source_table not in _TABLES
            or type(source_id) is not int or not 1 <= source_id <= 2**63 - 1
            or db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql'):
        return base
    prefix = '"' + schema + '".'
    try:
        with db.begin_nested():
            # Check before any source or ledger read. A caller's RR snapshot
            # cannot be repaired by expiring ORM objects.
            if db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one() != 'read committed':
                return base
            source = db.execute(text(
                f'SELECT id, tableoid::bigint AS relation_oid FROM {prefix}{source_table} '
                'WHERE id=:id FOR UPDATE'), {'id': source_id}).mappings().first()
            if (source is None or type(source['id']) is not int or source['id'] != source_id
                    or type(source['relation_oid']) is not int or source['relation_oid'] <= 0):
                return base
            identity = {'source_table': source_table, 'source_id': source_id,
                        'relation_oid': source['relation_oid']}
            epoch_row = db.execute(text(
                f'SELECT contract_version, epoch FROM {prefix}preparation_document_context_epoch '
                'WHERE singleton=1')).mappings().first()
            if (epoch_row is None or type(epoch_row['contract_version']) is not int
                    or epoch_row['contract_version'] != 1
                    or type(epoch_row['epoch']) is not str
                    or _EPOCH.fullmatch(epoch_row['epoch']) is None):
                return base
            epoch = epoch_row['epoch']
            params = {'relation_oid': source['relation_oid'], 'source_table': source_table,
                      'source_id': source_id, 'epoch': epoch}
            where = (' WHERE relation_oid=:relation_oid AND source_table=:source_table '
                     'AND source_id=:source_id AND epoch=:epoch')
            latest = db.execute(text(
                f'SELECT revision, operation FROM {prefix}preparation_document_context_events'
                + where + ' ORDER BY revision DESC LIMIT 1'), params).mappings().first()
            if latest is None:
                return {**base, **identity, 'epoch': epoch, 'state': 'legacy_history_unavailable'}
            inserted = db.execute(text(
                f'SELECT revision FROM {prefix}preparation_document_context_events'
                + where + " AND operation='INSERT' ORDER BY revision DESC LIMIT 1"),
                params).scalar_one_or_none()
            if (type(latest['revision']) is not int or latest['revision'] <= 0
                    or latest['operation'] not in {'INSERT', 'UPDATE'}
                    or inserted is not None and (type(inserted) is not int
                        or not 0 < inserted <= latest['revision'])):
                return base
            return {**base, **identity, 'epoch': epoch, 'revision': latest['revision'],
                    'insertion_revision': inserted,
                    'state': ('observed_untrusted' if inserted is not None
                              else 'legacy_history_unavailable')}
    except (SQLAlchemyError, ValueError, TypeError, OverflowError, KeyError):
        # The failed statement is rolled back to the savepoint, leaving the
        # caller's transaction usable without claiming context continuity.
        return base
