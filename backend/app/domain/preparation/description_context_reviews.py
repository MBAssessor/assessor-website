"""Append-only human review of ingest-and-context-bound description links.

This separate v3 journal records explicit human reasons, not approval of a
description, source history, mapping, business rules, or customs handoff.
"""
from copy import deepcopy
from datetime import datetime, timezone
import re

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_reviews as legacy_reviews
from . import description_revision_reviews as v2_reviews
from . import description_context_links as context_links
from . import description_sources as sources


KEY = '_preparation_description_reviews_v3'
SCOPE = 'description_ingest_context_correspondence_role_property_review_only'
_SCHEMA = re.compile(r'[a-z_][a-z0-9_]{0,62}\Z')
_SHA = re.compile(r'[0-9a-f]{64}\Z')
_TOKEN = re.compile(r'[0-9a-f]{32}\Z')
_TABLES = ('draft_documents', 'inbound_message_attachments', 'order_documents')
_RECEIPT_KEYS = v2_reviews._RECEIPT_KEYS | {
    'content_context', 'content_context_sha256', 'context_change_history_verified'}
_CONTEXT_KEYS = {'contract_version', 'scope', 'content', 'binding',
                 'requires_reverification', 'protection_verified',
                 'source_change_history_verified', 'context_change_history_verified',
                 'approved', 'eligible_for_mapping', 'business_rules_checked',
                 'ready_for_submission', 'handoff_available'}
_CONTEXT_BINDING_KEYS = {'schema', 'database_oid', 'schema_oid', 'relation_oids',
                         'links', 'context_observations'}
_LINK_KEYS = {'draft_id', 'client_id', 'order_id', 'inbound_message_id',
              'document_id', 'inbound_message_attachment_id', 'order_document_id',
              'inbound_linked_document_id', 'inbound_attached_order_id'}
_OBSERVATION_KEYS = {'scope', 'state', 'source_table', 'source_id',
                     'relation_oid', 'epoch', 'revision', 'insertion_revision',
                     'protection_verified', 'source_change_history_verified',
                     'context_change_history_verified', 'approved',
                     'eligible_for_mapping', 'ready_for_submission',
                     'handoff_available', 'requires_reverification'}


class ContextReviewIn(legacy_reviews.ReviewIn):
    link: context_links.ContextDescriptionLinkIn


def _fail():
    raise packages.DeclarationAttachmentConflictError('description_context_review_ledger_invalid')


def _schema(schema):
    if type(schema) is not str or _SCHEMA.fullmatch(schema) is None:
        raise packages.DeclarationAttachmentConflictError('description_context_review_schema_invalid')


def _read_committed(db):
    if db.get_bind().dialect.name != 'postgresql':
        raise packages.DeclarationAttachmentConflictError('description_context_review_unavailable')
    # This is the first SQL in the session, before any context or source read.
    try:
        isolation = db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one()
    except SQLAlchemyError as exc:
        raise packages.DeclarationAttachmentConflictError('description_context_review_unavailable') from exc
    if isolation != 'read committed':
        raise packages.DeclarationAttachmentConflictError('description_context_review_isolation_unavailable')


def _intent(schema, draft_id, client_id, actor_id, record_id, request):
    return sources.artifact_digest({'schema': schema, 'draft_id': draft_id,
                                    'client_id': client_id, 'actor_id': actor_id,
                                    'record_id': record_id, 'request': request})


def _positive(value):
    return type(value) is int and 1 <= value <= 2**63 - 1


def _optional_positive(value):
    return value is None or _positive(value)


def _valid_observations(observations, binding, links):
    if type(observations) is not list:
        return False
    expected = [('draft_documents', links['document_id'])]
    if links['inbound_message_attachment_id'] is not None:
        expected.append(('inbound_message_attachments', links['inbound_message_attachment_id']))
    if links['order_document_id'] is not None:
        expected.append(('order_documents', links['order_document_id']))
    if len(observations) != len(expected):
        return False
    epochs = set()
    for item, (table, identity) in zip(observations, expected):
        if (type(item) is not dict or set(item) != _OBSERVATION_KEYS
                or item['scope'] != 'untrusted_document_context_database_revision_observation'
                or item['state'] != 'observed_untrusted'
                or item['source_table'] != table
                or not _positive(item['source_id']) or item['source_id'] != identity
                or not _positive(item['relation_oid'])
                or item['relation_oid'] != binding['relation_oids'][table]
                or type(item['epoch']) is not str or _TOKEN.fullmatch(item['epoch']) is None
                or not _positive(item['revision']) or not _positive(item['insertion_revision'])
                or item['insertion_revision'] > item['revision']
                or item['requires_reverification'] is not True
                or any(item[key] is not False for key in (
                    'protection_verified', 'source_change_history_verified',
                    'context_change_history_verified', 'approved', 'eligible_for_mapping',
                    'ready_for_submission', 'handoff_available'))):
            return False
        epochs.add(item['epoch'])
    return len(epochs) == 1


