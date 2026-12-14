"""Pure editorial wording with explicit acknowledgement of claim alternatives.

The full supplied-claims policy report remains attached to this proposal.
Acknowledging alternatives chooses text for display; it proves no factual truth.
"""

from pydantic import Field, field_validator, model_validator

from .description_composition import (
    FactSelection, _Strict, _SHA256, _digest, _safe_text,
    compose_description_claims,
)
from .description_facts import (
    DescriptionFactsIn, PROPERTIES, Property, evaluate_description_fact_claims,
)


COMPOSITION_VERSION = 2
SCOPE = 'acknowledged_claim_alternatives_only'


class RejectedAlternative(_Strict):
    fact_id: str = Field(strict=True, min_length=64, max_length=64)
    reason: str = Field(strict=True, min_length=3, max_length=256)

    @field_validator('fact_id')
    @classmethod
    def valid_id(cls, value):
        if _SHA256.fullmatch(value) is None:
            raise ValueError('invalid_fact_id')
        return value

    @field_validator('reason')
    @classmethod
    def safe_reason(cls, value):
        return _safe_text(value)


class ConflictResolution(_Strict):
    property: Property
    attribute: str | None = Field(default=None, strict=True, min_length=1, max_length=128)
    selected_fact_id: str = Field(strict=True, min_length=64, max_length=64)
    rejected: list[RejectedAlternative] = Field(min_length=1, max_length=200)
    reason: str = Field(strict=True, min_length=3, max_length=256)

    @field_validator('attribute', 'reason')
    @classmethod
    def safe_text(cls, value):
        return None if value is None else _safe_text(value)

    @field_validator('selected_fact_id')
    @classmethod
    def valid_id(cls, value):
        if _SHA256.fullmatch(value) is None:
            raise ValueError('invalid_fact_id')
        return value

    @field_validator('rejected', mode='before')
    @classmethod
    def actual_list(cls, value):
        if type(value) is not list:
            raise ValueError('rejected_list_required')
        return value

    @model_validator(mode='after')
    def specification_scope(self):
        if (self.property == 'specification') != (self.attribute is not None):
            raise ValueError('specification_attribute_required')
        return self


class ConflictCompositionRequest(_Strict):
    expected_policy_result_fingerprint: str = Field(strict=True, min_length=64, max_length=64)
    selections: list[FactSelection] = Field(max_length=200)
    conflict_resolutions: list[ConflictResolution] = Field(max_length=200)

    @field_validator('expected_policy_result_fingerprint')
    @classmethod
    def valid_fingerprint(cls, value):
        if _SHA256.fullmatch(value) is None:
            raise ValueError('invalid_policy_fingerprint')
        return value

    @field_validator('selections', 'conflict_resolutions', mode='before')
    @classmethod
    def actual_list(cls, value):
        if type(value) is not list:
            raise ValueError('literal_list_required')
        return value


def _slot_key(candidate):
    return candidate['property'], candidate['attribute']


def _sort_key(key):
    return PROPERTIES.index(key[0]), key[1] or ''


