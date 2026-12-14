"""Official v3.10 R749LT p455/R932LT p475: never infer TPendDate."""
import copy
import unittest
from unittest.mock import patch
from datetime import date
from test_ex_conditional_validation import document, SPEC
from test_ex_document_validation import document_row, SHIP, ITEM
from test_ex_goods_validation import put_at
from app.services.ex_document_validation import validate_document_conditions
from app.services.customs_forms import inspect

GROUPS = [SHIP + '/AdditionalInformation', SHIP + '/SupportingDocument',
          SHIP + '/AdditionalReference', SHIP + '/Consignment[1]/TransportDocument']


def populated(additional='A', group=GROUPS[1]):
    tree = document(additional=additional)
    if group.endswith('AdditionalInformation'):
        put_at(tree, group + '[1]/sequenceNumber', '7')
        put_at(tree, group + '[1]/code', '00100')
        put_at(tree, group + '[1]/text', 'SYNTHETIC')
    else:
        kind = 'N380' if group.endswith('SupportingDocument') else 'Y001' if group.endswith('AdditionalReference') else 'N235'
        document_row(tree, group, 1, kind, sequence='7')
    return tree


class TestExTransitionDocumentScope(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_document_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(result[2]['complete'])
        return result

    def test_all_four_actual_groups_pending_for_each_a_to_f_type(self):
        for additional in 'ABCDEF':
            for group in GROUPS:
                with self.subTest(additional=additional, group=group):
                    issues, conditions, _ = self.check(populated(additional, group))
                    found = [c for c in conditions if c['rules'] == ['R749LT']]
                    self.assertEqual(len(found), 1)
                    self.assertEqual(found[0]['path'], 'Declaration/' + group)
                    self.assertEqual(found[0]['status'], 'pending')
                    self.assertEqual(found[0]['source_pages'], [455])
                    self.assertFalse(any(i['rules'] == ['R749LT'] for i in issues))

    def test_unused_groups_and_item_groups_do_not_get_shipment_prohibition(self):
        tree = document()
        document_row(tree, ITEM + '/SupportingDocument', 1, 'N380')
        document_row(tree, ITEM + '/TransportDocument', 1, 'N235')
        self.assertFalse(any(c['rules'] == ['R749LT'] for c in self.check(tree)[1]))

    def test_other_known_types_do_not_inherit_a_to_f_rule(self):
        from app.services.ex_goods_validation import dated_lists
        codes, _ = dated_lists({'17CMP'}, date.today().isoformat())
        for additional in ['X', 'Y', 'Z', 'U', 'V']:
            with self.subTest(additional=additional):
                found = [c for c in self.check(populated(additional))[1] if c['rules'] == ['R749LT']]
                if additional in codes.get('17CMP', set()):
                    self.assertFalse(found)
                else:
                    # A type absent from the real dated snapshot is unknown;
                    # do not make it valid by inventing a classifier entry.
                    self.assertTrue(found)
                    self.assertTrue(all(c['status'] == 'pending' for c in found))

    def test_missing_invalid_and_unavailable_type_remain_pending(self):
        for additional in ['', 'UNKNOWN']:
            result = self.check(populated(additional))
            self.assertTrue(any(c['rules'] == ['R749LT'] and c['status'] == 'pending' for c in result[1]))
        for kwargs in [{'unavailable_lists':['17CMP']},
                       {'existing_issues':[{'path':'Declaration/additionalDeclarationType[1]'}]}]:
            result = self.check(populated('X'), **kwargs)
            self.assertTrue(any(c['rules'] == ['R749LT'] and c['status'] == 'pending' for c in result[1]))

    def test_clock_does_not_establish_transition_boundary(self):
        # These are synthetic clock samples, explicitly not TPendDate boundaries.
        for day in [date(2026, 9, 26), date(2026, 10, 1), date(2026, 10, 10)]:
            with patch('app.services.ex_document_validation.date') as clock:
                clock.today.return_value = day
                result = self.check(populated())
                self.assertTrue(any(c['rules'] == ['R749LT'] and c['status'] == 'pending' for c in result[1]))
                self.assertFalse(any(i['rules'] == ['R749LT'] for i in result[0]))

    def test_xy_nmrn_zero_one_two_boundary_and_restore(self):
        for additional in ['X', 'Y']:
            tree = document(additional=additional)
            baseline = copy.deepcopy(tree)
            self.assertEqual(sum(i['rules'] == ['R932LT'] for i in self.check(tree)[0]), 1)
            document_row(tree, SHIP + '/PreviousDocument', 1, 'NMRN')
            self.assertFalse(any(i['rules'] == ['R932LT'] for i in self.check(tree)[0]))
            document_row(tree, SHIP + '/PreviousDocument', 2, 'NMRN', reference='SECOND')
            issues = [i for i in self.check(tree)[0] if i['rules'] == ['R932LT']]
            self.assertEqual([i['path'] for i in issues], ['Declaration/' + SHIP + '/PreviousDocument[2]/type[1]'])
            tree = copy.deepcopy(baseline)
            self.assertEqual(sum(i['rules'] == ['R932LT'] for i in self.check(tree)[0]), 1)

    def test_xy_item_nmrn_does_not_replace_shipment_document(self):
        for additional in ['X', 'Y']:
            tree = document(additional=additional)
            document_row(tree, ITEM + '/PreviousDocument', 1, 'NMRN')
            self.assertTrue(any(i['rules'] == ['R932LT'] for i in self.check(tree)[0]))

    def test_full_form_report_remains_partial_and_data_unchanged(self):
        tree = populated()
        before = copy.deepcopy(tree)
        report = inspect(SPEC['id'], tree)
        self.assertEqual(tree, before)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['conditional_checks']['complete'])
        self.assertTrue(any(c['rules'] == ['R749LT'] and c['status'] == 'pending' for c in report['field_conditions']))


if __name__ == '__main__': unittest.main()