def _valid_context_receipt(receipt, link_receipt, request, *, schema, draft_id, client_id):
    if (type(receipt) is not dict or set(receipt) != _CONTEXT_KEYS
            or type(receipt['contract_version']) is not int or receipt['contract_version'] != 1
            or receipt['scope'] != 'content_with_observed_document_context_only'
            or receipt['requires_reverification'] is not True
            or any(receipt[key] is not False for key in (
                'protection_verified', 'source_change_history_verified',
                'context_change_history_verified', 'approved', 'eligible_for_mapping',
                'business_rules_checked', 'ready_for_submission', 'handoff_available'))
            or receipt['content'] != link_receipt['content']
            or type(receipt['binding']) is not dict
            or set(receipt['binding']) != _CONTEXT_BINDING_KEYS):
        return False
    binding = receipt['binding']
    ingest_binding = link_receipt['content_revision']['binding']
    if (binding['schema'] != schema or type(binding['schema']) is not str
            or not _positive(binding['database_oid']) or not _positive(binding['schema_oid'])
            or binding['database_oid'] != ingest_binding['database_oid']
            or binding['schema_oid'] != ingest_binding['schema_oid']
            or type(binding['relation_oids']) is not dict
            or set(binding['relation_oids']) != set(_TABLES)
            or any(not _positive(binding['relation_oids'][table]) for table in _TABLES)
            or type(binding['links']) is not dict or set(binding['links']) != _LINK_KEYS):
        return False
    links = binding['links']
    if (not _positive(links['draft_id']) or links['draft_id'] != draft_id
            or not _positive(links['client_id']) or links['client_id'] != client_id
            or not _positive(links['document_id'])
            or links['document_id'] != request['link']['evidence']['request']['document_id']
            or links['document_id'] != link_receipt['content']['document_id']
            or any(not _optional_positive(links[key]) for key in (
                'order_id', 'inbound_message_id', 'inbound_message_attachment_id',
                'order_document_id', 'inbound_linked_document_id',
                'inbound_attached_order_id'))
            or links['inbound_message_attachment_id'] is not None
               and links['inbound_message_id'] is None
            or links['order_document_id'] is not None and links['order_id'] is None
            or links['inbound_message_attachment_id'] is None
               and (links['inbound_linked_document_id'] is not None
                    or links['inbound_attached_order_id'] is not None)
            or links['inbound_linked_document_id'] is not None
               and links['inbound_linked_document_id'] != links['order_document_id']
            or links['inbound_attached_order_id'] is not None
               and links['inbound_attached_order_id'] != links['order_id']
            or not _valid_observations(binding['context_observations'], binding, links)):
        return False
    return True


def _valid_link_receipt(receipt, request, *, schema, draft_id, client_id, record_id):
    if type(receipt) is not dict or set(receipt) != _RECEIPT_KEYS:
        return False
    if (type(receipt['contract_version']) is not int or receipt['contract_version'] != 3
            or receipt['scope'] != 'saved_item_ingest_context_description_link_preview'
            or receipt['state'] != 'awaiting_review_with_observed_ingest_and_context'
            or receipt['requires_reverification'] is not True
            or any(receipt[key] is not False for key in
                   (*v2_reviews._FALSE_FLAGS, 'context_change_history_verified'))
            or type(receipt['fingerprint']) is not str
            or _SHA.fullmatch(receipt['fingerprint']) is None
            or receipt['fingerprint'] != request['expected_link_fingerprint']
            or receipt['fingerprint'] != sources.artifact_digest(
                {key: value for key, value in receipt.items() if key != 'fingerprint'})
            or type(receipt['content_context_sha256']) is not str
            or _SHA.fullmatch(receipt['content_context_sha256']) is None
            or receipt['content_context_sha256'] != request['link']['expected_context_receipt_sha256']
            or receipt['content_context_sha256'] != sources.artifact_digest(receipt['content_context'])):
        return False
    # Project only for validation against the exact existing v2 contract. No
    # v1/v2 ledger is read or written, and this does not upgrade old reviews.
    projected = {key: deepcopy(value) for key, value in receipt.items()
                 if key not in {'content_context', 'content_context_sha256',
                                'context_change_history_verified', 'fingerprint'}}
    projected.update(contract_version=2, scope='saved_item_revision_description_link_preview',
                     state='awaiting_review_with_observed_revision')
    projected['fingerprint'] = sources.artifact_digest(projected)
    v2_request = deepcopy(request)
    v2_request['link'] = {key: value for key, value in request['link'].items()
                          if key not in {'contract_version', 'expected_context_receipt_sha256'}}
    v2_request['link']['contract_version'] = 2
    v2_request['expected_link_fingerprint'] = projected['fingerprint']
    if not v2_reviews._valid_link_receipt(projected, v2_request, schema=schema,
            draft_id=draft_id, client_id=client_id, record_id=record_id):
        return False
    return _valid_context_receipt(receipt['content_context'], receipt, request,
                                  schema=schema, draft_id=draft_id, client_id=client_id)


