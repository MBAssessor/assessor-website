"""Pure alternative acknowledgement, with full unverified policy retained."""

from copy import deepcopy
import unittest

from pydantic import ValidationError

from app.domain.preparation.description_conflict_composition import (
    ConflictCompositionRequest, compose_conflict_description_claims,
)
from app.domain.preparation.description_facts import evaluate_description_fact_claims


def fact(prop, literal, *, kind='invoice', source_key=None, attribute=None, **changes):
    source = {'kind': kind, 'source_key': source_key or f'{kind}-{prop}-{literal}',
              'version': 'v1', 'original_sha256': 'a' * 64,
              'extraction_sha256': 'b' * 64,
              'location': {'kind': 'extraction_text', 'locator': 'unicode:0:20', 'page': None},
              'quote': 'claim: ' + literal, 'claimed_current': True,
              'article': 'ART-1', 'model': 'A123',
              'same_item_review_claimed': True}
    source.update(changes)
    return {'property': prop, 'attribute': attribute, 'literal': literal, 'source': source}


def payload(facts):
    return {'item': {'item_key': 'goods-1', 'article': 'ART-1', 'model': 'A123'},
            'facts': facts}


def ids(policy, prop):
    return {candidate['literal']: candidate['fact_id']
            for candidate in policy['candidates'] if candidate['property'] == prop}


def selection(fact_id, reason='explicit editorial choice'):
    return {'fact_id': fact_id, 'reason': reason}


def resolution(prop, selected_id, alternatives, *, reason='editorial alternatives acknowledged',
               attribute=None):
    return {'property': prop, 'attribute': attribute, 'selected_fact_id': selected_id,
            'reason': reason, 'rejected': [
                {'fact_id': fact_id, 'reason': 'not chosen for proposed wording'}
                for fact_id in alternatives]}


def compose(data, selections, resolutions):
    policy = evaluate_description_fact_claims(data)
    return compose_conflict_description_claims(data,
        expected_policy_result_fingerprint=policy['result_fingerprint'],
        selections=selections, conflict_resolutions=resolutions)


