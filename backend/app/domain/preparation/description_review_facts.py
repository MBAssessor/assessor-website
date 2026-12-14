"""Current selected v3 review observations projected to UNVERIFIED fact claims.

This internal read-only preview is neither semantic approval nor source-history
attestation. Identity values come only from selected explicit identity reviews.
"""

from collections import defaultdict
from copy import deepcopy

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_context_reviews as reviews
from . import description_review_bundle as bundles
from . import description_sources as sources
from .description_facts import DescriptionFactsIn, evaluate_description_fact_claims


CONTRACT_VERSION = 1
SCOPE = 'selected_review_claims_policy_preview_only'
_IDENTITIES = ('article', 'model')


def _fail():
    raise packages.DeclarationAttachmentConflictError('description_review_facts_unavailable')


def _identity_candidates(bundle):
    observations = []
    for entry in bundle['selected_entries']:
        preview = entry['link_receipt']
        prop = preview['property']
        if prop not in _IDENTITIES:
            continue
        content = preview['content']
        literal = content['literal']
        observations.append({
            'property': prop, 'literal': literal,
            'document_id': content['document_id'],
            'claimed_source_kind': preview['claimed_source_kind'],
            'receipt_sha256': entry['receipt_sha256'],
            'reviewed_correspondence_claimed': entry['request']['reviewed_correspondence'],
            'reviewed_source_role_claimed': entry['request']['reviewed_source_role'],
            'reviewed_property_claimed': entry['request']['reviewed_property'],
        })
    return observations


def _unique_identity(observations, *, role, document_id=None, prop):
    values = {item['literal'] for item in observations
              if item['property'] == prop and item['claimed_source_kind'] == role
              and (document_id is None or item['document_id'] == document_id)
              and item['reviewed_correspondence_claimed'] is True
              and item['reviewed_source_role_claimed'] is True
              and item['reviewed_property_claimed'] is True}
    return next(iter(values)) if len(values) == 1 and 1 <= len(next(iter(values))) <= 128 else None


def _identity_conflicts(observations):
    conflicts = []
    target = defaultdict(set)
    source = defaultdict(set)
    for item in observations:
        if not all(item[key] is True for key in (
                'reviewed_correspondence_claimed', 'reviewed_source_role_claimed',
                'reviewed_property_claimed')):
            continue
        key = (item['claimed_source_kind'], item['property'])
        if item['claimed_source_kind'] == 'invoice':
            target[item['property']].add(item['literal'])
        source[(item['document_id'], *key)].add(item['literal'])
    for prop, literals in sorted(target.items()):
        if len(literals) > 1:
            conflicts.append({'scope': 'target_invoice_identity', 'property': prop,
                              'document_id': None, 'claimed_source_kind': 'invoice',
                              'distinct_literals': sorted(literals)})
        if any(len(value) > 128 for value in literals):
            conflicts.append({'scope': 'target_invoice_identity_too_long', 'property': prop,
                              'document_id': None, 'claimed_source_kind': 'invoice',
                              'distinct_literals': sorted(literals)})
    for (document_id, role, prop), literals in sorted(source.items()):
        if len(literals) > 1:
            conflicts.append({'scope': 'same_document_role_identity', 'property': prop,
                              'document_id': document_id, 'claimed_source_kind': role,
                              'distinct_literals': sorted(literals)})
        if any(len(value) > 128 for value in literals):
            conflicts.append({'scope': 'same_document_role_identity_too_long', 'property': prop,
                              'document_id': document_id, 'claimed_source_kind': role,
                              'distinct_literals': sorted(literals)})
    invoice_model = target.get('model', set())
    if len(invoice_model) == 1:
        expected_model = next(iter(invoice_model))
        for (document_id, role, prop), literals in sorted(source.items()):
            if role == 'manufacturer_spec' and prop == 'model' and any(
                    literal != expected_model for literal in literals):
                conflicts.append({'scope': 'manufacturer_model_mismatch', 'property': 'model',
                                  'document_id': document_id, 'claimed_source_kind': role,
                                  'target_invoice_literal': expected_model,
                                  'distinct_literals': sorted(literals)})
    return conflicts


def _location(content):
    exact = content['location']
    if exact['kind'] == 'extraction_text':
        return {'kind': 'extraction_text',
                'locator': f"unicode:{exact['start']}:{exact['end']}", 'page': None}
    if exact['kind'] == 'cell':
        return {'kind': 'cell', 'locator': 'cell-sha256:' + sources.artifact_digest(exact),
                'page': None}
    _fail()