def _ledger(draft, client_id, schema):
    value = (draft.extracted_data or {}).get(KEY, {'version': 3, 'revision': 0, 'entries': []})
    try:
        sources.artifact_digest(value)  # bounded before traversing persisted JSON
        if (type(value) is not dict or set(value) != {'version', 'revision', 'entries'}
                or type(value['version']) is not int or value['version'] != 3
                or type(value['revision']) is not int or type(value['entries']) is not list
                or value['revision'] != len(value['entries']) or len(value['entries']) > 100):
            _fail()
        seen = set()
        for number, entry in enumerate(value['entries'], 1):
            if type(entry) is not dict or set(entry) != {
                    'scope', 'schema', 'revision', 'request', 'record_id', 'draft_id',
                    'client_id', 'actor_id', 'recorded_at', 'intent_sha256',
                    'link_receipt', 'link_receipt_sha256', 'receipt_sha256'}:
                _fail()
            request = ContextReviewIn.model_validate(entry['request'])
            canonical = request.model_dump(mode='json')
            timestamp = datetime.fromisoformat(entry['recorded_at'])
            if (entry['scope'] != SCOPE or entry['schema'] != schema
                    or type(entry['revision']) is not int or entry['revision'] != number
                    or request.expected_revision != number - 1
                    or entry['draft_id'] != draft.id or type(entry['draft_id']) is not int
                    or entry['client_id'] != client_id or type(entry['client_id']) is not int
                    or type(entry['actor_id']) is not int or entry['actor_id'] <= 0
                    or type(entry['record_id']) is not int or entry['record_id'] <= 0
                    or timestamp.tzinfo is None or timestamp.utcoffset() is None
                    or request.request_id in seen or entry['request'] != canonical
                    or entry['intent_sha256'] != _intent(schema, draft.id, client_id,
                        entry['actor_id'], entry['record_id'], canonical)
                    or not _valid_link_receipt(entry['link_receipt'], canonical,
                        schema=schema, draft_id=draft.id, client_id=client_id,
                        record_id=entry['record_id'])
                    or entry['link_receipt_sha256'] != sources.artifact_digest(entry['link_receipt'])
                    or entry['receipt_sha256'] != sources.artifact_digest(
                        {key: val for key, val in entry.items() if key != 'receipt_sha256'})):
                _fail()
            seen.add(request.request_id)
    except (ValidationError, ValueError, TypeError, KeyError, OverflowError, RecursionError, AttributeError):
        _fail()
    return deepcopy(value)


def _response(ledger, *, changed=False, replayed=False):
    return {'contract_version': 3, 'scope': SCOPE, 'revision': ledger['revision'],
            'entries': ledger['entries'], 'changed': changed, 'replayed': replayed,
            'approved': False, 'requires_freshness_check': True,
            'source_change_history_verified': False,
            'context_change_history_verified': False, 'protection_verified': False,
            'eligible_for_mapping': False, 'business_rules_checked': False,
            'ready_for_submission': False, 'handoff_available': False}


def inspect_description_context_reviews(schema, draft_id, actor_id):
    legacy_reviews._ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        _read_committed(db)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        _schema(schema)
        return _response(_ledger(draft, client_id, schema))


