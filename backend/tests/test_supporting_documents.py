from copy import deepcopy
import unittest
from app.domain.document_register.supporting_documents import candidates, apply_to_proposal, MAPPINGS
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import profile, blank

UIDS=['11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222','33333333-3333-4333-8333-333333333333']

class DocumentReferenceTests(unittest.TestCase):
    def setUp(self):
        self.rows=[{'logical_id':uid,'document_id':60,'page_start':i+1,'page_end':i+1,
                    'document_kind':kind,'purpose':'unknown','document_number':num,'issue_date':'2026-10-27',
                    'issuer':'Issuer','confirmed':True}
                   for i,(uid,kind,num) in enumerate(zip(UIDS,['cmr','invoice','packing_list'],['VP0163656','AVP No.6952713','2743']))]
        self.reg={'source_current':True,'revision':2,'documents':self.rows,'applied':{'current':True,'logical_ids':UIDS}}
        self.source={'files':[{'document_id':60,'state':'available','sha256':'a'*64}]}
        self.ocr={60:{'complete':True,'text':'CMRINVPACK','pages':[{'page':i+1,'start':i*3,'end':i*3+3,'text_available':True} for i in range(3)]}}
        self.catalog={'on':'2026-10-30','snapshot_sha256':'b'*64,'codes':[{'list_id':v[1],'code':v[2],'label':v[3]} for v in MAPPINGS.values()]}
        self.spec=profile('ex-ie515-3.10')
        self.tree=blank(self.spec['tree'])
        shipment=next(n for n in self.tree['children'] if n['tag']=='GoodsShipment')
        if not any(n['tag']=='Consignment' for n in shipment['children']):
            ss=next(n for n in self.spec['tree']['children'] if n['tag']=='GoodsShipment')
            shipment['children'].insert(0,blank(next(n for n in ss['children'] if n['tag']=='Consignment')))
        self.proposal={'declaration':self.tree,'register_goods':[{'logical_document_id':UIDS[1]}]}

    def report(self):return candidates(self.reg,self.source,self.ocr,self.catalog)
    def apply(self):return apply_to_proposal(self.proposal,self.report())

    def test_invoice_and_transport_target_distinct_classifiers(self):
        out=self.apply()['document_references'];self.assertEqual(len(out['fields']),9)
        self.assertTrue(any('Consignment[1]/TransportDocument' in f['path'] and f['value']=='N730' for f in out['fields']))
        self.assertTrue(any('/GoodsShipment[1]/SupportingDocument' in f['path'] and f['value']=='N380' for f in out['fields']))
        self.assertTrue(any('TransportDocument' in f['path'] and f['value']=='N271' for f in out['fields']))
        self.assertFalse(out['customs_selection_confirmed']);self.assertFalse(out['ready_for_submission'])

    def test_issue_date_never_becomes_validity_date(self):
        self.assertFalse(any('date' in f['field'].lower() for f in self.apply()['document_references']['fields']))

    def dated_sources(self):
        self.ocr[60]['text']='2026-10-27'*3
        self.ocr[60]['pages']=[{'page':i+1,'start':i*10,'end':i*10+10,'text_available':True} for i in range(3)]
        for i,row in enumerate(self.rows):
            row['field_provenance']={'issue_date':{'page':i+1,'start':i*10,'end':i*10+10,'raw_value':'2026-10-27'}}

    def test_exact_source_dates_are_local_for_invoice_and_transport(self):
        self.dated_sources();before=deepcopy(self.proposal);out=self.apply()
        self.assertEqual(before,self.proposal)
        dates=out['document_references']['local_dates'];self.assertEqual(len(dates),3)
        self.assertEqual({d['value']['role'] for d in dates},{'issue'})
        self.assertTrue(any('/TransportDocument' in d['path'] for d in dates))
        self.assertTrue(any('/SupportingDocument' in d['path'] for d in dates))
        second=apply_to_proposal(out,self.report());self.assertEqual(out['declaration'],second['declaration'])
        self.assertEqual(len(second['document_references']['local_dates']),3)
        self.assertFalse(any('dateOfValidity' in f['path'] for f in out['document_references']['fields']))

    def test_bad_date_or_stale_source_never_receives_local_date(self):
        self.dated_sources();self.rows[1]['field_provenance']['issue_date']['raw_value']='2026-10-26'
        self.assertEqual(len(self.apply()['document_references']['local_dates']),2)
        self.reg['source_current']=False;self.assertEqual(self.apply()['document_references']['local_dates'],[])

    def test_date_schema_rejects_invalid_calendar_or_wrong_source_interval(self):
        from app.schemas.paper_data import validate_paper_data
        self.dated_sources();receipt=self.apply()['document_references']['local_dates'][0]['value']
        data={'version':1,'profile':'ex-ie515-3.10','document_reference_date':receipt}
        validate_paper_data('TransportDocument',data,'ex-ie515-3.10')
        for mutate in [lambda d:d['document_reference_date'].update(value='2026-02-30'),lambda d:d['document_reference_date']['source'].update(end=1000),lambda d:d['document_reference_date'].update(role='validity')]:
            bad=deepcopy(data);mutate(bad)
            with self.assertRaises(ValueError):validate_paper_data('SupportingDocument',bad,'ex-ie515-3.10')
        self.assertEqual(self.apply()['document_references']['candidates'][1]['issue_date'],'2026-10-27')

    def test_stale_registry_does_not_transfer(self):
        self.reg['source_current']=False;self.assertEqual(self.apply()['document_references']['fields'],[])

    def test_unapplied_document_not_transferred(self):
        self.reg['applied']['logical_ids']=[UIDS[0],UIDS[2]]
        self.assertFalse(any(f['value']=='N380' for f in self.apply()['document_references']['fields']))

    def test_missing_ocr_page_not_transferred(self):
        self.ocr[60]['pages']=self.ocr[60]['pages'][:1]
        self.assertEqual(len(self.apply()['document_references']['fields']),3)

    def test_certificate_not_assigned_generic_code(self):
        self.rows[1]['document_kind']='veterinary_certificate'
        self.assertEqual(self.report()['candidates'][1]['status'],'todo')

    def test_specific_confirmed_quality_certificate_uses_exact_LT_label(self):
        self.rows[1]['document_kind']='quality_certificate'
        self.rows[1]['document_number']='202610291'
        item=self.report()['candidates'][1]
        self.assertEqual((item['tag'],item['list_id'],item['type']),('SupportingDocument','3CMP','N003'))
        self.assertFalse(self.report()['customs_selection_confirmed'])
        self.catalog['codes']=[c for c in self.catalog['codes'] if c['code']!='N003']
        self.assertEqual(self.report()['candidates'][1]['status'],'todo')

    def test_export_veterinary_reference_requires_confirmed_purpose_and_classifier(self):
        row=self.rows[1];row.update(document_kind='veterinary_certificate',purpose='export',document_number='LT0414004/EXP26050144')
        self.dated_sources()
        out=self.apply();item=out['document_references']['candidates'][1]
        self.assertEqual((item['tag'],item['type']),('SupportingDocument','C657'))
        self.assertTrue(any(d['value']['type']=='C657' for d in out['document_references']['local_dates']))
        self.assertFalse(out['document_references']['customs_selection_confirmed'])
        self.assertEqual(out['declaration'],apply_to_proposal(out,self.report())['declaration'])
        for purpose in ['unknown','transit','import']:
            row['purpose']=purpose
            self.assertEqual(self.report()['candidates'][1]['status'],'todo')
        row['purpose']='export';self.catalog['codes']=[c for c in self.catalog['codes'] if c['code']!='C657']
        self.assertEqual(self.report()['candidates'][1]['reason'],'document_reference_classifier_unavailable')

    def test_origin_letter_never_becomes_a_generic_origin_certificate_code(self):
        self.rows[1].update(document_kind='origin_certificate',document_number='B/N',confirmed=False)
        self.assertEqual(self.report()['candidates'][1]['reason'],'document_reference_not_confirmed')
        self.assertFalse(any(f['value']=='B/N' for f in self.apply()['document_references']['fields']))

    def test_wrong_classifier_cannot_authorize_invoice(self):
        self.catalog['codes']=[{'list_id':'4CMP','code':'N380','label':'Sąskaita faktūra'}]
        self.assertEqual(self.apply()['document_references']['fields'],[])

    def test_invoice_does_not_apply_to_other_invoice_items(self):
        self.proposal['register_goods'].append({'logical_document_id':UIDS[2]})
        self.assertFalse(any(f['value']=='N380' for f in self.apply()['document_references']['fields']))

    def test_idempotent_proposal_and_original_unchanged(self):
        old=deepcopy(self.proposal);once=self.apply();second=apply_to_proposal(once,self.report())
        self.assertEqual(self.proposal,old);self.assertEqual(once['declaration'],second['declaration'])
        self.assertEqual(second['document_references']['fields'],[])

    def test_MT_contract_preserved(self):
        ss=next(n for n in self.spec['tree']['children'] if n['tag']=='GoodsShipment')
        gs=next(n for n in ss['children'] if n['tag']=='GoodsItem');ds=next(n for n in gs['children'] if n['tag']=='SupportingDocument')
        node=blank(ds)
        for key,value in [('sequenceNumber','1'),('type','9L32'),('referenceNumber','17/07/26-1'),('dateOfValidity','2017-07-26')]:_set_leaf(node,ds,(key,),value)
        ship=next(n for n in self.tree['children'] if n['tag']=='GoodsShipment');goods=next(n for n in ship['children'] if n['tag']=='GoodsItem');goods['children'].append(node)
        out=self.apply();s=next(n for n in out['declaration']['children'] if n['tag']=='GoodsShipment');g=next(n for n in s['children'] if n['tag']=='GoodsItem')
        self.assertIn(node,g['children'])

    def test_unconfirmed_BN_not_transferred(self):
        self.rows[1]['document_number']='B/N'
        self.assertEqual(self.report()['candidates'][1]['reason'],'document_reference_number_or_date_unconfirmed')

    def test_number_never_truncated(self):
        self.rows[1]['document_number']='X'*71
        self.assertEqual(self.report()['candidates'][1]['reason'],'document_reference_number_unrepresentable')

    def test_empty_catalog_reference_placeholder_replaced(self):
        ss=next(n for n in self.spec['tree']['children'] if n['tag']=='GoodsShipment')
        ship=next(n for n in self.tree['children'] if n['tag']=='GoodsShipment')
        ds=next(n for n in ss['children'] if n['tag']=='SupportingDocument')
        ship['children'].append(blank(ds))
        out=self.apply();s=next(n for n in out['declaration']['children'] if n['tag']=='GoodsShipment')
        refs=[n for n in s['children'] if n['tag']=='SupportingDocument']
        self.assertEqual(len(refs),1);self.assertEqual(next(n['text'] for n in refs[0]['children'] if n['tag']=='referenceNumber'),'AVP No.6952713')

    def test_reference_binding_survives_incremental_append_and_reordering(self):
        from app.domain.document_register.reference_binding import bind_report
        self.rows[2].update(document_kind='veterinary_certificate',purpose='export')
        self.dated_sources();out=self.apply();original=deepcopy(out)
        ship=next(n for n in out['declaration']['children'] if n['tag']=='GoodsShipment')
        refs=[n for n in ship['children'] if n['tag']=='SupportingDocument']
        self.assertEqual(len(refs),2)
        indices=[i for i,n in enumerate(ship['children']) if n['tag']=='SupportingDocument']
        ship['children'][indices[0]],ship['children'][indices[1]]=refs[1],refs[0]
        before=deepcopy(out['declaration'])
        bound=bind_report(out['document_references'],out['declaration'])
        invoice=[f for f in bound['fields'] if f['value']=='AVP No.6952713'][0]
        self.assertIn('/SupportingDocument[2]/referenceNumber',invoice['path'])
        self.assertTrue(all(f['reference_binding_state']=='matched' for f in bound['fields']))
        self.assertEqual(out['declaration'],before)
        self.assertEqual(original['document_references'],out['document_references'])
        invoice_date=next(d for d in bound['local_dates'] if d['value']['type']=='N380')
        self.assertTrue(invoice_date['path'].endswith('/SupportingDocument[2]'))
        # A duplicated document identity must not silently pick the first row.
        ship['children'].append(deepcopy(refs[0]))
        ambiguous=bind_report(out['document_references'],out['declaration'])
        self.assertTrue(any(f['reference_binding_state']=='missing_or_ambiguous' for f in ambiguous['fields']))

    def test_reference_binding_never_matches_a_different_code_or_scope(self):
        from app.domain.document_register.reference_binding import bind_report
        out=self.apply();ship=next(n for n in out['declaration']['children'] if n['tag']=='GoodsShipment')
        invoice=next(n for n in ship['children'] if n['tag']=='SupportingDocument')
        next(n for n in invoice['children'] if n['tag']=='type')['text']='C657'
        bound=bind_report(out['document_references'],out['declaration'])
        self.assertTrue(all(f['reference_binding_state']=='missing_or_ambiguous' for f in bound['fields'] if '/SupportingDocument' in f['path']))

if __name__=='__main__':unittest.main()
