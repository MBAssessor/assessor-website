from copy import deepcopy
import unittest
from uuid import uuid4
from pydantic import ValidationError
from app.domain.preparation.description_facts import evaluate_description_fact_claims as evaluate
from app.domain.preparation.description_facts import DescriptionFactsIn,FactClaim


def fact(prop,literal,kind='invoice',**changes):
    source={'kind':kind,'source_key':kind+'-1','version':'v1','original_sha256':'a'*64,'extraction_sha256':'b'*64,
        'location':{'kind':'page_text','locator':'line 1','page':1},'quote':f'{prop}: {literal}',
        'claimed_current':True,'model':'A123','article':'ART-1','same_item_review_claimed':True}
    source.update(changes)
    return {'property':prop,'literal':literal,'source':source}


def payload(facts):return {'item':{'item_key':'goods-1','model':'A123','article':'ART-1'},'facts':facts}
def slot(report,name,attribute=None):return next(p for p in report['properties'] if p['property']==name and p['attribute']==attribute)


class DescriptionFactPolicyTests(unittest.TestCase):
    def test_extraction_offsets_do_not_invent_a_pdf_page(self):
        data=payload([fact('name','Pump A123',location={'kind':'extraction_text','locator':'unicode:0:9'})])
        result=evaluate(data)
        self.assertEqual(result['policy_version'],2)
        self.assertEqual(result['candidates'][0]['source']['location'],
                         {'kind':'extraction_text','locator':'unicode:0:9','page':None})
        self.assertEqual(slot(result,'name')['state'],'observed_requires_review')
        data['facts'][0]['source']['location']['page']=1
        with self.assertRaises(ValidationError):evaluate(data)

    def test_invoice_exact_model_spec_and_packing_rank_without_approval(self):
        data=payload([fact('name','Pump A123'),fact('material','steel','manufacturer_spec'),fact('packaging','2 boxes','packing')])
        before=deepcopy(data);result=evaluate(data);self.assertEqual(data,before)
        self.assertEqual(slot(result,'material')['state'],'observed_requires_review')
        self.assertEqual(len(slot(result,'material')['preferred_fact_ids']),1)
        for key in ['source_evidence_verified','description_sufficiency_assessed','complete','approved','changed',
                    'eligible_for_mapping','business_rules_checked','ready_for_submission','handoff_available']:self.assertIs(result[key],False)
        self.assertIsNone(result['proposed_wording']);self.assertIsNone(result['approved_final_text'])

    def test_nonempty_exact_model_and_all_supplied_identifiers_required(self):
        for change in [{'model':'a123'},{'model':'A124'},{'model':None},{'article':'OTHER'}]:
            result=evaluate(payload([fact('material','steel','manufacturer_spec',**change)]))
            self.assertEqual(slot(result,'material')['state'],'missing');self.assertTrue(result['candidates'][0]['policy_reasons'])
        data=payload([fact('material','steel','manufacturer_spec',model=None)]);data['item']['model']=None
        self.assertEqual(slot(evaluate(data),'material')['state'],'missing')

    def test_priority_never_resolves_different_literals_or_whitespace(self):
        result=evaluate(payload([fact('material','steel','manufacturer_spec'),fact('material','plastic')]))
        material=slot(result,'material');self.assertEqual(material['distinct_literals'],['plastic','steel'])
        self.assertEqual(material['state'],'differing_literals_require_review');self.assertIsNone(material['selected_fact_id'])
        result=evaluate(payload([fact('material','steel'),fact('material',' steel ')]))
        self.assertEqual(len(slot(result,'material')['distinct_literals']),2)

    def test_stale_unrelated_and_catalogue_do_not_fill_missing_properties(self):
        catalogue=fact('purpose','pumping','catalogue',location={'kind':'catalogue_entry','locator':'entry 1'},
                       catalogue_identity_review_claimed=True,catalogue_freshness_review_claimed=False)
        data=payload([fact('material','steel',claimed_current=False),fact('composition','iron',same_item_review_claimed=False),catalogue])
        result=evaluate(data)
        for name in ['material','composition','purpose']:self.assertEqual(slot(result,name)['state'],'missing')
        data['facts'][2]['source']['catalogue_freshness_review_claimed']=True
        self.assertEqual(slot(evaluate(data),'purpose')['state'],'observed_requires_review')
        data['facts'][2]['source']['article']='different'
        self.assertEqual(slot(evaluate(data),'purpose')['state'],'missing')

    def test_clarification_needs_item_property_attribute_question_and_review_claims(self):
        f=fact('purpose','pumping','clarification',location={'kind':'clarification_excerpt','locator':'line 1'},
            question_id=str(uuid4()),question_item_key='goods-1',question_property='purpose',answer_review_claimed=True)
        self.assertEqual(slot(evaluate(payload([f])),'purpose')['state'],'observed_requires_review')
        for change in [{'question_item_key':'goods-2'},{'question_property':'material'},{'answer_review_claimed':False},
                       {'question_id':None},{'question_attribute':'other'}]:
            modified=deepcopy(f);modified['source'].update(change)
            self.assertEqual(slot(evaluate(payload([modified])),'purpose')['state'],'missing')

    def test_specification_attributes_remain_separate_unverified_claims(self):
        voltage=fact('specification','230 V','manufacturer_spec');voltage['attribute']='voltage'
        frequency=fact('specification','50 Hz','manufacturer_spec');frequency['attribute']='frequency'
        result=evaluate(payload([voltage,frequency]))
        for label in ['voltage','frequency']:self.assertEqual(slot(result,'specification',label)['state'],'observed_requires_review')

    def test_generic_name_is_warning_only_never_a_sufficiency_certificate(self):
        result=evaluate(payload([fact('name','Parts A123')]))
        self.assertIn('generic_name_requires_review',result['warnings']);self.assertEqual(slot(result,'purpose')['state'],'missing')
        result=evaluate(payload([fact('name','Pump A123')]))
        self.assertFalse(result['description_sufficiency_assessed'] or result['complete'])

    def test_strict_types_bounds_unsafe_text_and_invented_literal_rejected(self):
        for change in [{'claimed_current':1},{'same_item_review_claimed':'true'},{'original_sha256':'bad'},
                       {'quote':'unrelated text'},{'version':'\nsecret'},{'model':'\ud800'}]:
            data=payload([fact('name','Pump A123',**change)])
            with self.assertRaises((ValueError,ValidationError)):evaluate(data)
        for facts in [tuple([fact('name','Pump')]),[fact('name','Pump')]*201]:
            with self.assertRaises((ValueError,ValidationError)):evaluate(payload(facts))
        with self.assertRaises(ValueError):evaluate(payload([fact('name','Pump')]*2))
        with self.assertRaises(ValidationError):evaluate(payload([fact('name','x'*513)]))
        with self.assertRaises(ValidationError):evaluate(payload([fact('name','Pump',location={'kind':'clarification_excerpt','locator':'line 1'})]))
        data=payload([fact('name','Pump')]);data['approved']=True
        with self.assertRaises(ValidationError):evaluate(data)

    def test_identity_literals_cannot_override_target_and_input_order_has_no_selection(self):
        result=evaluate(payload([fact('model','OTHER')]))
        self.assertEqual(slot(result,'model')['state'],'missing')
        data=payload([fact('name','Pump A123'),fact('material','steel','manufacturer_spec')])
        first=evaluate(data);data['facts'].reverse();self.assertEqual(first,evaluate(data))
        for change in [{'version':'v2'},{'quote':'New quote: steel'},{'claimed_current':False}]:
            modified=deepcopy(data);modified['facts'][0]['source'].update(change)
            self.assertNotEqual(first['input_fingerprint'],evaluate(modified)['input_fingerprint'])

    def test_prevalidated_instances_are_revalidated_after_mutation(self):
        nested=FactClaim.model_validate(fact('name','Pump A123'));nested.literal='invented'
        with self.assertRaises(ValidationError):evaluate(payload([nested]))
        root=DescriptionFactsIn.model_validate(payload([fact('name','Pump A123')]))
        root.facts[0].source.original_sha256='bad'
        with self.assertRaises(ValidationError):evaluate(root)
        root=DescriptionFactsIn.model_validate(payload([fact('name','Pump A123')]))
        root.facts[0].source.same_item_review_claimed='true'
        with self.assertRaises(ValidationError):evaluate(root)
