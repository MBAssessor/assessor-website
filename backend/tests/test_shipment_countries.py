from copy import deepcopy
from pathlib import Path
import unittest
from app.domain.document_register.shipment_countries import extract_locations,candidates,apply_to_proposal,reference
from app.services.customs_forms import profile,blank

REF={'aliases':{'LT':['Lietuva','Lithuania'],'UZ':['Uzbekistan'],'TR':['Turkey']},'sha256':'a'*64,'on':'2026-11-02'}
TEXT='CMR\n2 Recipient\nTashkent, Uzbekistan\n3 Krovinio iškrovimo vieta\nDistribution place of property\nг.Ташкент улица Уста-Ширин 254\n4 Krovinio pakrovimo vieta ir data\nLoading place and date\nRudamina, Lietuva\nPridedami dokumentai\nTurkey'
def report():
    return {'status':'proposed','sources':[{'document_id':1,'page_start':1,'page_end':1,'sha256':'b'*64}]}
def ocr(text=TEXT):return {1:{'complete':True,'text':text,'pages':[{'page':1,'text_available':True,'start':0,'end':len(text)}]}}
def proposal():
    spec=profile('ex-ie515-3.10');return {'profile_id':spec['id'],'declaration':blank(spec['tree']),'applied_fields':[],'ready_for_submission':False}

class ShipmentCountryTests(unittest.TestCase):
    def test_explicit_loading_and_corroborated_unloading_are_distinct_from_origin(self):
        fields,todo=extract_locations(TEXT,REF)
        self.assertEqual({k:v['value'] for k,v in fields.items()},{'country_export':'LT','country_destination':'UZ'})
        self.assertFalse(todo);self.assertNotIn('Turkey',fields['country_export']['quote'])
        self.assertEqual(fields['country_destination']['derivation'],'explicit_city_country_pair_corroborates_unloading_city')
    def test_recipient_country_without_same_delivery_city_does_not_fill_destination(self):
        fields,todo=extract_locations(TEXT.replace('г.Ташкент','г.Анкара'),REF)
        self.assertNotIn('country_destination',fields);self.assertIn('country_destination_source_country_missing',todo)
    def test_ambiguous_country_and_unreadable_sections_stay_TODO(self):
        fields,todo=extract_locations(TEXT.replace('Rudamina, Lietuva','Rudamina, Lietuva Turkey'),REF)
        self.assertNotIn('country_export',fields);self.assertIn('country_export_conflicting_countries',todo)
        self.assertFalse(extract_locations('Exporter LT; consignee UZ',REF)[0])
    def test_stale_unavailable_or_multiple_CMR_never_enters_candidate(self):
        for road,source,ref in [({'status':'todo'},ocr(),REF),(report(),{},REF),(report(),ocr(),None),({**report(),'sources':report()['sources']*2},ocr(),REF)]:
            self.assertEqual(candidates(road,source,ref)['fields'],[])
    def test_proposal_preserves_input_and_other_fields_and_cites_source(self):
        p=proposal();before=deepcopy(p);r=candidates(report(),ocr(),REF);out=apply_to_proposal(p,r)
        self.assertEqual(p,before);self.assertEqual(out['shipment_countries']['status'],'proposed')
        self.assertEqual(out['applied_fields'],before['applied_fields']);self.assertFalse(out['ready_for_submission'])
        for f in out['shipment_countries']['fields']:self.assertEqual(f['source']['page'],1);self.assertIn('quote',f['source'])
    def test_existing_different_or_item_level_country_is_never_overwritten(self):
        for item_level in [False,True]:
            p=proposal();ship=next(n for n in p['declaration']['children'] if n['tag']=='GoodsShipment')
            parent=next(n for n in ship['children'] if n['tag']=='GoodsItem') if item_level else ship
            next(n for n in parent['children'] if n['tag']=='countryOfDestination')['text']='TR'
            before=deepcopy(p);out=apply_to_proposal(p,candidates(report(),ocr(),REF))
            self.assertEqual(out['shipment_countries']['status'],'todo');self.assertEqual(out['declaration'],before['declaration'])
    def test_dated_official_reference_contains_used_codes(self):
        ref=reference();self.assertTrue(ref);self.assertIn('LT',ref['aliases']);self.assertIn('UZ',ref['aliases'])

class CountrySourceSaveTests(unittest.TestCase):
    def setUp(self):
        import test_document_shipment_form_source as fixtures
        from app.domain.declarations import attachment_packager as packages
        self.fx=fixtures.ShipmentFormSourceTests();self.fx.setUp()
        self.fx.proposal=apply_to_proposal(self.fx.proposal,candidates(report(),ocr(),REF))
        self.fx.proposal['proposal_fingerprint']=packages._digest({k:v for k,v in self.fx.proposal.items() if k!='proposal_fingerprint'})
        self.fx.reference=fixtures.reference(self.fx.proposal)
    def test_saved_provenance_retains_countries_and_marks_human_override(self):
        result=self.fx.validate();fields=result['document_register_shipment']['shipment_countries']['fields']
        self.assertTrue(all(f['state']=='preserved' for f in fields))
        tree=deepcopy(self.fx.proposal['declaration']);ship=next(n for n in tree['children'] if n['tag']=='GoodsShipment')
        next(n for n in ship['children'] if n['tag']=='countryOfDestination')['text']='TR'
        result=self.fx.validate(tree)
        row=next(f for f in result['document_register_shipment']['shipment_countries']['fields'] if f['field']=='country_destination')
        self.assertEqual(row['state'],'manual_override');self.assertEqual(row['value'],'UZ');self.assertEqual(row['saved_value'],'TR')
    def test_forged_path_and_authority_are_rejected_before_save(self):
        from app.domain.declarations import attachment_packager as packages
        for kind in ['path','authority']:
            built=deepcopy(self.fx.proposal)
            if kind=='path':built['shipment_countries']['fields'][0]['path']='Declaration/Exporter/identificationNumber'
            else:built['shipment_countries']['automatic_save']=True
            with self.assertRaises(packages.DeclarationAttachmentValidationError):self.fx.validate(built=built)
