"""Authenticated content with observed document-context revisions only.

Internal optional adapter. The source and its parent history, original file
continuity, protection-at-insertion, semantics, and approval remain unproven.
The caller owns the transaction and must reverify before later use.
"""
from copy import deepcopy
import re

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_sources as sources
from .document_context_history import observe_document_context_revision_in_session


_SCHEMA = re.compile(r'[a-z_][a-z0-9_]{0,62}\Z')
_TABLES = ('draft_documents', 'inbound_message_attachments', 'order_documents')
_COLUMNS = {
    'draft_documents': ('id', 'order_draft_id', 'inbound_message_attachment_id',
                        'order_document_id', 'sha256'),
    'inbound_message_attachments': ('id', 'inbound_message_id', 'linked_document_id',
                                    'attached_order_id', 'sha256'),
    'order_documents': ('id', 'order_id', 'client_id', 'sha256'),
}


def _unavailable():
    return {'scope': 'content_with_observed_document_context_only', 'state': 'unavailable',
            'receipt': None, 'receipt_sha256': None, 'requires_reverification': True,
            'protection_verified': False, 'source_change_history_verified': False,
            'context_change_history_verified': False, 'approved': False,
            'eligible_for_mapping': False, 'business_rules_checked': False,
            'ready_for_submission': False, 'handoff_available': False}


def _relation_oids(db, schema):
    """Prove ORM search-path names select the explicit schema before metadata."""
    result = {}
    for table in _TABLES:
        qualified = f'"{schema}"."{table}"'
        row = db.execute(text(
            'SELECT pg_catalog.to_regclass(:plain)::oid::bigint AS current_oid, '
            'pg_catalog.to_regclass(:qualified)::oid::bigint AS explicit_oid'),
            {'plain': table, 'qualified': qualified}).mappings().one()
        if (type(row['current_oid']) is not int or type(row['explicit_oid']) is not int
                or row['current_oid'] <= 0 or row['current_oid'] != row['explicit_oid']):
            return None
        result[table] = row['explicit_oid']
    return result


def _lock_row(db, schema, table, identity):
    # table is selected only from the private static _COLUMNS mapping.
    columns = ', '.join(f's.{column}' for column in _COLUMNS[table])
    row = db.execute(text(
        f'SELECT {columns}, s.tableoid::bigint AS relation_oid '
        f'FROM "{schema}"."{table}" s WHERE s.id=:id FOR UPDATE OF s'),
        {'id': identity}).mappings().first()
    return dict(row) if row is not None else None


def _linked_rows(db, *, schema, draft_id, draft, client_id, content, oids):
    """Lock the actual source and its linked rows in deterministic table order."""
    document = _lock_row(db, schema, 'draft_documents', content['document_id'])
    if (document is None or document['relation_oid'] != oids['draft_documents']
            or type(document['id']) is not int or document['id'] != content['document_id']
            or document['order_draft_id'] != draft_id
            or document['sha256'] != content['original_sha256']):
        return None
    rows = [('draft_documents', document)]
    linked = [('inbound_message_attachments', document['inbound_message_attachment_id']),
              ('order_documents', document['order_document_id'])]
    for table, identity in linked:
        if identity is None:
            continue
        if type(identity) is not int or not 1 <= identity <= 2**63 - 1:
            return None
        row = _lock_row(db, schema, table, identity)
        if (row is None or type(row['id']) is not int or row['id'] != identity
                or row['relation_oid'] != oids[table]
                or row['sha256'] != document['sha256']):
            return None
        rows.append((table, row))
    inbound = next((row for table, row in rows if table == 'inbound_message_attachments'), None)
    order = next((row for table, row in rows if table == 'order_documents'), None)
    if (inbound is not None and (draft.inbound_message_id is None
            or inbound['inbound_message_id'] != draft.inbound_message_id
            or inbound['linked_document_id'] is not None
               and inbound['linked_document_id'] != document['order_document_id']
            or inbound['attached_order_id'] is not None
               and inbound['attached_order_id'] != draft.order_id)):
        return None
    if (order is not None and (draft.order_id is None
            or order['order_id'] != draft.order_id or order['client_id'] != client_id)):
        return None
    return rows


def _observations(db, *, schema, rows):
    observed = []
    for table, row in rows:
        item = observe_document_context_revision_in_session(
            db, schema=schema, source_table=table, source_id=row['id'])
        if (item['state'] != 'observed_untrusted'
                or item['source_table'] != table or item['source_id'] != row['id']
                or item['relation_oid'] != row['relation_oid']
                or type(item['insertion_revision']) is not int
                or item['insertion_revision'] <= 0):
            return None
        observed.append(item)
    return observed


