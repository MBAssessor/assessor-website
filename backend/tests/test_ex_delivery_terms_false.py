"""R745 p454: a proven-false prohibition is not a new mandatory ELSE."""
from copy import deepcopy
import unittest

from app.services.ex_conditional_validation import validate_conditions, PAGES
from test_ex_conditional_validation import SPEC
from test_ex_delivery_terms_prohibition import fixture, only, TARGET, AD, DT
from test_ex_address_postcode_conditions import at


class DeliveryTermsFalseTests(unittest.TestCase):
    def checked(self, tree, **kwargs):
        before = deepcopy(tree)
        issues, conditions, report = validate_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        return only({'issues':issues,'field_conditions':conditions})

    def status(self, tree, expected, **kwargs):
        issues, conditions = self.checked(tree, **kwargs)
        self.assertEqual([c['status'] for c in conditions], [expected])
        self.assertEqual(conditions[0]['source_pages'], [454])
        if expected != 'prohibited':
            self.assertEqual(issues, [])
        return issues, conditions

    def test_original_pdf_witness_is_prohibition_only_not_required_else(self):
        # Reviewed original: iMDAS-CLIENT-IS-EN_v3.10_vol_III.pdf, p454,
        # SHA 9251d9c3d98ac0261ba503c3524fbe5bae22d7261b0ed9f2459216c7b140b32a.
        # R745 has IF B/C/E/F OR (CO AND exists76/77) THEN cannot be used.
        # Its rule text is absent from the extracted profile, so do not invent
        # an official required ELSE or edit that profile to make the test pass.
        self.assertIsNone(SPEC['rules'].get('R745LT'))
        self.assertEqual(PAGES['R745LT'], [454])
        _, conditions = self.status(fixture(terms=False), 'optional')
        self.assertNotEqual(conditions[0]['status'], 'required')

    def test_EX_A_does_not_need_unknown_goods_procedures_to_disprove_CO(self):
        self.status(fixture('A', 'EX', (None, '')), 'optional')

    def test_positive_prohibition_and_manual_values_are_preserved(self):
        for additional in ['B','C','E','F']:
            self.status(fixture(additional), 'prohibited')
        for procedure in ['76','77']:
            self.status(fixture('A','CO',(procedure,None)), 'prohibited')

    def test_CO_unknown_is_pending_but_all_known_non_warehouse_is_optional(self):
        self.status(fixture('A','CO',(None,'10')), 'pending')
        self.status(fixture('A','CO',('10','10')), 'optional')

    def test_false_branch_dated_lists_are_scoped(self):
        for missing in ['17CMP','426COM']:
            self.status(fixture(), 'pending', unavailable_lists=[missing])
        self.status(fixture(requested=(None,None)), 'optional', unavailable_lists=['446COM'])
        self.status(fixture('A','CO'), 'pending', unavailable_lists=['446COM'])

    def test_unknown_or_corrupted_source_does_not_become_false(self):
        for additional, declaration in [(None,'EX'),(' A','EX'),('A',None),('A',' EX')]:
            self.status(fixture(additional,declaration), 'pending')
        tree = fixture()
        at(tree,TARGET)['children'].append(deepcopy(at(tree,TARGET)['children'][0]))
        self.status(tree, 'pending')
        self.status(fixture(), 'pending', existing_issues=[{
            'path':AD,'rules':['R580LT'],'message':'Invalid source lexical value'}])


if __name__ == '__main__':
    unittest.main()