def _facts_and_provenance(bundle):
    """Private pure projection; public callers must acquire an actual DB bundle."""
    identity_observations = _identity_candidates(bundle)
    conflicts = _identity_conflicts(identity_observations)
    item = {'item_key': f"record:{bundle['record_id']}:dataset:{bundle['dataset_id']}:"
                        f"goods:{bundle['target']['goods_item_number']}",
            'article': _unique_identity(identity_observations, role='invoice', prop='article'),
            'model': _unique_identity(identity_observations, role='invoice', prop='model')}
    facts = []
    proof_by_source_key = {}
    for entry in bundle['selected_entries']:
        preview = entry['link_receipt']
        content = preview['content']
        role = preview['claimed_source_kind']
        document_id = content['document_id']
        source_key = f"doc:{document_id}:review:{entry['receipt_sha256']}"
        fact = {
            'property': preview['property'], 'attribute': preview['attribute'],
            'literal': content['literal'],
            'source': {
                'kind': role, 'source_key': source_key,
                'version': entry['link_receipt_sha256'],
                'original_sha256': content['original_sha256'],
                'extraction_sha256': content['extraction_sha256'],
                'location': _location(content),
                'quote': content['quote'], 'claimed_current': True,
                'article': _unique_identity(identity_observations, role=role,
                                            document_id=document_id, prop='article'),
                'model': _unique_identity(identity_observations, role=role,
                                          document_id=document_id, prop='model'),
                'same_item_review_claimed': entry['request']['reviewed_correspondence'],
            },
        }
        facts.append(fact)
        proof_by_source_key[source_key] = {
            'review_receipt_sha256': entry['receipt_sha256'],
            'link_receipt_sha256': entry['link_receipt_sha256'],
            'document_id': document_id,
            'verified_content_location_observation': content['location'],
            'review_actor_id': entry['actor_id'], 'review_recorded_at': entry['recorded_at'],
            'correspondence_reason': entry['request']['correspondence_reason'],
            'source_role_reason': entry['request']['source_role_reason'],
            'property_reason': entry['request']['property_reason'],
            'reviewed_correspondence_claimed': entry['request']['reviewed_correspondence'],
            'reviewed_source_role_claimed': entry['request']['reviewed_source_role'],
            'reviewed_property_claimed': entry['request']['reviewed_property'],
        }
    normalized = DescriptionFactsIn.model_validate({'item': item, 'facts': facts}).model_dump(mode='json')
    return normalized, proof_by_source_key, identity_observations, conflicts


def _build_review_fact_policy_from_bundle(actual_bundle):
    """Pure result builder; only internal callers supply a freshly observed bundle."""
    actual_bundle = deepcopy(actual_bundle)
    policy_input, by_source, identity_observations, conflicts = _facts_and_provenance(actual_bundle)
    policy = evaluate_description_fact_claims(policy_input)
    proof = {}
    for candidate in policy['candidates']:
        proof[candidate['fact_id']] = by_source[candidate['source']['source_key']]
    result = {
        'contract_version': CONTRACT_VERSION, 'scope': SCOPE,
        'review_bundle': actual_bundle, 'policy_input': policy_input,
        'policy_report': policy, 'fact_provenance': proof,
        'identity_observations': identity_observations,
        'identity_conflicts': conflicts,
        'requires_reverification': True,
        'source_change_history_verified': False,
        'context_change_history_verified': False,
        'protection_verified': False, 'same_item_verified': False,
        'source_role_verified': False, 'semantic_fact_verified': False,
        'source_evidence_verified': False,
        'description_sufficiency_assessed': False,
        'complete': False, 'approved': False, 'changed': False,
        'eligible_for_mapping': False, 'business_rules_checked': False,
        'ready_for_submission': False, 'handoff_available': False,
        'proposed_wording': None, 'approved_final_text': None,
    }
    result['result_sha256'] = sources.artifact_digest(result)
    return result


def preview_review_fact_policy_in_session(db, *, schema, draft_id, actor_id,
                                          record_id, payload):
    """Two independent complete sweeps bracket pure claim-policy evaluation."""
    reviews.legacy_reviews._ids(draft_id, actor_id, record_id)
    reviews._schema(schema)
    if db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql':
        _fail()
    try:
        with db.begin_nested():
            first_witness = bundles._observe_description_review_sweep_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=payload)
            first = _build_review_fact_policy_from_bundle(first_witness.public_bundle)
            final_witness = bundles._observe_description_review_sweep_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=payload)
            final = _build_review_fact_policy_from_bundle(final_witness.public_bundle)
            if final_witness != first_witness or final != first:
                _fail()
            return first
    except (packages.DeclarationAttachmentAccessError,
            packages.DeclarationAttachmentNotFoundError, ValidationError):
        raise
    except (packages.DeclarationAttachmentError, SQLAlchemyError,
            ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError(
            'description_review_facts_unavailable') from exc
