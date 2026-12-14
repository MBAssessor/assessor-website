"""Append-only human review of revision-bound description links.

This separate v2 journal records explicit human reasons, not approval of a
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
from . import description_revision_links as revision_links
from . import description_sources as sources


KEY = '_preparation_description_reviews_v2'
SCOPE = 'description_revision_correspondence_role_property_review_only'
_SCHEMA = re.compile(r'[a-z_][a-z0-9_]{0,62}\Z')
_SHA = re.compile(r'[0-9a-f]{64}\Z')
_TOKEN = re.compile(r'[0-9a-f]{32}\Z')
_COORDINATE = re.compile(r'[A-Z]{1,3}[1-9][0-9]{0,6}\Z')
_FALSE_FLAGS = ('changed', 'same_item_verified', 'source_role_verified',
                'semantic_fact_verified', 'source_evidence_verified', 'approved',
                'eligible_for_mapping', 'business_rules_checked',
                'ready_for_submission', 'handoff_available',
                'protection_verified', 'source_change_history_verified')
_RECEIPT_KEYS = {
    'contract_version', 'scope', 'draft_id', 'record_id', 'dataset_id',
    'dataset_sha256', 'preflight_fingerprint', 'target', 'property', 'attribute',
    'claimed_source_kind', 'content', 'state', 'changed', 'same_item_verified',
    'source_role_verified', 'semantic_fact_verified', 'source_evidence_verified',
    'approved', 'eligible_for_mapping', 'business_rules_checked',
    'ready_for_submission', 'handoff_available', 'content_revision',
    'content_revision_sha256', 'requires_reverification', 'protection_verified',
    'source_change_history_verified', 'fingerprint',
}
_REVISION_KEYS = {'contract_version', 'scope', 'content', 'binding',
                  'requires_reverification', 'protection_verified',
                  'source_change_history_verified', 'approved',
                  'eligible_for_mapping'}
_BINDING_KEYS = {'schema', 'schema_oid', 'database_oid', 'source_relation_oid',
                 'ingest_id', 'token', 'epoch', 'insertion_revision', 'revision',
                 'catalog_snapshot_sha256', 'content_receipt_sha256'}
_CONTENT_KEYS = {'contract_version', 'draft_id', 'client_id', 'document_id',
                 'ingest_id', 'original_sha256', 'extraction_sha256', 'method',
                 'location', 'quote', 'literal', 'document_context_sha256',
                 'has_extraction_warnings', 'content_verified',
                 'source_role_verified', 'same_item_verified',
                 'semantic_fact_verified', 'source_evidence_verified',
                 'approved', 'changed', 'eligible_for_mapping',
                 'business_rules_checked', 'ready_for_submission',
                 'handoff_available', 'receipt_sha256'}
_CONTENT_FALSE_FLAGS = ('source_role_verified', 'same_item_verified',
                        'semantic_fact_verified', 'source_evidence_verified',
                        'approved', 'changed', 'eligible_for_mapping',
                        'business_rules_checked', 'ready_for_submission',
                        'handoff_available')


class RevisionReviewIn(legacy_reviews.ReviewIn):
    link: revision_links.RevisionDescriptionLinkIn


def _fail():
    raise packages.DeclarationAttachmentConflictError('description_revision_review_ledger_invalid')


def _schema(schema):
    if type(schema) is not str or _SCHEMA.fullmatch(schema) is None:
        raise packages.DeclarationAttachmentConflictError('description_revision_review_schema_invalid')


def _read_committed(db):
    if db.get_bind().dialect.name != 'postgresql':
        raise packages.DeclarationAttachmentConflictError('description_revision_review_unavailable')
    # This is the first SQL in the session, before any context or source read.
    try:
        isolation = db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one()
    except SQLAlchemyError as exc:
        raise packages.DeclarationAttachmentConflictError('description_revision_review_unavailable') from exc
    if isolation != 'read committed':
        raise packages.DeclarationAttachmentConflictError('description_revision_review_isolation_unavailable')


def _intent(schema, draft_id, client_id, actor_id, record_id, request):
    return sources.artifact_digest({'schema': schema, 'draft_id': draft_id,
                                    'client_id': client_id, 'actor_id': actor_id,
                                    'record_id': record_id, 'request': request})


def _valid_location(location, evidence):
    if type(location) is not dict:
        return False
    source = evidence['request']
    if evidence['kind'] == 'text':
        return (set(location) == {'kind', 'start', 'end'}
                and location['kind'] == 'extraction_text'
                and type(location['start']) is int and location['start'] == source['start']
                and type(location['end']) is int and location['end'] == source['end'])
    if evidence['kind'] != 'cell':
        return False
    cell_source = source['source']
    expected_keys = {'kind', 'source', 'column'}
    if cell_source['kind'] == 'xlsx':
        expected_keys.add('coordinate')
    if (set(location) != expected_keys or location['kind'] != 'cell'
            or location['source'] != cell_source
            or type(location['column']) is not int
            or location['column'] != source['column']):
        return False
    if 'coordinate' in expected_keys:
        coordinate = location['coordinate']
        return type(coordinate) is str and _COORDINATE.fullmatch(coordinate) is not None
    return True


def _valid_content(content, link, *, draft_id, client_id):
    if type(content) is not dict or set(content) != _CONTENT_KEYS:
        return False
    evidence = link['evidence']
    source = evidence['request']
    if (type(content['contract_version']) is not int or content['contract_version'] != 1
            or type(content['draft_id']) is not int or content['draft_id'] != draft_id
            or type(content['client_id']) is not int or content['client_id'] != client_id
            or type(content['document_id']) is not int
            or content['document_id'] != source['document_id']
            or type(content['ingest_id']) is not int or not 1 <= content['ingest_id'] <= 2**63 - 1
            or content['original_sha256'] != source['expected_original_sha256']
            or content['extraction_sha256'] != source['expected_extraction_sha256']
            or any(type(content[key]) is not str or _SHA.fullmatch(content[key]) is None
                   for key in ('original_sha256', 'extraction_sha256', 'document_context_sha256',
                               'receipt_sha256'))
            or type(content['method']) is not str or content['method'] not in sources.METHODS
            or content['quote'] != source['quote'] or content['literal'] != source['literal']
            or type(content['has_extraction_warnings']) is not bool
            or content['content_verified'] is not True
            or any(content[key] is not False for key in _CONTENT_FALSE_FLAGS)
            or not _valid_location(content['location'], evidence)
            or content['receipt_sha256'] != link['expected_content_receipt_sha256']
            or content['receipt_sha256'] != sources.artifact_digest(
                {key: value for key, value in content.items() if key != 'receipt_sha256'})):
        return False
    if evidence['kind'] == 'cell':
        return content['method'] == {'xlsx': 'xlsx_cells', 'docx': 'docx_xml'}[source['source']['kind']]
    return True


def _valid_binding(binding, *, schema, content):
    if type(binding) is not dict or set(binding) != _BINDING_KEYS:
        return False
    if (binding['schema'] != schema or type(binding['schema']) is not str
            or any(type(binding[key]) is not int or not 1 <= binding[key] <= 2**63 - 1
                   for key in ('schema_oid', 'database_oid', 'source_relation_oid', 'ingest_id',
                               'insertion_revision', 'revision'))
            or binding['ingest_id'] != content['ingest_id']
            or binding['insertion_revision'] > binding['revision']
            or any(type(binding[key]) is not str or _TOKEN.fullmatch(binding[key]) is None
                   for key in ('token', 'epoch'))
            or type(binding['catalog_snapshot_sha256']) is not str
            or _SHA.fullmatch(binding['catalog_snapshot_sha256']) is None
            or binding['content_receipt_sha256'] != content['receipt_sha256']):
        return False
    return True


def _valid_link_receipt(receipt, request, *, schema, draft_id, client_id, record_id):
    """Check the persisted full preview and both nested revision digests."""
    if type(receipt) is not dict or set(receipt) != _RECEIPT_KEYS:
        return False
    if (type(receipt['contract_version']) is not int or receipt['contract_version'] != 2
            or receipt['scope'] != 'saved_item_revision_description_link_preview'
            or receipt['state'] != 'awaiting_review_with_observed_revision'
            or receipt['draft_id'] != draft_id or receipt['record_id'] != record_id
            or type(receipt['draft_id']) is not int or type(receipt['record_id']) is not int
            or receipt['requires_reverification'] is not True
            or any(receipt[key] is not False for key in _FALSE_FLAGS)
            or type(receipt['fingerprint']) is not str
            or _SHA.fullmatch(receipt['fingerprint']) is None
            or receipt['fingerprint'] != request['expected_link_fingerprint']
            or receipt['fingerprint'] != sources.artifact_digest(
                {key: value for key, value in receipt.items() if key != 'fingerprint'})):
        return False
    link = request['link']
    target = receipt['target']
    if (type(target) is not dict
            or receipt['dataset_id'] != link['expected_dataset_id']
            or type(receipt['dataset_id']) is not int
            or receipt['dataset_sha256'] != link['expected_dataset_sha256']
            or receipt['preflight_fingerprint'] != link['expected_preflight_fingerprint']
            or target.get('goods_item_number') != link['target_goods_item_number']
            or target.get('target_sha256') != link['expected_target_sha256']
            or receipt['property'] != link['property'] or receipt['attribute'] != link['attribute']
            or receipt['claimed_source_kind'] != link['claimed_source_kind']):
        return False
    content = receipt['content']
    revision = receipt['content_revision']
    if (not _valid_content(content, link, draft_id=draft_id, client_id=client_id)
            or type(revision) is not dict or set(revision) != _REVISION_KEYS
            or not _valid_binding(revision['binding'], schema=schema, content=content)
            or revision['contract_version'] != 1
            or type(revision['contract_version']) is not int
            or revision['scope'] != 'content_with_observed_ingest_revision_only'
            or revision['requires_reverification'] is not True
            or any(revision[key] is not False for key in ('protection_verified',
                'source_change_history_verified', 'approved', 'eligible_for_mapping'))
            or revision['content'] != content
            or receipt['content_revision_sha256'] != link['expected_revision_receipt_sha256']
            or receipt['content_revision_sha256'] != sources.artifact_digest(revision)):
        return False
    return True


def _ledger(draft, client_id, schema):
    value = (draft.extracted_data or {}).get(KEY, {'version': 2, 'revision': 0, 'entries': []})
    try:
        sources.artifact_digest(value)  # bounded before traversing persisted JSON
        if (type(value) is not dict or set(value) != {'version', 'revision', 'entries'}
                or type(value['version']) is not int or value['version'] != 2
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
            request = RevisionReviewIn.model_validate(entry['request'])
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
    return {'contract_version': 2, 'scope': SCOPE, 'revision': ledger['revision'],
            'entries': ledger['entries'], 'changed': changed, 'replayed': replayed,
            'approved': False, 'requires_freshness_check': True,
            'source_change_history_verified': False, 'protection_verified': False,
            'eligible_for_mapping': False, 'business_rules_checked': False,
            'ready_for_submission': False, 'handoff_available': False}


def inspect_description_revision_reviews(schema, draft_id, actor_id):
    legacy_reviews._ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        _read_committed(db)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        _schema(schema)
        return _response(_ledger(draft, client_id, schema))


def record_description_revision_review(schema, draft_id, actor_id, record_id, payload):
    legacy_reviews._ids(draft_id, actor_id, record_id)
    with packages.SessionLocal() as db:
        _read_committed(db)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        _schema(schema)
        request = RevisionReviewIn.model_validate(payload)
        normalized = request.model_dump(mode='json')
        ledger = _ledger(draft, client_id, schema)
        intent = _intent(schema, draft_id, client_id, actor_id, record_id, normalized)
        prior = next((entry for entry in ledger['entries']
                      if entry['request']['request_id'] == request.request_id), None)
        if prior is not None:
            if prior['intent_sha256'] != intent:
                raise packages.DeclarationAttachmentConflictError('description_revision_review_request_reused')
            # Exact historical retry is not a fresh source or dataset assertion.
            return _response(ledger, replayed=True)
        if request.expected_revision != ledger['revision'] or ledger['revision'] >= 100:
            raise packages.DeclarationAttachmentConflictError('description_revision_review_revision_changed')
        preview = revision_links.preview_revision_description_link_in_session(db,
            schema=schema, draft_id=draft_id, actor_id=actor_id, record_id=record_id,
            payload=request.link)
        if preview['fingerprint'] != request.expected_link_fingerprint:
            raise packages.DeclarationAttachmentConflictError('description_revision_review_link_stale')
        if not _valid_link_receipt(preview, normalized, schema=schema,
                                   draft_id=draft_id, client_id=client_id,
                                   record_id=record_id):
            raise packages.DeclarationAttachmentConflictError('description_revision_review_link_invalid')
        db.expire_all()
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        if _ledger(draft, client_id, schema) != ledger:
            raise packages.DeclarationAttachmentConflictError('description_revision_review_revision_changed')
        entry = {'scope': SCOPE, 'schema': schema, 'revision': ledger['revision'] + 1,
                 'request': normalized, 'record_id': record_id, 'draft_id': draft_id,
                 'client_id': client_id, 'actor_id': actor_id,
                 'recorded_at': datetime.now(timezone.utc).isoformat(),
                 'intent_sha256': intent, 'link_receipt': preview,
                 'link_receipt_sha256': sources.artifact_digest(preview)}
        entry['receipt_sha256'] = sources.artifact_digest(entry)
        updated = {'version': 2, 'revision': entry['revision'],
                   'entries': [*ledger['entries'], entry]}
        sources.artifact_digest(updated)
        draft.extracted_data = {**draft.extracted_data, KEY: updated}
        _ledger(draft, client_id, schema)
        # This audited commit atomically persists the append; an audit failure
        # rolls back the journal. No declaration or customs data is changed.
        packages.log_event_system(db, 'preparation_description_revision_review_recorded',
            client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft_id, 'record_id': record_id, 'schema': schema,
                       'revision': entry['revision'], 'request_id': request.request_id,
                       'receipt_sha256': entry['receipt_sha256'],
                       'link_receipt_sha256': entry['link_receipt_sha256']})
        return _response(updated, changed=True)


def inspect_description_revision_review_freshness(schema, draft_id, actor_id, receipt_sha256):
    """Recheck current v2 source binding and retained saved dataset history."""
    legacy_reviews._ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        _read_committed(db)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        _schema(schema)
        if type(receipt_sha256) is not str or _SHA.fullmatch(receipt_sha256) is None:
            raise packages.DeclarationAttachmentValidationError(['description_revision_review_receipt_invalid'])
        ledger = _ledger(draft, client_id, schema)
        entry = next((item for item in ledger['entries'] if item['receipt_sha256'] == receipt_sha256), None)
        if entry is None:
            raise packages.DeclarationAttachmentConflictError('description_revision_review_receipt_unavailable')
        try:
            preview = revision_links.preview_revision_description_link_in_session(db,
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
        # validated v2 request is stripped explicitly for that narrow call.
        historical = deepcopy(entry)
        historical['request']['link'] = {
            key: value for key, value in entry['request']['link'].items()
            if key not in {'contract_version', 'expected_revision_receipt_sha256'}}
        history = inspect_dataset_history_in_session(db, draft_id, actor_id, historical)
        if history['state'] == 'changed':
            state = 'stale_dataset_history'
        elif history['state'] == 'unavailable':
            state = 'history_unavailable'
        return {'contract_version': 2, 'scope': SCOPE, 'receipt_sha256': receipt_sha256,
                'state': state, 'dataset_history': history, 'review_recorded': True,
                'source_change_history_verified': False, 'protection_verified': False,
                'approved': False, 'changed': False, 'eligible_for_mapping': False,
                'business_rules_checked': False, 'ready_for_submission': False,
                'handoff_available': False}
