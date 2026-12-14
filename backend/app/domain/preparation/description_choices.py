"""Append-only editorial choice references, without wording approval or Apply.

Historical entries contain checked references and a wording digest, never an
actionable stored proposal. Only a fresh live composition may expose wording.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import re
from uuid import UUID

from pydantic import Field, ValidationError, field_validator
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_context_reviews as reviews
from . import description_links as links
from . import description_review_composition as composition
from . import description_sources as sources
from .description_facts import _Strict, _safe


KEY = '_preparation_description_choices_v1'
SCOPE = 'description_editorial_choice_record_only'
OBSERVATION_SCOPE = 'current_editorial_candidate_reference_only'
# Historical v1 journal semantics. A later runtime policy/formatter version
# must not retroactively make these structurally valid references unreadable.
RECORDED_POLICY_VERSION = 2
RECORDED_COMPOSER_VERSION = 2
RECORDED_FORMATTER_VERSION = 1
RECORDED_PREVIEW_CONTRACT_VERSION = 1
RECORDED_PREVIEW_SCOPE = 'current_selected_review_claims_editorial_preview_only'
RECORDED_COMPOSER_CONTRACT_VERSION = 1
RECORDED_COMPOSER_SCOPE = 'acknowledged_claim_alternatives_only'
RECORDED_POLICY_CONTRACT_VERSION = 1
RECORDED_POLICY_SCOPE = 'unverified_description_fact_claims'
_SHA = re.compile(r'[0-9a-f]{64}\Z')
_OBSERVATION_KEYS = {
    'contract_version', 'scope', 'preview_contract_version', 'preview_scope',
    'composer_contract_version', 'composer_version', 'composer_scope',
    'formatter_version',
    'policy_contract_version', 'policy_version', 'policy_scope',
    'dataset_id', 'dataset_sha256', 'preflight_fingerprint',
    'target_goods_item_number', 'target_sha256',
    'review_ledger_revision', 'review_ledger_sha256',
    'selected_review_receipt_sha256s', 'review_bundle_result_sha256',
    'review_policy_result_sha256', 'policy_result_fingerprint',
    'composition_result_sha256', 'wording_sha256',
}
_ENTRY_KEYS = {
    'scope', 'schema', 'revision', 'request', 'record_id', 'draft_id',
    'client_id', 'actor_id', 'recorded_at', 'intent_sha256', 'observation',
    'observation_sha256', 'receipt_sha256',
}
_FALSE_PREVIEW_FLAGS = (
    'protection_verified', 'source_change_history_verified',
    'context_change_history_verified', 'same_item_verified',
    'source_role_verified', 'semantic_fact_verified',
    'source_evidence_verified', 'description_sufficiency_assessed',
    'complete', 'approved', 'changed', 'eligible_for_mapping',
    'business_rules_checked', 'ready_for_submission', 'handoff_available',
)


class ChoiceIn(_Strict):
    contract_version: int = Field(strict=True)
    request_id: str = Field(strict=True, max_length=36)
    expected_revision: int = Field(strict=True, ge=0, le=20)
    expected_composition_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    composition: composition.DescriptionReviewCompositionIn
    reason: str = Field(strict=True, min_length=3, max_length=1000)
    _text = field_validator('reason')(_safe)

    @field_validator('contract_version')
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError('description_choice_version_invalid')
        return value

    @field_validator('request_id')
    @classmethod
    def canonical_uuid(cls, value):
        if str(UUID(value)) != value:
            raise ValueError('description_choice_uuid_invalid')
        return value


def _fail(reason='description_choice_ledger_invalid'):
    raise packages.DeclarationAttachmentConflictError(reason)


def _entry_intent(schema, draft_id, client_id, actor_id, record_id, request):
    return sources.artifact_digest({
        'schema': schema, 'draft_id': draft_id, 'client_id': client_id,
        'actor_id': actor_id, 'record_id': record_id, 'request': request})


def _sha(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def _positive(value):
    return type(value) is int and 1 <= value <= 2**63 - 1


def _compact_observation(preview):
    """Bind current displayable wording by hash, without retaining its text."""
    if (type(preview) is not dict or preview.get('state') != 'editorial_candidate_requires_review'
            or preview.get('blockers') != [] or type(preview.get('proposed_wording')) is not str
            or not 1 <= len(preview['proposed_wording']) <= 512
            or preview.get('approved_final_text') is not None
            or preview.get('requires_reverification') is not True
            or any(preview.get(key) is not False for key in _FALSE_PREVIEW_FLAGS)
            or not _sha(preview.get('result_sha256'))
            or preview['result_sha256'] != sources.artifact_digest(
                {key: value for key, value in preview.items() if key != 'result_sha256'})):
        _fail('description_choice_composition_blocked')
    policy = preview['review_policy_preview']
    bundle = policy['review_bundle']
    composer = preview['claim_composition']
    result = {
        'contract_version': 1, 'scope': OBSERVATION_SCOPE,
        'preview_contract_version': preview['contract_version'],
        'preview_scope': preview['scope'],
        'composer_contract_version': composer['contract_version'],
        'composer_version': composer['composition_version'],
        'composer_scope': composer['scope'],
        'formatter_version': composer['formatting_only']['formatter_version'],
        'policy_contract_version': policy['policy_report']['contract_version'],
        'policy_version': policy['policy_report']['policy_version'],
        'policy_scope': policy['policy_report']['scope'],
        'dataset_id': bundle['dataset_id'],
        'dataset_sha256': bundle['dataset_sha256'],
        'preflight_fingerprint': bundle['preflight_fingerprint'],
        'target_goods_item_number': bundle['target']['goods_item_number'],
        'target_sha256': bundle['target']['target_sha256'],
        'review_ledger_revision': bundle['ledger_revision'],
        'review_ledger_sha256': bundle['ledger_sha256'],
        'selected_review_receipt_sha256s': [item['receipt_sha256']
                                             for item in bundle['selected_entries']],
        'review_bundle_result_sha256': bundle['result_sha256'],
        'review_policy_result_sha256': policy['result_sha256'],
        'policy_result_fingerprint': policy['policy_report']['result_fingerprint'],
        'composition_result_sha256': preview['result_sha256'],
        'wording_sha256': hashlib.sha256(preview['proposed_wording'].encode('utf-8')).hexdigest(),
    }
    sources.artifact_digest(result)
    return result


def _valid_observation(observation, request, review_ledger, record_id):
    if type(observation) is not dict or set(observation) != _OBSERVATION_KEYS:
        return False
    selection = request.composition.review_selection
    if (type(observation['contract_version']) is not int or observation['contract_version'] != 1
            or observation['scope'] != OBSERVATION_SCOPE
            or type(observation['preview_contract_version']) is not int
            or observation['preview_contract_version'] != RECORDED_PREVIEW_CONTRACT_VERSION
            or observation['preview_scope'] != RECORDED_PREVIEW_SCOPE
            or type(observation['composer_contract_version']) is not int
            or observation['composer_contract_version'] != RECORDED_COMPOSER_CONTRACT_VERSION
            or type(observation['composer_version']) is not int
            or observation['composer_version'] != RECORDED_COMPOSER_VERSION
            or observation['composer_scope'] != RECORDED_COMPOSER_SCOPE
            or type(observation['formatter_version']) is not int
            or observation['formatter_version'] != RECORDED_FORMATTER_VERSION
            or type(observation['policy_contract_version']) is not int
            or observation['policy_contract_version'] != RECORDED_POLICY_CONTRACT_VERSION
            or type(observation['policy_version']) is not int
            or observation['policy_version'] != RECORDED_POLICY_VERSION
            or observation['policy_scope'] != RECORDED_POLICY_SCOPE
            or not _positive(observation['dataset_id'])
            or observation['dataset_id'] != selection.expected_dataset_id
            or observation['dataset_sha256'] != selection.expected_dataset_sha256
            or observation['preflight_fingerprint'] != selection.expected_preflight_fingerprint
            or type(observation['target_goods_item_number']) is not int
            or observation['target_goods_item_number'] != selection.target_goods_item_number
            or observation['target_sha256'] != selection.expected_target_sha256
            or type(observation['review_ledger_revision']) is not int
            or not 1 <= observation['review_ledger_revision'] <= review_ledger['revision']
            or observation['review_ledger_revision'] != selection.expected_ledger_revision
            or observation['review_policy_result_sha256'] != request.composition.expected_review_policy_sha256
            or observation['policy_result_fingerprint'] != request.composition.expected_policy_result_fingerprint
            or observation['composition_result_sha256'] != request.expected_composition_sha256
            or any(not _sha(observation[key]) for key in (
                'dataset_sha256', 'preflight_fingerprint', 'target_sha256',
                'review_ledger_sha256', 'review_bundle_result_sha256',
                'review_policy_result_sha256', 'policy_result_fingerprint',
                'composition_result_sha256', 'wording_sha256'))):
        return False
    selected = observation['selected_review_receipt_sha256s']
    if (type(selected) is not list or not 1 <= len(selected) <= 20
            or any(not _sha(value) for value in selected) or len(set(selected)) != len(selected)):
        return False
    prefix = {'version': 3, 'revision': observation['review_ledger_revision'],
              'entries': review_ledger['entries'][:observation['review_ledger_revision']]}
    if observation['review_ledger_sha256'] != sources.artifact_digest(prefix):
        return False
    matching_entries = [entry for entry in prefix['entries']
                        if entry['record_id'] == record_id and
                        entry['request']['link']['target_goods_item_number'] ==
                            observation['target_goods_item_number']]
    if any(link_value != observation[observed_key]
           for entry in matching_entries
           for link_value, observed_key in (
               (entry['request']['link']['expected_dataset_id'], 'dataset_id'),
               (entry['request']['link']['expected_dataset_sha256'], 'dataset_sha256'),
               (entry['request']['link']['expected_preflight_fingerprint'],
                'preflight_fingerprint'),
               (entry['request']['link']['target_goods_item_number'],
                'target_goods_item_number'),
               (entry['request']['link']['expected_target_sha256'], 'target_sha256'))):
        return False
    return ([entry['receipt_sha256'] for entry in matching_entries] == selected
            and set(selected) == set(selection.receipt_sha256s))


def _ledger(draft, client_id, schema, review_ledger):
    value = (draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []})
    try:
        sources.artifact_digest(value)  # Bound stored JSON before traversal/copy.
        if (type(value) is not dict or set(value) != {'version', 'revision', 'entries'}
                or type(value['version']) is not int or value['version'] != 1
                or type(value['revision']) is not int or type(value['entries']) is not list
                or value['revision'] != len(value['entries']) or len(value['entries']) > 20):
            _fail()
        seen = set()
        for number, entry in enumerate(value['entries'], 1):
            if type(entry) is not dict or set(entry) != _ENTRY_KEYS:
                _fail()
            request = ChoiceIn.model_validate(entry['request'])
            canonical = request.model_dump(mode='json')
            timestamp = datetime.fromisoformat(entry['recorded_at'])
            if (entry['scope'] != SCOPE or entry['schema'] != schema
                    or type(entry['revision']) is not int or entry['revision'] != number
                    or request.expected_revision != number - 1
                    or type(entry['draft_id']) is not int or entry['draft_id'] != draft.id
                    or type(entry['client_id']) is not int or entry['client_id'] != client_id
                    or not _positive(entry['actor_id']) or not _positive(entry['record_id'])
                    or type(entry['recorded_at']) is not str or timestamp.tzinfo is None
                    or timestamp.utcoffset() is None
                    or timestamp.isoformat() != entry['recorded_at']
                    or request.request_id in seen
                    or packages._digest(entry['request']) != packages._digest(canonical)
                    or not _sha(entry['intent_sha256'])
                    or entry['intent_sha256'] != _entry_intent(schema, draft.id, client_id,
                        entry['actor_id'], entry['record_id'], canonical)
                    or not _valid_observation(entry['observation'], request,
                                              review_ledger, entry['record_id'])
                    or not _sha(entry['observation_sha256'])
                    or entry['observation_sha256'] != sources.artifact_digest(entry['observation'])
                    or not _sha(entry['receipt_sha256'])
                    or entry['receipt_sha256'] != sources.artifact_digest(
                        {key: item for key, item in entry.items() if key != 'receipt_sha256'})):
                _fail()
            seen.add(request.request_id)
    except (ValidationError, ValueError, TypeError, KeyError, OverflowError,
            RecursionError, AttributeError):
        _fail()
    return deepcopy(value)


def _response(ledger, *, changed=False, replayed=False):
    return {'contract_version': 1, 'scope': SCOPE, 'state': 'historical_untrusted',
            'revision': ledger['revision'], 'entries': deepcopy(ledger['entries']),
            'changed': changed, 'replayed': replayed,
            'proposed_wording': None, 'approved_final_text': None,
            'requires_reverification': True,
            'protection_verified': False, 'source_change_history_verified': False,
            'context_change_history_verified': False, 'same_item_verified': False,
            'source_role_verified': False, 'semantic_fact_verified': False,
            'source_evidence_verified': False, 'description_sufficiency_assessed': False,
            'complete': False, 'approved': False, 'eligible_for_mapping': False,
            'business_rules_checked': False, 'ready_for_submission': False,
            'handoff_available': False}


def _guard(db, schema, *ids):
    reviews.legacy_reviews._ids(*ids)
    reviews._schema(schema)
    if db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql':
        _fail('description_choice_unavailable')
    reviews._read_committed(db)


def _state(db, schema, draft_id, actor_id, record_id):
    report, targets = links._context(db, draft_id, actor_id, record_id)
    draft, docs, client_id = packages._context(db, draft_id, actor_id)
    review_ledger = reviews._ledger(draft, client_id, schema)
    choices = _ledger(draft, client_id, schema, review_ledger)
    witness = packages._digest({'report': report, 'targets': targets,
                                'context': packages._snapshot(draft, docs),
                                'review_ledger': review_ledger, 'choice_ledger': choices,
                                'client_id': client_id})
    return draft, client_id, review_ledger, choices, witness


def inspect_description_choices(schema, draft_id, actor_id):
    with packages.SessionLocal() as db:
        _guard(db, schema, draft_id, actor_id)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        return _response(_ledger(draft, client_id, schema,
                                 reviews._ledger(draft, client_id, schema)))


def record_description_choice(schema, draft_id, actor_id, record_id, payload):
    """Append a checked editorial intent; the existing audit helper commits it."""
    with packages.SessionLocal() as db:
        _guard(db, schema, draft_id, actor_id, record_id)
        draft, client_id, review_ledger, ledger, witness = _state(
            db, schema, draft_id, actor_id, record_id)
        request = ChoiceIn.model_validate(payload)
        normalized = request.model_dump(mode='json')
        intent = _entry_intent(schema, draft_id, client_id, actor_id, record_id, normalized)
        prior = next((entry for entry in ledger['entries']
                      if entry['request']['request_id'] == request.request_id), None)
        if prior is not None:
            if prior['intent_sha256'] != intent:
                _fail('description_choice_request_reused')
            return _response(ledger, replayed=True)
        if request.expected_revision != ledger['revision'] or ledger['revision'] >= 20:
            _fail('description_choice_revision_changed')
        first = composition.preview_review_composition_in_session(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, payload=request.composition)
        if first['result_sha256'] != request.expected_composition_sha256:
            _fail('description_choice_composition_stale')
        compact = _compact_observation(first)
        _, refreshed_client, _, _, refreshed = _state(db, schema, draft_id, actor_id, record_id)
        if refreshed_client != client_id or refreshed != witness:
            _fail('description_choice_changed_during_record')
        final = composition.preview_review_composition_in_session(
            db, schema=schema, draft_id=draft_id, actor_id=actor_id,
            record_id=record_id, payload=request.composition)
        if (packages._digest(final) != packages._digest(first)
                or final['result_sha256'] != request.expected_composition_sha256
                or packages._digest(_compact_observation(final)) != packages._digest(compact)):
            _fail('description_choice_changed_during_record')
        draft, final_client, final_reviews, final_ledger, final_witness = _state(
            db, schema, draft_id, actor_id, record_id)
        if final_client != client_id or final_witness != witness:
            _fail('description_choice_changed_during_record')
        entry = {'scope': SCOPE, 'schema': schema, 'revision': ledger['revision'] + 1,
                 'request': normalized, 'record_id': record_id, 'draft_id': draft_id,
                 'client_id': client_id, 'actor_id': actor_id,
                 'recorded_at': datetime.now(timezone.utc).isoformat(),
                 'intent_sha256': intent, 'observation': compact,
                 'observation_sha256': sources.artifact_digest(compact)}
        entry['receipt_sha256'] = sources.artifact_digest(entry)
        updated = {'version': 1, 'revision': entry['revision'],
                   'entries': [*final_ledger['entries'], entry]}
        sources.artifact_digest(updated)  # Entire ledger limit before dirty write.
        draft.extracted_data = {**draft.extracted_data, KEY: updated}
        _ledger(draft, client_id, schema, final_reviews)
        packages.log_event_system(db, 'preparation_description_choice_recorded',
            client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft_id, 'record_id': record_id,
                       'revision': entry['revision'], 'request_id': request.request_id,
                       'receipt_sha256': entry['receipt_sha256'],
                       'observation_sha256': entry['observation_sha256'],
                       'composition_result_sha256': compact['composition_result_sha256']})
        return _response(updated, changed=True)


def inspect_description_choice_freshness(schema, draft_id, actor_id, receipt_sha256):
    """Only exact current recomposition may expose a non-final proposal."""
    with packages.SessionLocal() as db:
        _guard(db, schema, draft_id, actor_id)
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        if not _sha(receipt_sha256):
            raise packages.DeclarationAttachmentValidationError(
                ['description_choice_receipt_invalid'])
        ledger = _ledger(draft, client_id, schema,
                         reviews._ledger(draft, client_id, schema))
        entry = next((item for item in ledger['entries']
                      if item['receipt_sha256'] == receipt_sha256), None)
        if entry is None:
            _fail('description_choice_receipt_unavailable')
        state = 'stale_or_unavailable'
        wording = None
        try:
            with db.begin_nested():
                # A removed/noneditable record is stale; an actor access denial
                # still propagates to the caller unchanged.
                links._context(db, draft_id, actor_id, entry['record_id'])
                _, _, _, before_choices, before_witness = _state(
                    db, schema, draft_id, actor_id, entry['record_id'])
                if packages._digest(before_choices) != packages._digest(ledger):
                    _fail('description_choice_changed_during_freshness')
                preview = composition.preview_review_composition_in_session(
                    db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                    record_id=entry['record_id'], payload=entry['request']['composition'])
                _, _, _, after_choices, after_witness = _state(
                    db, schema, draft_id, actor_id, entry['record_id'])
                if (preview['result_sha256'] == entry['request']['expected_composition_sha256']
                        and after_witness == before_witness
                        and packages._digest(after_choices) == packages._digest(ledger)
                        and packages._digest(_compact_observation(preview)) ==
                            packages._digest(entry['observation'])):
                    state = 'current_editorial_candidate_requires_review'
                    wording = preview['proposed_wording']
        except packages.DeclarationAttachmentAccessError:
            raise
        except (packages.DeclarationAttachmentError, ValidationError, SQLAlchemyError,
                ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError):
            pass
        result = _response({'revision': ledger['revision'], 'entries': []})
        result.update(state=state, receipt_sha256=receipt_sha256,
                      historical_choice_recorded=True, proposed_wording=wording)
        result.pop('entries')
        return result
