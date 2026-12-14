"""Public partial form inspection reaches EX17 rules without claiming readiness."""
from copy import deepcopy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.domain.preparation.rule_inventory import build_rule_inventory
from test_ex_additional_relations_validation import fixture,put,group,leaf,SPEC
from test_ex_totals_validation import amount,mass
from test_ex_conditional_validation import document
from ex_rule_coverage_assertions import assert_ex_rule_coverage

class Ex17IntegrationTests(unittest.TestCase):
    def report(self,tree):
        before=deepcopy(tree);result=inspect(SPEC['id'],tree)
        self.assertEqual(tree,before);assert_ex_rule_coverage(self,result)
        self.assertFalse(result['ready_for_submission']);return result
    def test_local_errors_and_raw_lexical_are_exposed_together(self):
        tree,shipment,item=fixture('R')
        put(shipment,'dateOfAcceptance','2026-09-01T00:00:00Z')
        put(item,'dateOfAcceptance','2026-09-01T00:00:00Z')
        tree['children'].append(group('Authorisation',leaf('type','C512'),leaf('referenceNumber','Ž')))
        report=self.report(tree);rules={r for i in report['issues'] for r in i.get('rules',[])}
        self.assertTrue({'R1045LT','R1153LT','R1143LT'}<=rules)
    def test_sum_mismatches_are_visible_in_public_inventory(self):
        tree=amount(document(),total='2.00',payable=('1.00',))
        mass(tree,consignment='10',items=('5',))
        report=self.report(tree);rules={r for i in report['issues'] for r in i.get('rules',[])}
        self.assertTrue({'R620LT','R756LT'}<=rules)
        inventory=build_rule_inventory(SPEC,report)
        indexed={r['rule_id']:r for r in inventory['rules']}
        self.assertEqual(indexed['R620LT']['issue_occurrence_count'],1)
        self.assertEqual(indexed['R756LT']['issue_occurrence_count'],1)
        self.assertFalse(inventory['inventory_exhaustive'])
    def test_unknown_context_is_still_pending_despite_operator_attestation(self):
        tree,_,item=fixture('D');put(tree,'dateAndTimeOfPresentationOfGoods','2026-09-01T00:00:00Z')
        item['children'].append(group('DutiesAndTaxes',leaf('taxType','100'),
            group('TaxBase',leaf('measurementUnitAndQualifier','LTR'))))
        tree['operator_attestation']={'accepted':True,'reason':'synthetic operator knows facts'}
        with self.assertRaises(HTTPException) as caught:inspect(SPEC['id'],tree)
        self.assertEqual(caught.exception.status_code,422)
        del tree['operator_attestation']
        report=self.report(tree)
        pending={r for c in report['field_conditions'] if c['status']=='pending' for r in c['rules']}
        self.assertTrue({'R974LT','R1131LT'}<=pending)
        self.assertFalse(report['business_rules_checked'])
    def test_identical_complete_address_consignees_are_compared_with_real_country_list(self):
        tree,shipment,item=fixture('A')
        consignee=group('Consignee',leaf('name','Synthetic buyer'),
            group('Address',leaf('streetAndNumber','Synthetic street 1'),
                  leaf('postcode','00001'),leaf('city','Synthetic city'),leaf('country','LT')))
        item['children'].append(deepcopy(consignee))
        shipment['children'].append(deepcopy(item))
        report=self.report(tree)
        issues=[i for i in report['issues'] if i.get('rules')==['R765LT']]
        self.assertTrue(issues,'Complete identical name/address parties must not become unknown due to an unloaded country list')
        self.assertFalse(any(c['status']=='pending' for c in report['field_conditions'] if c['rules']==['R765LT']))

if __name__=='__main__':unittest.main()