def compose_conflict_description_claims(facts_payload, *, expected_policy_result_fingerprint,
                                        selections, conflict_resolutions):
    """Propose bounded wording only when every available conflict is acknowledged."""
    full_policy = evaluate_description_fact_claims(facts_payload)
    request = ConflictCompositionRequest.model_validate({
        'expected_policy_result_fingerprint': expected_policy_result_fingerprint,
        'selections': selections, 'conflict_resolutions': conflict_resolutions,
    })
    if request.expected_policy_result_fingerprint != full_policy['result_fingerprint']:
        raise ValueError('stale_policy_result_fingerprint')
    normalized_input = DescriptionFactsIn.model_validate(facts_payload).model_dump(mode='json')
    normalized_input['facts'].sort(key=_digest)
    by_id = {candidate['fact_id']: candidate for candidate in full_policy['candidates']}
    slots = {(item['property'], item['attribute']): item for item in full_policy['properties']}
    chosen = {}
    seen_ids = set()
    for selection in request.selections:
        if selection.fact_id in seen_ids:
            raise ValueError('duplicate_fact_selection')
        seen_ids.add(selection.fact_id)
        candidate = by_id.get(selection.fact_id)
        if candidate is None:
            raise ValueError('unknown_fact_selection')
        if candidate['policy_state'] != 'candidate_requires_review':
            raise ValueError('excluded_fact_selection')
        key = _slot_key(candidate)
        if key in chosen:
            raise ValueError('duplicate_property_selection')
        _safe_text(candidate['literal'])
        if candidate['attribute'] is not None:
            _safe_text(candidate['attribute'])
        chosen[key] = selection

    acknowledgements = {}
    for resolution in request.conflict_resolutions:
        key = resolution.property, resolution.attribute
        if key in acknowledgements:
            raise ValueError('duplicate_conflict_resolution')
        slot = slots.get(key)
        if slot is None or slot['state'] != 'differing_literals_require_review':
            raise ValueError('nonconflicting_slot_resolution')
        selected = chosen.get(key)
        if selected is None or selected.fact_id != resolution.selected_fact_id:
            raise ValueError('conflict_selection_mismatch')
        available = set(slot['candidate_fact_ids'])
        if resolution.selected_fact_id not in available:
            raise ValueError('conflict_selection_unavailable')
        rejected = {}
        for alternative in resolution.rejected:
            if alternative.fact_id in rejected:
                raise ValueError('duplicate_rejected_alternative')
            candidate = by_id.get(alternative.fact_id)
            if candidate is None:
                raise ValueError('unknown_rejected_alternative')
            if candidate['policy_state'] != 'candidate_requires_review':
                raise ValueError('excluded_rejected_alternative')
            if _slot_key(candidate) != key:
                raise ValueError('cross_slot_rejected_alternative')
            if alternative.fact_id == resolution.selected_fact_id:
                raise ValueError('selected_fact_rejected')
            rejected[alternative.fact_id] = alternative.reason
        if set(rejected) != available - {resolution.selected_fact_id}:
            raise ValueError('conflict_alternatives_incomplete_or_extra')
        acknowledgements[key] = {
            'property': key[0], 'attribute': key[1],
            'selected_fact_id': resolution.selected_fact_id,
            'reason': resolution.reason,
            'rejected': [{'fact_id': fact_id, 'reason': rejected[fact_id]}
                         for fact_id in sorted(rejected)],
            'scope': SCOPE,
        }

    # The existing composer is used only on the internally chosen claims for
    # literal formatting. Its subset policy is never presented as inventory.
    ordered = sorted(chosen.items(), key=lambda pair: _sort_key(pair[0]))
    chosen_facts = []
    chosen_selections = []
    for _, selection in ordered:
        candidate = by_id[selection.fact_id]
        chosen_facts.append({key: candidate[key] for key in ('property', 'attribute', 'literal', 'source')})
        chosen_selections.append(selection.model_dump(mode='json'))
    subset_payload = {'item': normalized_input['item'], 'facts': chosen_facts}
    subset_policy = evaluate_description_fact_claims(subset_payload)
    formatted = compose_description_claims(
        subset_payload, expected_policy_result_fingerprint=subset_policy['result_fingerprint'],
        selections=chosen_selections)

    unresolved = [slot for slot in full_policy['properties']
                  if slot['state'] == 'differing_literals_require_review'
                  and (slot['property'], slot['attribute']) not in acknowledgements]
    blockers = [f"differing_literals:{slot['property']}" +
                (f":{slot['attribute']}" if slot['attribute'] is not None else '')
                for slot in unresolved]
    blockers.extend(item for item in formatted['blockers'] if item not in blockers)
    original_names = [
        {'fact_id': fact['fact_id'], 'literal': fact['literal'],
         'source': fact['source'], 'policy_state': fact['policy_state'],
         'policy_reasons': fact['policy_reasons']}
        for fact in full_policy['candidates'] if fact['property'] == 'name'
    ]
    result = {
        'contract_version': 1, 'composition_version': COMPOSITION_VERSION,
        'scope': SCOPE, 'policy_input': normalized_input,
        'policy_report': full_policy,
        'policy_input_fingerprint': full_policy['input_fingerprint'],
        'policy_result_fingerprint': full_policy['result_fingerprint'],
        'selections': chosen_selections,
        'conflict_resolutions': [acknowledgements[key]
                                 for key in sorted(acknowledgements, key=_sort_key)],
        'original_name_claims': original_names,
        'formatting_only': {
            'scope': 'explicitly_selected_facts_only_not_full_inventory',
            'formatter_version': formatted['composition_version'],
            'subset_input_fingerprint': subset_policy['input_fingerprint'],
            'subset_policy_result_fingerprint': subset_policy['result_fingerprint'],
            'formatting_fingerprint': formatted['composition_fingerprint'],
            'selected_property_provenance': formatted['proposed_property_provenance'],
            'proposed_wording': formatted['proposed_wording'] if not unresolved else None,
            'blockers': blockers,
            'approved': False,
        },
        'proposed_property_provenance': formatted['proposed_property_provenance'],
        'proposed_wording': formatted['proposed_wording'] if not blockers else None,
        'blockers': blockers,
        'approved_final_text': None,
        'requires_reverification': True,
        'protection_verified': False,
        'source_change_history_verified': False,
        'context_change_history_verified': False,
        'same_item_verified': False,
        'source_role_verified': False,
        'semantic_fact_verified': False,
        'source_evidence_verified': False,
        'description_sufficiency_assessed': False,
        'complete': False, 'approved': False, 'changed': False,
        'eligible_for_mapping': False, 'business_rules_checked': False,
        'ready_for_submission': False, 'handoff_available': False,
    }
    result['composition_fingerprint'] = _digest(result)
    return result
