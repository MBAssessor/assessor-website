"""One explicitly reviewed editorial choice into one new saved draft version.

This is a local draft edit, not an approval, mapping decision, or submission.
The choice is reobserved before writing. Its ordinary freshness intentionally
expires after the description changes, so a separate source-only observation
guards the interval between the insert and the sole audit commit.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re
import unicodedata
from uuid import UUID

from pydantic import Field, ValidationError, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight, mass_freshness, mass_proposal, saved_forms
from app.domain.preparation.reference_apply import _unchanged_source_context
from app.services.customs_forms import profile
from app.services.record_template import clean_tree
from . import description_choices as choices
from . import description_context_reviews as reviews
from . import description_context_binding as contexts
from . import description_document_batch as batch
from . import description_links as links
from . import description_revision_binding as revisions
from . import description_context_links as v3
from . import description_review_composition as composition
from . import description_sources as sources
from .description_facts import _Strict


KEY = '_preparation_description_applies_v1'
PROOF_KEY = 'preparation_description_apply_v1'
SCOPE = 'saved_draft_description_editorial_apply_only'
MAX_ENTRIES = 20
MAX_DATASET_BYTES = 4_000_000
_SHA = re.compile(r'[0-9a-f]{64}\Z')
_RECEIPT_KEYS = {'contract_version', 'scope', 'revision', 'schema', 'draft_id',
                 'client_id', 'record_id', 'actor_id', 'created_at', 'request',
                 'intent_sha256', 'source_version_no', 'proof', 'result',
                 'receipt_sha256'}
_RESULT_KEYS = {'dataset_id', 'version_no', 'dataset_sha256', 'preflight_fingerprint'}
_PROOF_KEYS = {'contract_version', 'scope', 'draft_id', 'client_id', 'record_id',
               'actor_id', 'created_at', 'request_id', 'source_dataset_id',
               'source_dataset_sha256', 'source_version_no', 'choice_receipt_sha256',
               'composition_result_sha256', 'target_goods_item_number',
               'source_target_sha256', 'previous_description_sha256',
               'wording_sha256', 'reviewed_overwrite', 'reason',
               'business_rules_checked', 'ready_for_submission', 'handoff_available'}


def _fail(code='description_apply_unavailable'):
    raise packages.DeclarationAttachmentConflictError(code)


def _sha(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def _positive(value):
    return type(value) is int and 1 <= value < 2**63


def _printable(value):
    return (type(value) is str and bool(value.strip())
            and all(unicodedata.category(char)[0] != 'C'
                    and unicodedata.category(char) not in {'Zl', 'Zp'}
                    for char in value))


class DescriptionApplyIn(_Strict):
    contract_version: int = Field(strict=True)
    request_id: str = Field(strict=True, max_length=36)
    expected_revision: int = Field(strict=True, ge=0, le=MAX_ENTRIES)
    expected_choice_receipt_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_composition_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_dataset_id: int = Field(strict=True, ge=1)
    expected_dataset_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_preflight_fingerprint: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    target_goods_item_number: int = Field(strict=True, ge=1, le=99999)
    expected_target_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    reviewed_overwrite: bool = Field(strict=True)
    reason: str = Field(strict=True, min_length=3, max_length=1000)

    @field_validator('contract_version')
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError('description_apply_version_invalid')
        return value

    @field_validator('request_id')
    @classmethod
    def canonical_uuid(cls, value):
        if str(UUID(value)) != value:
            raise ValueError('description_apply_uuid_invalid')
        return value

    @field_validator('reason')
    @classmethod
    def safe_reason(cls, value):
        if not _printable(value):
            raise ValueError('description_apply_reason_invalid')
        return value

    @model_validator(mode='after')
    def explicit_review(self):
        if self.reviewed_overwrite is not True:
            raise ValueError('description_apply_overwrite_review_required')
        return self


def _guard(db, schema, *ids):
    reviews.legacy_reviews._ids(*ids)
    reviews._schema(schema)
    if db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql':
        _fail()
    reviews._read_committed(db)


def _intent(schema, draft_id, client_id, actor_id, record_id, request):
    return sources.artifact_digest({'schema': schema, 'draft_id': draft_id,
        'client_id': client_id, 'actor_id': actor_id, 'record_id': record_id,
        'request': request})


def _proof(draft_id, client_id, record_id, actor_id, request, source_row,
           previous, wording, created_at):
    return {'contract_version': 1, 'scope': SCOPE, 'draft_id': draft_id,
            'client_id': client_id, 'record_id': record_id, 'actor_id': actor_id,
            'created_at': created_at, 'request_id': request.request_id,
            'source_dataset_id': source_row['id'],
            'source_dataset_sha256': source_row['dataset_sha256'],
            'source_version_no': source_row['version_no'],
            'choice_receipt_sha256': request.expected_choice_receipt_sha256,
            'composition_result_sha256': request.expected_composition_sha256,
            'target_goods_item_number': request.target_goods_item_number,
            'source_target_sha256': request.expected_target_sha256,
            'previous_description_sha256': hashlib.sha256(previous.encode('utf-8')).hexdigest(),
            'wording_sha256': hashlib.sha256(wording.encode('utf-8')).hexdigest(),
            'reviewed_overwrite': True, 'reason': request.reason,
            'business_rules_checked': False, 'ready_for_submission': False,
            'handoff_available': False}


def _description_spec():
    matches = []
    def walk(node):
        if node.get('path') == 'IE515.Declaration.GoodsShipment.GoodsItem.descriptionOfGoods':
            matches.append(node)
        for child in node.get('children', []):
            walk(child)
    walk(profile(form_preflight.PROFILE)['tree'])
    if (len(matches) != 1 or matches[0].get('tag') != 'descriptionOfGoods'
            or matches[0].get('facets') != {
                'base': 'string', 'maxLength': '512',
                'pattern': [r'\S(.|\r|\n)*\S|\S']}
            or matches[0].get('min') != 1 or matches[0].get('max') != 1
            or matches[0].get('children') != []):
        _fail('description_apply_profile_unavailable')
    return matches[0]


def _candidate(source, number, expected_target_sha, wording, proof=None):
    if (not _printable(wording) or len(wording) > 512
            or len(wording.encode('utf-8')) > 2048
            or wording[0].isspace() or wording[-1].isspace()):
        _fail('description_apply_wording_invalid')
    _description_spec()
    data = deepcopy(source)
    meta = data.get('metadata')
    tree = meta.get('declaration_template') if type(meta) is dict else None
    if type(tree) is not dict or clean_tree(tree) != tree:
        _fail('description_apply_source_invalid')
    nodes, _ = mass_proposal._targets(tree)
    node = nodes.get(number)
    if node is None or sources.artifact_digest(node) != expected_target_sha:
        _fail('description_apply_target_stale')
    leaves = [child for child in node['children'] if child['tag'] == 'descriptionOfGoods']
    if len(leaves) != 1 or leaves[0].get('children') != [] or type(leaves[0].get('text')) is not str:
        _fail('description_apply_target_ambiguous')
    previous = leaves[0]['text']
    if previous == wording:
        _fail('description_apply_no_change')
    leaves[0]['text'] = wording
    if proof is not None:
        data['metadata'][PROOF_KEY] = deepcopy(proof)
        data['metadata']['template_review_required'] = True
    return data, previous


def _source_only(db, *, schema, draft_id, actor_id, record_id, selected_entries):
    """Fresh source bytes and metadata with report/targets deliberately excluded."""
    scope = {'schema': schema, 'draft_id': draft_id, 'actor_id': actor_id,
             'record_id': record_id}
    expected, requests = {}, []
    for entry in selected_entries:
        link = v3.ContextDescriptionLinkIn.model_validate(entry['request']['link'])
        evidence = link.evidence.request
        hashes = {'original': evidence.expected_original_sha256,
                  'extraction': evidence.expected_extraction_sha256}
        if evidence.document_id in expected and expected[evidence.document_id] != hashes:
            _fail('description_apply_source_ambiguous')
        expected[evidence.document_id] = hashes
        requests.append(link)
    if not 1 <= len(requests) <= 20:
        _fail('description_apply_source_unavailable')
    identity = batch._identity(db, schema)
    resolved, discovery = batch._resolve(db, scope, expected)
    resolution_digest = packages._digest(discovery)
    batch._lock_discovered(db, scope, resolved, identity)

    def metadata():
        resolved_now, actual = batch._resolve(db, scope, expected)
        if packages._digest(actual) != resolution_digest:
            _fail('description_apply_source_changed')
        identity_now = batch._identity(db, schema)
        if packages._digest(identity_now) != packages._digest(identity):
            _fail('description_apply_source_changed')
        catalog = revisions.inspect_ingest_protection_snapshot_in_session(db, schema=schema)
        if (not catalog['current_checks_match'] or catalog['identity_binding'] != {
                key: identity_now[key] for key in ('database_oid', 'schema_oid', 'source_relation_oid')}):
            _fail('description_apply_source_changed')
        documents = {}
        for document_id, (draft, doc, job, client_id) in sorted(resolved_now.items()):
            row = batch._lock_ingest(db, schema, job.id)
            revision = revisions.observe_ingest_revision_in_session(
                db, schema=schema, ingest_id=job.id, token=job.token)
            content_identity = {'document_id': doc.id, 'original_sha256': doc.sha256}
            rows = contexts._linked_rows(db, schema=schema, draft_id=draft_id,
                draft=draft, client_id=client_id, content=content_identity,
                oids=identity_now['relation_oids'])
            observations = contexts._observations(db, schema=schema, rows=rows) if rows is not None else None
            if (row['token'] != job.token or row['source_oid'] != identity_now['source_relation_oid']
                    or row['database_oid'] != identity_now['database_oid']
                    or row['schema_oid'] != identity_now['schema_oid']
                    or revision['state'] != 'observed_untrusted' or observations is None):
                _fail('description_apply_source_changed')
            documents[document_id] = {'ingest_row': dict(row), 'revision': revision,
                'context_rows': rows, 'link_identity': contexts._link_identity(draft, client_id, rows),
                'context_observations': observations}
        return {'scope': scope, 'resolution': actual, 'identity': identity_now,
                'catalog': catalog, 'documents': documents}

    initial = deepcopy(metadata())
    first_observations, first_contents = deepcopy(batch._content_pass(
        db, scope, expected, resolution_digest, requests))
    last_observations, last_contents = deepcopy(batch._content_pass(
        db, scope, expected, resolution_digest, requests))
    final = deepcopy(metadata())
    if (packages._digest(initial) != packages._digest(final)
            or packages._digest(first_observations) != packages._digest(last_observations)
            or packages._digest(first_contents) != packages._digest(last_contents)):
        _fail('description_apply_source_changed')
    return packages._digest({'metadata': final, 'observations': last_observations,
                             'contents': last_contents})


def _checked_source_only(db, **kwargs):
    try:
        return _source_only(db, **kwargs)
    except (OSError, ValueError, TypeError, KeyError, OverflowError,
            RecursionError, AttributeError) as exc:
        raise packages.DeclarationAttachmentConflictError(
            'description_apply_source_unavailable') from exc


def _history_manifest(db, record_id, current_row, *, lock_existing=False):
    """Bind every retained raw/typed row, including older unrelated metadata.

    The pre-insert read locks the already retained rows for this transaction.
    The post-insert read allows exactly one appended row, checked separately.
    """
    try:
        if (type(current_row['version_no']) is not int
                or not 1 <= current_row['version_no'] <= mass_freshness.MAX_VERSIONS
                or not _positive(current_row['id'])):
            _fail('description_apply_history_changed')
        if lock_existing:
            locked = db.execute(text(
                'SELECT id,version_no FROM record_datasets WHERE record_id=:rid '
                'ORDER BY version_no LIMIT :limit FOR SHARE'),
                {'rid': record_id,
                 'limit': mass_freshness.MAX_VERSIONS + 1}).mappings().all()
            if (len(locked) != current_row['version_no'] or
                    [row['version_no'] for row in locked] !=
                    list(range(1, current_row['version_no'] + 1)) or
                    locked[-1]['id'] != current_row['id']):
                _fail('description_apply_history_changed')
        loaded = mass_freshness._history(db, record_id, current_row)
        chain = []
        for version, (row, snapshot) in sorted(loaded.items()):
            raw = row['dataset_json']
            if type(raw) is not str:
                _fail('description_apply_history_changed')
            chain.append({'version_no': version, 'id': row['id'],
                          'stored_dataset_sha256': row['dataset_sha256'],
                          'raw_utf8_sha256': hashlib.sha256(
                              raw.encode('utf-8', errors='strict')).hexdigest(),
                          'parsed_sha256': packages._digest(deepcopy(snapshot))})
        if (not chain or len(chain) > mass_freshness.MAX_VERSIONS
                or len(chain) != current_row['version_no']
                or [item['version_no'] for item in chain] !=
                    list(range(1, current_row['version_no'] + 1))
                or sum(len(row['dataset_json']) for row, _ in loaded.values())
                    > mass_freshness.MAX_HISTORY_CHARS
                or chain[-1]['id'] != current_row['id']):
            _fail('description_apply_history_changed')
        return chain
    except (mass_freshness._Problem, ValueError, TypeError, KeyError,
            UnicodeError, OverflowError, RecursionError, AttributeError) as exc:
        raise packages.DeclarationAttachmentConflictError(
            'description_apply_history_unavailable') from exc


def _ledger(draft, client_id, schema, review_ledger, choice_ledger):
    data = draft.extracted_data
    value = data.get(KEY, {'version': 1, 'revision': 0, 'entries': []}) if type(data) is dict else None
    try:
        sources.artifact_digest(value)
        if (type(value) is not dict or set(value) != {'version', 'revision', 'entries'}
                or type(value['version']) is not int or value['version'] != 1
                or type(value['revision']) is not int or type(value['entries']) is not list
                or value['revision'] != len(value['entries']) or len(value['entries']) > MAX_ENTRIES):
            _fail('description_apply_ledger_invalid')
        linked = {row['record_id'] for row in saved_forms._ledger(draft)['items']}
        choices_by_receipt = {row['receipt_sha256']: row for row in choice_ledger['entries']}
        seen = set()
        for index, entry in enumerate(value['entries'], 1):
            if type(entry) is not dict or set(entry) != _RECEIPT_KEYS:
                _fail('description_apply_ledger_invalid')
            request = DescriptionApplyIn.model_validate(entry['request'])
            normalized = request.model_dump(mode='json')
            result, proof = entry['result'], entry['proof']
            if (type(result) is not dict or set(result) != _RESULT_KEYS
                    or type(proof) is not dict or set(proof) != _PROOF_KEYS
                    or type(entry['contract_version']) is not int or entry['contract_version'] != 1
                    or entry['scope'] != SCOPE or entry['schema'] != schema
                    or type(entry['revision']) is not int or entry['revision'] != index
                    or type(entry['draft_id']) is not int or entry['draft_id'] != draft.id
                    or type(entry['client_id']) is not int or entry['client_id'] != client_id
                    or not _positive(entry['record_id']) or entry['record_id'] not in linked
                    or not _positive(entry['actor_id'])
                    or not saved_forms._valid_time(entry['created_at'])
                    or request.expected_revision != index - 1
                    or request.request_id in seen
                    or packages._digest(normalized) != packages._digest(entry['request'])
                    or not _positive(entry['source_version_no'])
                    or not _positive(result['dataset_id'])
                    or type(result['version_no']) is not int
                    or result['version_no'] != entry['source_version_no'] + 1
                    or any(not _sha(result[key]) for key in
                           ('dataset_sha256', 'preflight_fingerprint'))
                    or request.expected_choice_receipt_sha256 not in choices_by_receipt
                    or choices_by_receipt[request.expected_choice_receipt_sha256]['record_id'] != entry['record_id']
                    or request.expected_composition_sha256 != choices_by_receipt[
                        request.expected_choice_receipt_sha256]['observation']['composition_result_sha256']
                    or proof['wording_sha256'] != choices_by_receipt[
                        request.expected_choice_receipt_sha256]['observation']['wording_sha256']
                    or any(choices_by_receipt[request.expected_choice_receipt_sha256]
                           ['observation'][observed] != expected for observed, expected in (
                        ('dataset_id', request.expected_dataset_id),
                        ('dataset_sha256', request.expected_dataset_sha256),
                        ('preflight_fingerprint', request.expected_preflight_fingerprint),
                        ('target_goods_item_number', request.target_goods_item_number),
                        ('target_sha256', request.expected_target_sha256)))
                    or packages._digest(proof) != packages._digest(_proof(
                        entry['draft_id'], client_id, entry['record_id'],
                        entry['actor_id'], request,
                        {'id': request.expected_dataset_id,
                         'dataset_sha256': request.expected_dataset_sha256,
                         'version_no': entry['source_version_no']},
                        # The previous literal is represented only by its hash.
                        '', '', entry['created_at']) | {
                        'previous_description_sha256': proof['previous_description_sha256'],
                        'wording_sha256': proof['wording_sha256']})
                    or not _sha(proof['previous_description_sha256'])
                    or not _sha(proof['wording_sha256'])
                    or entry['intent_sha256'] != _intent(schema, draft.id, client_id,
                        entry['actor_id'], entry['record_id'], normalized)
                    or entry['receipt_sha256'] != sources.artifact_digest({
                        key: item for key, item in entry.items() if key != 'receipt_sha256'})):
                _fail('description_apply_ledger_invalid')
            seen.add(request.request_id)
    except (ValidationError, ValueError, TypeError, KeyError, OverflowError,
            RecursionError, AttributeError, UnicodeError) as exc:
        raise packages.DeclarationAttachmentConflictError('description_apply_ledger_invalid') from exc
    return deepcopy(value)


def _response(entry, *, changed, replayed):
    result = entry['result']
    return {'contract_version': 1, 'scope': SCOPE, 'state': 'historical_apply_acknowledgement_only',
            'revision': entry['revision'], 'receipt_sha256': entry['receipt_sha256'],
            'record_id': entry['record_id'], 'source_dataset_id': entry['request']['expected_dataset_id'],
            'dataset_id': result['dataset_id'], 'version_no': result['version_no'],
            'dataset_sha256': result['dataset_sha256'],
            'preflight_fingerprint': result['preflight_fingerprint'],
            'changed': changed, 'replayed': replayed, 'template_review_required': True,
            'proposed_wording': None, 'approved_final_text': None,
            'approved': False, 'business_rules_checked': False,
            'ready_for_submission': False, 'handoff_available': False}


def inspect_description_applies(schema, draft_id, actor_id):
    """Read validated historical Apply references without source or wording claims."""
    with packages.SessionLocal() as db:
        _guard(db, schema, draft_id, actor_id)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        review_ledger = reviews._ledger(draft, client_id, schema)
        choice_ledger = choices._ledger(draft, client_id, schema, review_ledger)
        ledger = _ledger(draft, client_id, schema, review_ledger, choice_ledger)
        return {'contract_version': 1, 'scope': SCOPE, 'state': 'historical_untrusted',
                'revision': ledger['revision'], 'entries': ledger['entries'],
                'proposed_wording': None, 'approved_final_text': None,
                'approved': False, 'business_rules_checked': False,
                'ready_for_submission': False, 'handoff_available': False,
                'requires_reverification': True}


def _replay(db, record_id, entry):
    request = DescriptionApplyIn.model_validate(entry['request'])
    result = entry['result']
    rows = db.execute(text('SELECT id,record_id,version_no,dataset_json,dataset_sha256 '
                           'FROM record_datasets WHERE record_id=:rid AND '
                           'version_no IN (:old,:new)'),
        {'rid': record_id, 'old': entry['source_version_no'],
         'new': result['version_no']}).mappings().all()
    if len(rows) != 2:
        _fail('description_apply_replay_stale')
    old, new = sorted(rows, key=lambda row: row['version_no'])
    if (old['id'] != request.expected_dataset_id
            or old['dataset_sha256'] != request.expected_dataset_sha256
            or new['id'] != result['dataset_id']
            or new['dataset_sha256'] != result['dataset_sha256']):
        _fail('description_apply_replay_stale')
    source = form_preflight._dataset(old['dataset_json'], old['dataset_sha256'])
    actual = form_preflight._dataset(new['dataset_json'], new['dataset_sha256'])
    nodes, _ = mass_proposal._targets(actual['metadata']['declaration_template'])
    node = nodes.get(request.target_goods_item_number)
    if node is None:
        _fail('description_apply_replay_stale')
    wording = form_preflight._leaf(node, ('descriptionOfGoods',), 'GoodsItem')
    expected, previous = _candidate(source, request.target_goods_item_number,
        request.expected_target_sha256, wording, entry['proof'])
    if (hashlib.sha256(previous.encode('utf-8')).hexdigest() !=
            entry['proof']['previous_description_sha256']
            or hashlib.sha256(wording.encode('utf-8')).hexdigest() !=
            entry['proof']['wording_sha256'] or packages._digest(expected) != packages._digest(actual)):
        _fail('description_apply_replay_stale')
    return _response(entry, changed=False, replayed=True)


def apply_description_choice(schema, draft_id, actor_id, record_id, payload):
    """Write one reviewed server wording; the existing audit logger alone commits."""
    with packages.SessionLocal() as db:
        _guard(db, schema, draft_id, actor_id, record_id)
        # Authorize and lock the actual linked, latest editable saved version
        # before inspecting caller input or opening any source original.
        report, targets = links._context(db, draft_id, actor_id, record_id)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        review_ledger = reviews._ledger(draft, client_id, schema)
        choice_ledger = choices._ledger(draft, client_id, schema, review_ledger)
        ledger = _ledger(draft, client_id, schema, review_ledger, choice_ledger)
        request = DescriptionApplyIn.model_validate(payload)
        normalized = request.model_dump(mode='json')
        intent = _intent(schema, draft_id, client_id, actor_id, record_id, normalized)
        prior = next((item for item in ledger['entries']
                      if item['request']['request_id'] == request.request_id), None)
        if prior is not None:
            if prior['intent_sha256'] != intent:
                _fail('description_apply_request_reused')
            return _replay(db, record_id, prior)
        if request.expected_revision != ledger['revision'] or ledger['revision'] >= MAX_ENTRIES:
            _fail('description_apply_revision_changed')
        if (request.expected_dataset_id != report['dataset_id']
                or request.expected_dataset_sha256 != report['dataset_sha256']
                or request.expected_preflight_fingerprint != report['fingerprint']):
            _fail('description_apply_dataset_stale')
        target = next((item for item in targets
                       if item['goods_item_number'] == request.target_goods_item_number), None)
        if target is None or target['target_sha256'] != request.expected_target_sha256:
            _fail('description_apply_target_stale')
        choice = next((item for item in choice_ledger['entries']
                       if item['receipt_sha256'] == request.expected_choice_receipt_sha256), None)
        if (choice is None or choice['record_id'] != record_id
                or choice['observation']['composition_result_sha256'] !=
                    request.expected_composition_sha256
                or any(choice['observation'][key] != value for key, value in (
                    ('dataset_id', request.expected_dataset_id),
                    ('dataset_sha256', request.expected_dataset_sha256),
                    ('preflight_fingerprint', request.expected_preflight_fingerprint),
                    ('target_goods_item_number', request.target_goods_item_number),
                    ('target_sha256', request.expected_target_sha256)))):
            _fail('description_apply_choice_unavailable')
        # Lock and bind the entire retained prefix before any live composition.
        # A valid older-row rewrite during source review cannot establish a new
        # baseline merely because it happened before the final INSERT.
        _, source_row, _, _ = links._locked_dataset(db, record_id, report)
        if source_row['version_no'] >= mass_freshness.MAX_VERSIONS:
            _fail('description_apply_history_limit')
        retained_before = _history_manifest(db, record_id, source_row,
                                            lock_existing=True)
        first = composition.preview_review_composition_in_session(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, payload=choice['request']['composition'])
        if (first['result_sha256'] != request.expected_composition_sha256
                or first['state'] != 'editorial_candidate_requires_review'
                or first['blockers'] != []
                or packages._digest(choices._compact_observation(first)) !=
                    packages._digest(choice['observation'])):
            _fail('description_apply_choice_stale')
        wording = first['proposed_wording']
        selected = set(choice['observation']['selected_review_receipt_sha256s'])
        entries = [item for item in review_ledger['entries']
                   if item['receipt_sha256'] in selected]
        if len(entries) != len(selected):
            _fail('description_apply_choice_stale')
        source_witness = _checked_source_only(db, schema=schema, draft_id=draft_id,
            actor_id=actor_id, record_id=record_id, selected_entries=entries)
        # Reobserve the choice after private source work, still on the original
        # dataset, before constructing or inserting any candidate.
        second = composition.preview_review_composition_in_session(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, payload=choice['request']['composition'])
        if packages._digest(first) != packages._digest(second):
            _fail('description_apply_choice_changed')
        current_report, current_targets = links._context(db, draft_id, actor_id, record_id)
        if (packages._digest(current_report) != packages._digest(report)
                or packages._digest(current_targets) != packages._digest(targets)):
            _fail('description_apply_context_changed')
        _, row, source, _ = links._locked_dataset(db, record_id, report)
        if (row['id'] != source_row['id'] or row['version_no'] != source_row['version_no']
                or row['dataset_sha256'] != source_row['dataset_sha256']):
            _fail('description_apply_dataset_stale')
        candidate, previous = _candidate(source, request.target_goods_item_number,
            request.expected_target_sha256, wording)
        now = datetime.now(timezone.utc)
        proof = _proof(draft_id, client_id, record_id, actor_id, request,
                       row, previous, wording, now.isoformat())
        candidate['metadata'][PROOF_KEY] = deepcopy(proof)
        candidate['metadata']['template_review_required'] = True
        try:
            encoded = json.dumps(candidate, ensure_ascii=False, sort_keys=True, allow_nan=False)
            raw = encoded.encode('utf-8', errors='strict')
        except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
            raise packages.DeclarationAttachmentConflictError(
                'description_apply_dataset_invalid') from exc
        if len(raw) > MAX_DATASET_BYTES:
            _fail('description_apply_dataset_limit')
        digest = hashlib.sha256(raw).hexdigest()
        version = row['version_no'] + 1
        if version >= 2**63:
            _fail('description_apply_version_limit')
        new_id = db.execute(text(
            "INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,"
            "status,created_at,created_by_user_id) "
            "VALUES(:rid,:version,:data,:sha,'draft',:now,:actor) RETURNING id"),
            {'rid': record_id, 'version': version, 'data': encoded,
             'sha': digest, 'now': now, 'actor': actor_id}).scalar_one()
        db.execute(text('UPDATE records SET updated_at=:now WHERE id=:rid'),
                   {'now': now, 'rid': record_id})
        if _checked_source_only(db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                        record_id=record_id, selected_entries=entries) != source_witness:
            _fail('description_apply_source_changed')
        draft, docs, refreshed_client = packages._context(db, draft_id, actor_id)
        refreshed_reviews = reviews._ledger(draft, refreshed_client, schema)
        refreshed_choices = choices._ledger(draft, refreshed_client, schema, refreshed_reviews)
        if (refreshed_client != client_id
                or packages._digest(refreshed_reviews) != packages._digest(review_ledger)
                or packages._digest(refreshed_choices) != packages._digest(choice_ledger)
                or packages._digest(_ledger(draft, client_id, schema,
                    refreshed_reviews, refreshed_choices)) != packages._digest(ledger)):
            _fail('description_apply_ledger_changed')
        fresh = form_preflight.inspect_saved_form_preflight_in_session(
            db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        _, inserted_row, inserted, _ = links._locked_dataset(db, record_id, fresh)
        if (fresh['dataset_id'] != new_id or fresh['version_no'] != version
                or fresh['dataset_sha256'] != digest or inserted_row['dataset_sha256'] != digest
                or packages._digest(inserted) != packages._digest(candidate)
                or packages._digest(_unchanged_source_context(fresh)) !=
                    packages._digest(_unchanged_source_context(report))):
            _fail('description_apply_result_stale')
        retained_after = _history_manifest(db, record_id, inserted_row)
        if (packages._digest(retained_after[:-1]) != packages._digest(retained_before)
                or len(retained_after) != len(retained_before) + 1
                or retained_after[-1] != {
                    'version_no': version, 'id': new_id,
                    'stored_dataset_sha256': digest,
                    'raw_utf8_sha256': hashlib.sha256(raw).hexdigest(),
                    'parsed_sha256': packages._digest(candidate)}):
            _fail('description_apply_history_changed')
        result = {'dataset_id': new_id, 'version_no': version,
                  'dataset_sha256': digest, 'preflight_fingerprint': fresh['fingerprint']}
        entry = {'contract_version': 1, 'scope': SCOPE, 'revision': ledger['revision'] + 1,
                 'schema': schema, 'draft_id': draft_id, 'client_id': client_id,
                 'record_id': record_id, 'actor_id': actor_id,
                 'created_at': now.isoformat(), 'request': normalized,
                 'intent_sha256': intent, 'source_version_no': row['version_no'],
                 'proof': proof, 'result': result}
        entry['receipt_sha256'] = sources.artifact_digest(entry)
        updated = {'version': 1, 'revision': entry['revision'],
                   'entries': [*ledger['entries'], entry]}
        sources.artifact_digest(updated)
        draft.extracted_data = {**draft.extracted_data, KEY: updated}
        _ledger(draft, client_id, schema, refreshed_reviews, refreshed_choices)
        packages.log_event_system(db, 'preparation_description_choice_applied',
            client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft_id, 'record_id': record_id,
                       'request_id': request.request_id, 'revision': entry['revision'],
                       'receipt_sha256': entry['receipt_sha256'],
                       'choice_receipt_sha256': request.expected_choice_receipt_sha256,
                       'source_dataset_id': row['id'], 'dataset_id': new_id,
                       'dataset_sha256': digest, 'composition_result_sha256':
                           request.expected_composition_sha256})
        return _response(entry, changed=True, replayed=False)