class ConflictCompositionTests(unittest.TestCase):
    def test_all_alternatives_acknowledged_without_truth_or_auto_selection(self):
        data = payload([fact('name', 'Pump'), fact('material', 'steel', kind='manufacturer_spec'),
                        fact('material', 'plastic'), fact('material', 'steel', source_key='other-steel')])
        policy = evaluate_description_fact_claims(data)
        name = ids(policy, 'name')['Pump']
        material = next(c['fact_id'] for c in policy['candidates']
                        if c['property'] == 'material' and c['source']['kind'] == 'manufacturer_spec')
        alternatives = [c['fact_id'] for c in policy['candidates']
                        if c['property'] == 'material' and c['fact_id'] != material]
        before = deepcopy(data)
        result = compose(data, [selection(name), selection(material)],
                         [resolution('material', material, alternatives)])
        self.assertEqual(data, before)
        self.assertEqual(result['proposed_wording'], 'Pump; Material: steel')
        self.assertEqual(result['scope'], 'acknowledged_claim_alternatives_only')
        self.assertEqual(result['policy_report'], policy)
        self.assertEqual(len(result['policy_input']['facts']), 4)
        self.assertEqual(len(result['conflict_resolutions'][0]['rejected']), 2)
        self.assertEqual(result['formatting_only']['scope'],
                         'explicitly_selected_facts_only_not_full_inventory')
        self.assertNotIn('policy_report', result['formatting_only'])
        self.assertIsNone(result['approved_final_text'])
        for key in ('protection_verified', 'source_change_history_verified',
                    'context_change_history_verified', 'same_item_verified',
                    'source_role_verified', 'semantic_fact_verified',
                    'source_evidence_verified', 'description_sufficiency_assessed',
                    'complete', 'approved', 'changed', 'eligible_for_mapping',
                    'business_rules_checked', 'ready_for_submission', 'handoff_available'):
            self.assertIs(result[key], False)
        self.assertIs(result['requires_reverification'], True)
        none = compose(data, [], [])
        self.assertIsNone(none['proposed_wording'])
        self.assertIn('explicit_name_selection_required', none['blockers'])

    def test_unselected_conflict_and_missing_resolution_block_whole_wording(self):
        data = payload([fact('name', 'Pump'), fact('material', 'steel'),
                        fact('material', 'plastic'), fact('purpose', 'pumping'),
                        fact('purpose', 'cooling')])
        policy = evaluate_description_fact_claims(data)
        name = ids(policy, 'name')['Pump']
        material = ids(policy, 'material')
        result = compose(data, [selection(name), selection(material['steel'])], [
            resolution('material', material['steel'], [material['plastic']])])
        self.assertIsNone(result['proposed_wording'])
        self.assertIn('differing_literals:purpose', result['blockers'])
        self.assertIsNone(result['formatting_only']['proposed_wording'])
        result = compose(data, [selection(name), selection(material['steel'])], [])
        self.assertIn('differing_literals:material', result['blockers'])
        self.assertIn('differing_literals:purpose', result['blockers'])

    def test_strict_resolution_rejection_matrix(self):
        data = payload([fact('name', 'Pump'), fact('material', 'steel'),
                        fact('material', 'plastic'), fact('material', 'glass'), fact('purpose', 'pumping'),
                        fact('purpose', 'cooling'),
                        fact('material', 'wood', source_key='stale', claimed_current=False)])
        policy = evaluate_description_fact_claims(data)
        name, material, purpose = ids(policy, 'name'), ids(policy, 'material'), ids(policy, 'purpose')
        selected = [selection(name['Pump']), selection(material['steel'])]
        base = resolution('material', material['steel'], [material['plastic'], material['glass']])
        invalid = [
            ({**base, 'rejected': base['rejected'][:1]}, 'conflict_alternatives_incomplete_or_extra'),
            ({**base, 'rejected': base['rejected'] * 2}, 'duplicate_rejected_alternative'),
            ({**base, 'rejected': [{'fact_id': '0' * 64, 'reason': 'unknown alternative'}]},
             'unknown_rejected_alternative'),
            ({**base, 'rejected': [{'fact_id': purpose['pumping'], 'reason': 'cross slot'}]},
             'cross_slot_rejected_alternative'),
            ({**base, 'rejected': [{'fact_id': material['wood'], 'reason': 'excluded'}]},
             'excluded_rejected_alternative'),
            ({**base, 'selected_fact_id': material['plastic']}, 'conflict_selection_mismatch'),
            ({**base, 'rejected': [{'fact_id': material['steel'], 'reason': 'selected'}]},
             'selected_fact_rejected'),
        ]
        for bad, error in invalid:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                compose(data, selected, [bad])
        with self.assertRaisesRegex(ValueError, 'duplicate_conflict_resolution'):
            compose(data, selected, [base, base])
        with self.assertRaisesRegex(ValueError, 'nonconflicting_slot_resolution'):
            compose(data, selected, [resolution('name', name['Pump'], [material['plastic']])])
        with self.assertRaisesRegex(ValueError, 'duplicate_property_selection'):
            compose(data, selected + [selection(material['plastic'])], [])
        with self.assertRaisesRegex(ValueError, 'excluded_fact_selection'):
            compose(data, [selection(material['wood'])], [])
        with self.assertRaisesRegex(ValueError, 'unknown_fact_selection'):
            compose(data, [selection('0' * 64)], [])
        with self.assertRaisesRegex(ValueError, 'stale_policy_result_fingerprint'):
            changed = deepcopy(data)
            changed['facts'][0]['source']['version'] = 'v2'
            compose_conflict_description_claims(changed,
                expected_policy_result_fingerprint=policy['result_fingerprint'],
                selections=selected, conflict_resolutions=[base])

    def test_wrong_model_exclusion_cannot_be_revived_and_original_names_preserved(self):
        data = payload([fact('name', 'Pump'), fact('name', 'Old invoice name', claimed_current=False),
                        fact('material', 'steel', kind='manufacturer_spec', model='WRONG'),
                        fact('material', 'plastic'), fact('material', 'cotton')])
        policy = evaluate_description_fact_claims(data)
        name = ids(policy, 'name')['Pump']
        material = ids(policy, 'material')
        with self.assertRaisesRegex(ValueError, 'excluded_fact_selection'):
            compose(data, [selection(name), selection(material['steel'])], [])
        result = compose(data, [selection(name), selection(material['plastic'])], [
            resolution('material', material['plastic'], [material['cotton']])])
        self.assertEqual(result['proposed_wording'], 'Pump; Material: plastic')
        self.assertEqual({name['literal'] for name in result['original_name_claims']},
                         {'Pump', 'Old invoice name'})
        excluded = next(c for c in result['policy_report']['candidates'] if c['literal'] == 'steel')
        self.assertIn('model_mismatch', excluded['policy_reasons'])
        self.assertEqual(excluded['policy_state'], 'excluded')

    def test_exact_unicode_length_and_deterministic_reordering(self):
        data = payload([fact('name', ' Pump '), fact('material', 'steel'),
                        fact('material', ' steel '), fact('specification', '230 V',
                             kind='manufacturer_spec', attribute='voltage')])
        policy = evaluate_description_fact_claims(data)
        name, material, specification = ids(policy, 'name'), ids(policy, 'material'), ids(policy, 'specification')
        selections = [selection(specification['230 V']), selection(material[' steel ']),
                      selection(name[' Pump '])]
        acknowledgement = resolution('material', material[' steel '], [material['steel']])
        first = compose(data, selections, [acknowledgement])
        self.assertEqual(first['proposed_wording'],
                         ' Pump ; Material:  steel ; Specification (voltage): 230 V')
        data['facts'].reverse()
        second = compose(data, list(reversed(selections)), [acknowledgement])
        self.assertEqual(first['composition_fingerprint'], second['composition_fingerprint'])
        long_name = '\U0001f600' * 512
        long_data = payload([fact('name', long_name, source_key='astral-name'), fact('material', 'steel')])
        long_policy = evaluate_description_fact_claims(long_data)
        long_ids = ids(long_policy, 'name'), ids(long_policy, 'material')
        self.assertEqual(compose(long_data, [selection(long_ids[0][long_name])], [])['proposed_wording'], long_name)
        overflow = compose(long_data, [selection(long_ids[0][long_name]),
                                       selection(long_ids[1]['steel'])], [])
        self.assertIsNone(overflow['proposed_wording'])
        self.assertIn('proposed_wording_too_long', overflow['blockers'])

    def test_reasons_facts_and_mutated_prevalidated_dto_change_or_reject(self):
        data = payload([fact('name', 'Pump'), fact('material', 'steel'), fact('material', 'plastic')])
        policy = evaluate_description_fact_claims(data)
        name, material = ids(policy, 'name'), ids(policy, 'material')
        choices = [selection(name['Pump']), selection(material['steel'])]
        base = resolution('material', material['steel'], [material['plastic']])
        first = compose(data, choices, [base])
        changed = compose(data, choices, [{**base, 'reason': 'different editorial reason'}])
        self.assertNotEqual(first['composition_fingerprint'], changed['composition_fingerprint'])
        altered = deepcopy(data)
        altered['facts'][0]['source']['version'] = 'v2'
        self.assertNotEqual(first['policy_result_fingerprint'],
                            evaluate_description_fact_claims(altered)['result_fingerprint'])
        request = ConflictCompositionRequest.model_validate({
            'expected_policy_result_fingerprint': policy['result_fingerprint'],
            'selections': choices, 'conflict_resolutions': [base]})
        request.conflict_resolutions[0].rejected[0].reason = True
        with self.assertRaises(ValidationError):
            compose_conflict_description_claims(data,
                expected_policy_result_fingerprint=request.expected_policy_result_fingerprint,
                selections=request.selections, conflict_resolutions=request.conflict_resolutions)
        for bad_reason in ('x', 'bad\nreason', '\u202Eunsafe'):
            with self.assertRaises(ValidationError):
                compose(data, choices, [{**base, 'reason': bad_reason}])


if __name__ == '__main__':
    unittest.main()