def _link_identity(draft, client_id, rows):
    document = rows[0][1]
    inbound = next((row for table, row in rows if table == 'inbound_message_attachments'), None)
    return {'draft_id': draft.id, 'client_id': client_id,
            'order_id': draft.order_id, 'inbound_message_id': draft.inbound_message_id,
            'document_id': document['id'],
            'inbound_message_attachment_id': document['inbound_message_attachment_id'],
            'order_document_id': document['order_document_id'],
            'inbound_linked_document_id': inbound['linked_document_id'] if inbound else None,
            'inbound_attached_order_id': inbound['attached_order_id'] if inbound else None}


def _build_description_context_binding(*, schema, content, schema_row,
                                       relation_oids, link_identity, context_observations):
    """Build an untrusted context receipt from checked detached metadata."""
    base = _unavailable()
    binding = {'schema': schema, 'database_oid': schema_row['database_oid'],
               'schema_oid': schema_row['schema_oid'], 'relation_oids': deepcopy(relation_oids),
               'links': deepcopy(link_identity),
               'context_observations': deepcopy(context_observations)}
    receipt = {'contract_version': 1, 'scope': base['scope'], 'content': deepcopy(content),
               'binding': binding, 'requires_reverification': True,
               'protection_verified': False, 'source_change_history_verified': False,
               'context_change_history_verified': False, 'approved': False,
               'eligible_for_mapping': False, 'business_rules_checked': False,
               'ready_for_submission': False, 'handoff_available': False}
    return {**base, 'state': 'context_bound_untrusted', 'receipt': receipt,
            'receipt_sha256': sources.artifact_digest(receipt)}


def bind_description_context_in_session(db, *, schema, draft_id, actor_user_id, payload, kind='text'):
    base = _unavailable()
    if (type(schema) is not str or _SCHEMA.fullmatch(schema) is None
            or type(draft_id) is not int or not 1 <= draft_id <= 2**63 - 1
            or type(actor_user_id) is not int or not 1 <= actor_user_id <= 2**63 - 1
            or type(kind) is not str or kind not in {'text', 'cell'}
            or db.new or db.dirty or db.deleted
            or db.get_bind().dialect.name != 'postgresql'):
        return base
    verify = (sources.verify_text_evidence_in_session if kind == 'text'
              else sources.verify_cell_evidence_in_session)
    try:
        with db.begin_nested():
            # Must precede the first original/source read. A repeatable-read
            # snapshot cannot be repaired by expiring the ORM identity map.
            if db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one() != 'read committed':
                return base
            first = verify(db, draft_id=draft_id, actor_user_id=actor_user_id, payload=payload)
            draft, _, client_id = packages._context(db, draft_id, actor_user_id)
            if first['draft_id'] != draft_id or first['client_id'] != client_id:
                return base
            oids = _relation_oids(db, schema)
            if oids is None:
                return base
            rows = _linked_rows(db, schema=schema, draft_id=draft_id, draft=draft,
                                client_id=client_id, content=first, oids=oids)
            if rows is None:
                return base
            before = _observations(db, schema=schema, rows=rows)
            if before is None:
                return {**base, 'state': 'legacy_or_unavailable_context'}
            current = verify(db, draft_id=draft_id, actor_user_id=actor_user_id, payload=payload)
            draft, _, current_client_id = packages._context(db, draft_id, actor_user_id)
            if current != first or current_client_id != client_id:
                return base
            final_rows = _linked_rows(db, schema=schema, draft_id=draft_id, draft=draft,
                                      client_id=client_id, content=current, oids=oids)
            if final_rows != rows:
                return base
            after = _observations(db, schema=schema, rows=final_rows)
            if after != before:
                return base
            schema_row = db.execute(text(
                'SELECT (SELECT oid::bigint FROM pg_catalog.pg_database '
                'WHERE datname=pg_catalog.current_database()) AS database_oid, '
                '(SELECT oid::bigint FROM pg_catalog.pg_namespace '
                'WHERE nspname=:schema) AS schema_oid'), {'schema': schema}).mappings().one()
            if (type(schema_row['database_oid']) is not int or schema_row['database_oid'] <= 0
                    or type(schema_row['schema_oid']) is not int or schema_row['schema_oid'] <= 0):
                return base
            return _build_description_context_binding(
                schema=schema, content=current, schema_row=dict(schema_row),
                relation_oids=oids, link_identity=_link_identity(draft, client_id, final_rows),
                context_observations=after)
    except SQLAlchemyError:
        return base