def record_description_context_review(schema, draft_id, actor_id, record_id, payload):
    legacy_reviews._ids(draft_id, actor_id, record_id)
    with packages.SessionLocal() as db:
        _read_committed(db)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        _schema(schema)
        request = ContextReviewIn.model_validate(payload)
        normalized = request.model_dump(mode='json')
        ledger = _ledger(draft, client_id, schema)
        intent = _intent(schema, draft_id, client_id, actor_id, record_id, normalized)
        prior = next((entry for entry in ledger['entries']
                      if entry['request']['request_id'] == request.request_id), None)
        if prior is not None:
            if prior['intent_sha256'] != intent:
                raise packages.DeclarationAttachmentConflictError('description_context_review_request_reused')
            # Exact historical retry is not a fresh source or dataset assertion.
            return _response(ledger, replayed=True)
        if request.expected_revision != ledger['revision'] or ledger['revision'] >= 100:
            raise packages.DeclarationAttachmentConflictError('description_context_review_revision_changed')
        preview = context_links.preview_context_description_link_in_session(db,
            schema=schema, draft_id=draft_id, actor_id=actor_id, record_id=record_id,
            payload=request.link)
        if preview['fingerprint'] != request.expected_link_fingerprint:
            raise packages.DeclarationAttachmentConflictError('description_context_review_link_stale')
        if not _valid_link_receipt(preview, normalized, schema=schema,
                                   draft_id=draft_id, client_id=client_id,
                                   record_id=record_id):
            raise packages.DeclarationAttachmentConflictError('description_context_review_link_invalid')
        db.expire_all()
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        if _ledger(draft, client_id, schema) != ledger:
            raise packages.DeclarationAttachmentConflictError('description_context_review_revision_changed')
        entry = {'scope': SCOPE, 'schema': schema, 'revision': ledger['revision'] + 1,
                 'request': normalized, 'record_id': record_id, 'draft_id': draft_id,
                 'client_id': client_id, 'actor_id': actor_id,
                 'recorded_at': datetime.now(timezone.utc).isoformat(),
                 'intent_sha256': intent, 'link_receipt': preview,
                 'link_receipt_sha256': sources.artifact_digest(preview)}
        entry['receipt_sha256'] = sources.artifact_digest(entry)
        updated = {'version': 3, 'revision': entry['revision'],
                   'entries': [*ledger['entries'], entry]}
        sources.artifact_digest(updated)
        draft.extracted_data = {**draft.extracted_data, KEY: updated}
        _ledger(draft, client_id, schema)
        # This audited commit atomically persists the append; an audit failure
        # rolls back the journal. No declaration or customs data is changed.
        packages.log_event_system(db, 'preparation_description_context_review_recorded',
            client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft_id, 'record_id': record_id, 'schema': schema,
                       'revision': entry['revision'], 'request_id': request.request_id,
                       'receipt_sha256': entry['receipt_sha256'],
                       'link_receipt_sha256': entry['link_receipt_sha256']})
        return _response(updated, changed=True)


def inspect_description_context_review_freshness(schema, draft_id, actor_id, receipt_sha256):
    """Recheck current v3 link and retained saved dataset history."""
    legacy_reviews._ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        _read_committed(db)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        _schema(schema)
        if type(receipt_sha256) is not str or _SHA.fullmatch(receipt_sha256) is None:
            raise packages.DeclarationAttachmentValidationError(['description_context_review_receipt_invalid'])
        ledger = _ledger(draft, client_id, schema)
        entry = next((item for item in ledger['entries'] if item['receipt_sha256'] == receipt_sha256), None)
        if entry is None:
            raise packages.DeclarationAttachmentConflictError('description_context_review_receipt_unavailable')
        try:
            preview = context_links.preview_context_description_link_in_session(db,
                schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=entry['record_id'], payload=entry['request']['link'])
            state = ('snapshot_matches_requires_history_review'
                     if preview['fingerprint'] == entry['request']['expected_link_fingerprint']
                     else 'stale')
        except (packages.DeclarationAttachmentConflictError,
                packages.DeclarationAttachmentValidationError,
                packages.DeclarationAttachmentNotFoundError):
            state = 'stale_or_unavailable'
        from .description_history import inspect_dataset_history_in_session
        # The retained dataset helper accepts the v1 link shape only. The
        # validated v3 request is stripped explicitly for that narrow call.
        historical = deepcopy(entry)
        historical['request']['link'] = {
            key: value for key, value in entry['request']['link'].items()
            if key not in {'contract_version', 'expected_revision_receipt_sha256',
                           'expected_context_receipt_sha256'}}
        history = inspect_dataset_history_in_session(db, draft_id, actor_id, historical)
        if history['state'] == 'changed':
            state = 'stale_dataset_history'
        elif history['state'] == 'unavailable':
            state = 'history_unavailable'
        return {'contract_version': 3, 'scope': SCOPE, 'receipt_sha256': receipt_sha256,
                'state': state, 'dataset_history': history, 'review_recorded': True,
                'source_change_history_verified': False,
                'context_change_history_verified': False, 'protection_verified': False,
                'approved': False, 'changed': False, 'eligible_for_mapping': False,
                'business_rules_checked': False, 'ready_for_submission': False,
                'handoff_available': False}
