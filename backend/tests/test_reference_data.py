import unittest
from pathlib import Path
from datetime import date
from fastapi import HTTPException
from sqlalchemy import text
from test_record_links import TestRecordLinks
from test_records_api import _request,_User,_Role
from app.api.v1.endpoints.reference_data import PartyIn,create_party,update_party,parties,entries,lists,usage

class TestReferenceData(TestRecordLinks):
    def test_ex_general_transport_and_goods_lists_are_available_at_exact_fields(self):
        from app.api.v1.endpoints.reference_data import field_choices, FieldChoicesIn
        cases = [
            ('security', '428COM', '2'),
            ('specificCircumstanceIndicator', '456COM', 'A20'),
            ('invoiceCurrency', '18LT', 'EUR'),
            ('GoodsShipment.DeliveryTerms.incotermCode', '436COM', 'DAP'),
            ('GoodsShipment.Consignment.modeOfTransportAtBorder', '465COM', '3'),
            ('GoodsShipment.Consignment.DepartureTransportMeans.typeOfIdentification', '467COM', '30'),
            ('GoodsShipment.Consignment.ActiveBorderTransportMeans.nationality', '500COM', 'LT'),
            ('GoodsShipment.GoodsItem.DangerousGoods.unNumber', '472COM', '1203'),
            ('GoodsShipment.GoodsItem.CommodityCode.harmonisedSystemSubheadingCode', '435COM', '010121'),
        ]
        for suffix, code, value in cases:
            with self.subTest(field=suffix):
                path = 'IE515.Declaration.' + suffix
                result = field_choices(FieldChoicesIn(profile_id='ex-ie515-3.10', path=path, q=value,
                                                      on=date(2026, 9, 25)), self.admin)
                self.assertTrue(result['available'])
                self.assertEqual(result['list_id'], code)
                self.assertIn(value, {row['code'] for row in result['items']})
                self.assertTrue(any(row['profile_id'] == 'ex-ie515-3.10' and row['path'] == path
                                    for row in usage(code, self.admin)['items']))

    def test_ex_similarly_named_country_and_payment_fields_use_different_lists(self):
        from app.api.v1.endpoints.reference_data import field_choices, FieldChoicesIn
        def choices(suffix):
            return field_choices(FieldChoicesIn(profile_id='ex-ie515-3.10',
                path='IE515.Declaration.GoodsShipment.' + suffix, on=date(2026, 9, 25),
                q='US' if 'country' in suffix else ''), self.admin)
        destination = choices('countryOfDestination')
        exported = choices('countryOfExport')
        self.assertEqual(destination['list_id'], '419COM')
        self.assertEqual(exported['list_id'], '514COM')
        self.assertIn('US', {row['code'] for row in destination['items']})
        self.assertNotIn('US', {row['code'] for row in exported['items']})
        freight = choices('Consignment.TransportCharges.methodOfPayment')
        item_freight = choices('GoodsItem.TransportCharges.methodOfPayment')
        duties = choices('GoodsItem.DutiesAndTaxes.methodOfPayment')
        self.assertEqual(freight['list_id'], '463COM')
        self.assertEqual(item_freight['items'], freight['items'])
        self.assertEqual(duties['list_id'], '439COM')
        self.assertNotEqual(freight['items'], duties['items'])

    def test_ex_list_validity_and_validation_preserve_incomplete_drafts(self):
        from copy import deepcopy
        from unittest.mock import patch
        from app.api.v1.endpoints.reference_data import field_choices, FieldChoicesIn
        from app.services.customs_forms import profile, blank, inspect
        for day, expected in [(date(2026, 4, 1), True), (date(2026, 9, 25), False)]:
            result = field_choices(FieldChoicesIn(profile_id='ex-ie515-3.10',
                path='IE515.Declaration.internalCurrencyUnit', q='BGN', on=day), self.admin)
            self.assertEqual('BGN' in {row['code'] for row in result['items']}, expected)
        draft = blank(profile('ex-ie515-3.10')['tree'])
        next(row for row in draft['children'] if row['tag'] == 'totalAmountInvoiced')['text'] = '100'  # R725LT permits currency only with an amount.
        currency = next(row for row in draft['children'] if row['tag'] == 'invoiceCurrency')
        currency['text'] = 'ZZZ'
        before = deepcopy(draft)
        with patch('app.services.customs_code_validation.date') as clock:
            clock.today.return_value = date(2026, 9, 25)
            report = inspect('ex-ie515-3.10', draft)
            self.assertTrue(any('18LT' in row['message'] and 'invoiceCurrency[1]' in row['path']
                                for row in report['issues']))
            self.assertFalse(report['ready_for_submission'])
            self.assertEqual(draft, before)
            currency['text'] = 'EUR'
            corrected = inspect('ex-ie515-3.10', draft)
        self.assertFalse(any('invoiceCurrency[1]' in row['path'] for row in corrected['issues']))
        self.assertGreater(corrected['issue_count'], 0)  # Other unfinished fields remain reported.

    def test_ex_document_lists_remain_export_specific(self):
        from app.api.v1.endpoints.reference_data import field_choices, FieldChoicesIn
        for parent in ('IE515.Declaration.GoodsShipment.', 'IE515.Declaration.GoodsShipment.GoodsItem.'):
            for suffix, code in [('PreviousDocument.type', '444COM'), ('AdditionalInformation.code', '6CMP'),
                                 ('SupportingDocument.type', '3CMP'), ('AdditionalReference.type', '5CMP')]:
                with self.subTest(field=parent + suffix):
                    result = field_choices(FieldChoicesIn(profile_id='ex-ie515-3.10', path=parent + suffix,
                                                          on=date(2026, 9, 25)), self.admin)
                    self.assertEqual(result['list_id'], code)
                    self.assertTrue(result['items'])
                    self.assertNotIn('binding_rule', result)

    def test_im_document_lists_respect_qualifier_and_exact_path(self):
        from app.api.v1.endpoints.reference_data import field_choices,FieldChoicesIn
        from app.services.document_codelists import document_binding
        for parent in ('IE415.Declaration.GoodsShipment.','IE415.Declaration.GoodsShipment.GoodsItem.'):
            for suffix,code in [('PreviousDocument.type','591COM'),('AdditionalInformation.code','14CMP'),('SupportingDocument.type','12CMP'),('AdditionalReference.type','13CMP')]:
                base=dict(profile_id='im-ie415-3.10',path=parent+suffix,on=date(2026,9,25))
                for qualifier in ('','LT'):
                    result=field_choices(FieldChoicesIn(**base,cc_qualifier=qualifier),self.admin)
                    self.assertEqual(result['list_id'],code);self.assertTrue(result['available']);self.assertTrue(result['items'])
                foreign=field_choices(FieldChoicesIn(**base,cc_qualifier='DE'),self.admin)
                self.assertFalse(foreign['available']);self.assertEqual(foreign['items'],[])
        self.assertIsNone(document_binding('ex-ie515-3.10','IE415.Declaration.GoodsShipment.SupportingDocument.type'))
        self.assertIsNone(document_binding('im-ie415-3.10','IE415.Declaration.GoodsShipment.Consignment.SupportingDocument.type'))
        for code in ('Y040','Y041','Y042'):
            result=field_choices(FieldChoicesIn(profile_id='im-ie415-3.10',path='IE415.Declaration.GoodsShipment.AdditionalReference.type',q=code),self.admin)
            self.assertNotIn(code,[r['code'] for r in result['items']])
        self.assertTrue(any(r['profile_id']=='im-ie415-3.10' for r in usage('12CMP',self.admin)['items']))

    def test_field_choices_bind_schema_and_procedure(self):
        from app.api.v1.endpoints.reference_data import field_choices,FieldChoicesIn
        base={'profile_id':'ex-ie515-3.10','path':'IE515.Declaration.GoodsShipment.GoodsItem.Procedure.requestedProcedure','declaration_type':'EX','additional_declaration_type':'A'}
        result=field_choices(FieldChoicesIn(**base),self.admin)
        self.assertEqual(result['list_id'],'446COM')
        self.assertIn('10',{r['code'] for r in result['items']})
        self.assertTrue(result['filters'])
        impossible=field_choices(FieldChoicesIn(**{**base,'declaration_type':'INVALID'}),self.admin)
        self.assertEqual(impossible['items'],[])
        previous=field_choices(FieldChoicesIn(**{**base,'path':base['path'].replace('requestedProcedure','previousProcedure'),'requested_procedure':'10'}),self.admin)
        self.assertEqual(previous['list_id'],'445COM');self.assertEqual(previous['filters'][0]['list'],'20LT')
        with self.assertRaises(HTTPException):field_choices(FieldChoicesIn(**{**base,'path':'IE515.Declaration.mrn'}),self.admin)
    def test_ntks_exact_mapping_and_domain(self):
        from app.api.v1.endpoints.reference_data import field_choices,FieldChoicesIn
        for path,original,published in [
            ('CC015C.Representative.status','CL094','654COM'),
            ('CC015C.TransitOperation.additionalDeclarationType','CL042','649COM'),
            ('CC015C.Consignment.HouseConsignment.ConsignmentItem.Packaging.typeOfPackages','CL017','644COM')]:
            result=field_choices(FieldChoicesIn(profile_id='tr-cc015c-4.00',path=path,on=date(2026,9,25)),self.admin)
            self.assertTrue(result['available'])
            self.assertEqual(result['domain'],'NTKS')
            self.assertEqual(result['list_id'],original)
            self.assertEqual(result['published_list_id'],published)
            self.assertTrue(result['items'])
        result=field_choices(FieldChoicesIn(profile_id='tr-cc015c-4.00',path='CC015C.Representative.status',q="%' OR 1=1 --"),self.admin)
        self.assertEqual(result['items'],[])
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with cls.engine.begin() as c:
            sql=(Path(__file__).parents[1]/'app/db/migrations/0189_declaration_parties.sql').read_text()
            for s in sql.split(';'):
                if s.strip() not in ('','BEGIN','COMMIT'):c.execute(text(s))
    def setUp(self):
        with self.engine.begin() as c:c.execute(text('DELETE FROM declaration_parties'))
        super().setUp()
    def test_party_roundtrip_version_tenant_and_inactive(self):
        with self.SessionLocal() as db:
            out=create_party(PartyIn(name='Sender',country='LT'),_request(),db,self.admin)
        with self.SessionLocal() as db:
            row=parties('',False,db,self.admin)['items'][0];self.assertEqual(row['id'],out['id'])
            other=_User(id=3,client_id=2,role=_Role('admin'))
            self.assertEqual(parties('',False,db,other)['items'],[])
            with self.assertRaises(HTTPException):update_party(out['id'],PartyIn(name='Wrong',version=1),_request(),db,other)
            update_party(out['id'],PartyIn(name='Changed',version=1,active=False),_request(),db,self.admin)
            self.assertEqual(parties('',False,db,self.admin)['items'],[])
            self.assertEqual(parties('',True,db,self.admin)['items'][0]['version'],2)
            with self.assertRaises(HTTPException):update_party(out['id'],PartyIn(name='Stale',version=1),_request(),db,self.admin)
    def test_client_cannot_change_party(self):
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException):create_party(PartyIn(name='X'),_request(),db,_User(id=2,client_id=2,role=_Role('client')))
    def test_official_snapshot_validity_and_exact_usage(self):
        catalog=lists(self.admin);self.assertEqual(len(catalog['items']),206)
        result=entries('390COM','2',date(2026,9,25),False,0,self.admin)
        self.assertTrue(result['items'])
        self.assertTrue(all(not r['valid_to'] or r['valid_to']>='2026-09-25' for r in result['items']))
        self.assertTrue(usage('390COM',self.admin)['items'])
        self.assertEqual(entries('18LT',"%' OR 1=1 --",date(2026,9,25),False,0,self.admin)['items'],[])
        with self.assertRaises(HTTPException):entries('CL_NOT_A_REAL_LIST','',date(2026,9,25),False,0,self.admin)

    def test_xml_registry_import_skips_duplicates_and_preserves_existing(self):
        from app.api.v1.endpoints.reference_data import XmlPartiesIn,import_xml_parties
        with self.SessionLocal() as db:
            old=create_party(PartyIn(name='Original',eori='LTTEST001',active=False),_request(),db,self.admin)
            payload=XmlPartiesIn(items=[
                {'source_key':'carrier','eori':'lttest001','name':'Changed XML name','city':'Other'},
                {'source_key':'sender','name':'Nauja organizacija','eori':'LTTEST002','country':'LT','city':'Vilnius'},
                {'source_key':'recipient','name':'Nauja organizacija','eori':'LTTEST002'},
                {'source_key':'unnamed','eori':'LTTEST003'},
                {'source_key':'named','name':'Gavėjas be EORI','country':'TJ'},
                {'source_key':'named-again','name':'gavėjas be eori'},
                {'source_key':'invalid','name':'Wrong country','country':'BAD'},
            ])
            result=import_xml_parties(payload,_request(),db,self.admin)
            self.assertEqual(result['created'],2)
            self.assertEqual([x['status'] for x in result['items']],['existing','created','existing','missing_name','created','existing','invalid'])
            row=db.execute(text('SELECT * FROM declaration_parties WHERE id=:id'),{'id':old['id']}).mappings().one()
            self.assertEqual(row['name'],'Original');self.assertEqual(row['version'],1);self.assertEqual(row['city'],'');self.assertEqual(row['active'],0)
            replay=import_xml_parties(payload,_request(),db,self.admin)
            self.assertEqual(replay['created'],0)
            self.assertEqual(result['items'][1]['id'],replay['items'][1]['id'])

    def test_xml_registry_import_is_tenant_scoped_and_requires_staff(self):
        from app.api.v1.endpoints.reference_data import XmlPartiesIn,import_xml_parties
        payload=XmlPartiesIn(items=[{'source_key':'one','name':'Shared name','eori':'LTTEST100'}])
        with self.SessionLocal() as db:
            mine=import_xml_parties(payload,_request(),db,self.admin)
            other=import_xml_parties(payload,_request(),db,_User(id=2,client_id=2,role=_Role('admin')))
            self.assertNotEqual(mine['items'][0]['id'],other['items'][0]['id'])
            with self.assertRaises(HTTPException):import_xml_parties(payload,_request(),db,_User(id=2,client_id=2,role=_Role('client')))

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(TestReferenceData(name) for name in TestReferenceData.__dict__ if name.startswith('test_'))
