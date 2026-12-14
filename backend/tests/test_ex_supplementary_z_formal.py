"""Only the newly resolved Z branch; synthetic classifier, no submission."""
import copy
from app.services.customs_forms import inspect
from test_ex_supplementary_conditions import TestSupplementaryConditions, fixture, CODE, TARGET


class TestSupplementaryZFormal(TestSupplementaryConditions):
    def public(self, tree):
        before = copy.deepcopy(tree)
        result = inspect('ex-ie515-3.10', tree)
        self.assertEqual(tree, before)
        self.assertFalse(result['business_rules_checked'])
        self.assertFalse(result['ready_for_submission'])
        return result

    def test_Z_positive_optional_omission_keeps_whole_model_and_two_restores(self):
        before = fixture(additional='Z')
        changed = copy.deepcopy(before)
        # Edit the second actual item, preserving both item order and field order.
        shipment = next(n for n in changed['children'] if n['tag']=='GoodsShipment')
        item = [n for n in shipment['children'] if n['tag']=='GoodsItem'][1]
        index = next(i for i,n in enumerate(item['children']) if n['tag']=='supplementaryUnits')
        leaf = item['children'].pop(index)
        self.assertEqual(self.status(self.check(before)), 'optional')
        out = self.check(changed)
        self.assertEqual(self.status(out), 'optional')
        self.assertFalse(self.issues(out))
        item['children'].insert(index, copy.deepcopy(leaf))
        self.assertEqual(changed, before)
        self.assertEqual(self.check(changed), self.check(before))
        self.assertEqual(self.check(copy.deepcopy(changed)), self.check(before))

    def test_Z_negative_and_unknown_correlation_never_become_optional(self):
        self.write([{'code1':CODE, 'code2':'NAR', 'code6':'0'}])
        out = self.check(fixture(additional='Z'))
        self.assertEqual(self.status(out), 'prohibited')
        self.assertEqual(len(self.issues(out)), 1)
        self.assertEqual(self.status(self.check(fixture(additional='Z'), unavailable_lists=['46LT'])), 'pending')
        self.write([None])
        self.assertEqual(self.status(self.check(fixture(additional='Z'))), 'pending')

    def test_Z_optional_numeric_validity_stays_separate_in_public_inspect(self):
        for value in ['0', '-1', 'bad']:
            tree = fixture(units=value, additional='Z')
            result = self.public(tree)
            conditions = [c for c in result['field_conditions'] if c['rules']==['R1028LT'] and c['path']==TARGET]
            self.assertEqual([c['status'] for c in conditions], ['optional'])
            self.assertFalse([i for i in result['issues'] if i.get('rules')==['R1028LT'] and i['path']==TARGET])
            self.assertTrue([i for i in result['issues'] if i['path'].startswith(TARGET.rsplit('[',1)[0]) and i.get('kind')!='conditional'])
