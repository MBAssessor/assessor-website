"""Exact local relationship and unresolved-context boundaries, synthetic only."""
from copy import deepcopy
import unittest
from app.services.customs_forms import profile,blank
from app.services.ex_goods_validation import rows
from app.services.ex_additional_relations_validation import validate_additional_relations

SPEC=profile('ex-ie515-3.10')
def leaf(tag,text):return {'tag':tag,'text':text,'children':[]}
def group(tag,*children):return {'tag':tag,'text':'','children':list(children)}
def put(node,tag,text):
    node['children']=[child for child in node['children'] if child['tag']!=tag]+[leaf(tag,text)]
def fixture(kind='A'):
    tree=blank(SPEC['tree']);put(tree,'additionalDeclarationType',kind)
    shipment=rows(tree,'GoodsShipment')[0];item=rows(shipment,'GoodsItem')[0]
    return tree,shipment,item
def selected(result,rule):
    return ([i for i in result[0] if rule in i['rules']],
            [c for c in result[1] if rule in c['rules']])

class AdditionalRelationsTests(unittest.TestCase):
    def check(self,tree,spec=SPEC):
        before=deepcopy(tree);result=validate_additional_relations(spec,tree)
        self.assertEqual(tree,before);self.assertFalse(result[2]['complete']);return result
    def test_acceptance_both_levels_and_item_occurrences(self):
        tree,shipment,item=fixture();put(shipment,'dateOfAcceptance','2026-09-01T00:00:00Z')
        put(item,'dateOfAcceptance','2026-09-01T00:00:00Z')
        other=deepcopy(item);put(other,'dateOfAcceptance','');shipment['children'].append(other)
        issues,conditions=selected(self.check(tree),'R1045LT')
        self.assertEqual(len(issues),1);self.assertIn('GoodsItem[1]',issues[0]['path'])
        self.assertEqual(len(conditions),2)
    def test_acceptance_either_level_does_not_violate(self):
        for header,itemdate in [('2026-09-01T00:00:00Z',''),('','2026-09-01T00:00:00Z'),('','')]:
            tree,shipment,item=fixture();put(shipment,'dateOfAcceptance',header);put(item,'dateOfAcceptance',itemdate)
            self.assertFalse(selected(self.check(tree),'R1045LT')[0])
    def test_duplicate_acceptance_leaf_is_unknown_not_a_pass(self):
        tree,shipment,item=fixture();put(shipment,'dateOfAcceptance','one')
        shipment['children'].append(leaf('dateOfAcceptance','two'));put(item,'dateOfAcceptance','three')
        issues,conditions=selected(self.check(tree),'R1045LT')
        self.assertFalse(issues);self.assertEqual(conditions[0]['status'],'pending')
    def test_retrospective_needs_header_9ed0_not_item_document(self):
        tree,shipment,item=fixture('R');item['children'].append(group('SupportingDocument',leaf('type','9ED0')))
        self.assertEqual(len(selected(self.check(tree),'R1153LT')[0]),1)
        shipment['children'].append(group('SupportingDocument',leaf('type','9ED0')))
        self.assertFalse(selected(self.check(tree),'R1153LT')[0])
    def test_other_kind_no_new_requirement_and_unknown_kind_pending(self):
        for kind,status in [('A','optional'),(' R ','pending'),('UNKNOWN','pending')]:
            tree,_,_=fixture(kind);issues,conditions=selected(self.check(tree),'R1153LT')
            self.assertFalse(issues);self.assertEqual(conditions[0]['status'],status)
    def test_malformed_supporting_type_cannot_prove_absence(self):
        tree,shipment,_=fixture('R');shipment['children'].append(group('SupportingDocument',leaf('type','')))
        issues,conditions=selected(self.check(tree),'R1153LT')
        self.assertFalse(issues);self.assertEqual(conditions[0]['status'],'pending')
    def test_excise_first_base_unit_context_is_pending_and_not_guessed(self):
        tree,_,item=fixture()
        item['children'].append(group('DutiesAndTaxes',leaf('taxType','100'),
            group('TaxBase',leaf('measurementUnitAndQualifier','LTR')),
            group('TaxBase',leaf('measurementUnitAndQualifier','KGM'))))
        issues,conditions=selected(self.check(tree),'R1131LT')
        self.assertFalse(issues);self.assertEqual(len(conditions),1)
        self.assertIn('TaxBase[1]',conditions[0]['path']);self.assertEqual(conditions[0]['status'],'pending')
        self.assertIn('code2+code3',conditions[0]['reason'])
    def test_non_excise_and_absent_first_unit_do_not_claim_correlation(self):
        for tax,bases in [('A00',[group('TaxBase',leaf('measurementUnitAndQualifier','LTR'))]),
                          ('100',[group('TaxBase'),group('TaxBase',leaf('measurementUnitAndQualifier','LTR'))])]:
            tree,_,item=fixture();item['children'].append(group('DutiesAndTaxes',leaf('taxType',tax),*bases))
            self.assertFalse(selected(self.check(tree),'R1131LT')[1])
    def test_presentation_pre_lodged_mrn_unknown_cannot_be_overridden(self):
        for kind,status in [('D','pending'),('E','pending'),('F','pending'),('A','optional')]:
            tree,_,_=fixture(kind);put(tree,'dateAndTimeOfPresentationOfGoods','2026-09-01T00:00:00Z')
            tree['operator_attested_mrn_absent']=True
            issues,conditions=selected(self.check(tree),'R974LT')
            self.assertFalse(issues);self.assertEqual(conditions[0]['status'],status)
    def test_profile_drift_leaves_all_pending_without_source_page_claim(self):
        tree,_,_=fixture('R');spec=deepcopy(SPEC);spec['tree']['source_page']=125
        result=self.check(tree,spec);self.assertFalse(result[0])
        self.assertEqual(len(result[1]),4)
        self.assertTrue(all(c['status']=='pending' and c['source_pages']==[] for c in result[1]))

if __name__=='__main__':unittest.main()
