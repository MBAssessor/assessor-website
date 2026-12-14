"""Explicit source association in isolated Goods Save, never real draft writes."""
from copy import deepcopy
from uuid import uuid4
import unittest
from concurrent.futures import ThreadPoolExecutor
from pydantic import ValidationError
from sqlalchemy import select,text,event
import test_document_register_reviews as review_fixtures
import test_attachment_packages as files
import test_document_layout_facts as layouts
import test_document_packing_unit_review as packing_fixtures
from app.models import DraftDocument,OrderDraft
from app.models.document_ingest import DocumentIngest
from app.domain.document_register import goods,preview,reviews
from app.domain.document_register.document_fact_allocation import factual_enrichment_only


def association(candidate,state,line):
    e=candidate['evidence']
    return {'version':1,'field':candidate['field'],'value':candidate['value'],'candidate_id':candidate['candidate_id'],
        'source_fingerprint':state['source_fingerprint'],'registry_revision':state['registry_revision'],'goods_revision':state['revision'],
        'source_logical_id':candidate['source_logical_id'],'source_sha256':e['source_sha256'],
        **{k:e[k] for k in ('document_id','page','start','end','raw_value')},'role':candidate['role'],
        'target_line_id':line['line_id'],'invoice_logical_id':line['logical_document_id'],
        'relationship_reviewed':True,'reason':'Operator associated this source fact to the selected invoice item',
        'classification_verified':False}


class FactAllocationTests(unittest.TestCase):
    def setUp(self):
        self.helper=review_fixtures.DocumentRegisterReviewTests();self.helper.setUp();self.addCleanup(self.helper.doCleanups)
        self.fx=self.helper.fixture
        for ident,args in [(2,layouts.cmr()),(3,layouts.vet())]:
            self.fx.add_document(ident,files.pdf_bytes());review,_,layout=args
            with self.fx.sessions() as db:
                doc=db.get(DraftDocument,ident);job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==ident))
                review.update(version=1,source_sha256=doc.sha256,complete=True,requires_review=True)
                for page in review['pages']:page.update(mean_confidence=95,minimum_confidence=95)
                layout['source_sha256']=doc.sha256
                job.extraction={'text':'','review':deepcopy(review),'method':'tesseract_local','layout_v1':layout}
                doc.extracted_fields={'_source':{'ingest_id':job.id,'sha256':doc.sha256,'review':deepcopy(review)}};db.commit()
        payload=self.helper.payload();source=preview.inspect_register(1,1)
        payload['expected_source_fingerprint']=source['source_fingerprint']
        for ident,kind in [(2,'cmr'),(3,'veterinary_certificate')]:
            payload['documents'].append({'logical_id':str(uuid4()),'document_id':ident,'page_start':1,'page_end':1,
                'document_kind':kind,'purpose':'unknown','document_number':None,'issue_date':None,'issuer':None,
                'confirmed':True,'field_provenance':{},'manual_reason':'Synthetic source document explicitly reviewed'})
        self.registry=self.helper.save(payload)
        self.invoice=next(d for d in self.registry['documents'] if d['document_kind']=='invoice')
        self.initial={'request_id':str(uuid4()),'expected_revision':0,'expected_registry_revision':self.registry['revision'],
            'expected_source_fingerprint':self.registry['source_fingerprint'],'reviewed':True,'reason':'Synthetic saved invoice goods',
            'lines':[{'line_id':str(uuid4()),'logical_document_id':self.invoice['logical_id'],'description':'Synthetic goods',
                'line_amount':'10','currency':'EUR','quantity':'10','unit':'kg','net_weight':'2','mass_unit':'kg',
                'manual_reason':'Synthetic invoice values manually reviewed'}],
            'invoice_totals':[{'logical_document_id':self.invoice['logical_id'],'currency':'EUR','goods_total':'10','manual_reason':'Synthetic original total reviewed'}], 'groups':[]}
        self.saved=goods.save_goods(1,1,self.initial)

    def payload(self):
        state=goods.inspect_goods(1,1);body=deepcopy(self.initial)
        body.update(request_id=str(uuid4()),expected_revision=state['revision']);body['lines']=deepcopy(state['lines'])
        row=body['lines'][0];row['document_fact_allocations']=[]
        for candidate in state['document_fact_proposals']['candidates']:
            row[candidate['field']]=candidate['value']
            row['field_provenance'][candidate['field']]={k:candidate['evidence'][k] for k in ('document_id','page','start','end','raw_value')}
            row['document_fact_allocations'].append(association(candidate,state,row))
        self.assertEqual(len(row['document_fact_allocations']),2)
        return body

    def test_normal_save_retains_source_history_legal_pending_and_replay(self):
        before=self.helper.helper.snapshot();body=self.payload();saved=goods.save_goods(1,1,body)
        self.assertEqual(saved['revision'],2);self.assertEqual(saved['lines'][0]['origin'],'LT')
        self.assertEqual(saved['lines'][0]['hs_code'],'02071470')
        self.assertFalse(saved['report']['legal_classification_verified']);self.assertFalse(saved['can_apply'] or saved['ready_for_submission'])
        self.assertEqual(len(saved['report']['document_fact_decisions']),2)
        self.assertEqual(before[1:3],self.helper.helper.snapshot()[1:3])
        replay=goods.save_goods(1,1,body);self.assertEqual(replay['operation_receipt'],saved['operation_receipt'])
        later=deepcopy(body);later.update(request_id=str(uuid4()),expected_revision=2)
        retained=goods.save_goods(1,1,later)
        self.assertEqual(retained['report']['document_fact_decisions'],saved['report']['document_fact_decisions'])

    def test_changed_binding_role_citation_target_and_value_rejected_without_write(self):
        base=self.payload();before=self.helper.helper.snapshot()
        changes=[('source_sha256','f'*64),('source_fingerprint','f'*64),('registry_revision',99),('goods_revision',99),
                 ('candidate_id','f'*64),('target_line_id',str(uuid4())),('invoice_logical_id',str(uuid4())),('raw_value','FORGED'),
                 ('page',99),('start',0),('end',9999),
                 ('role','veterinary_section1.5_country_of_origin' if base['lines'][0]['document_fact_allocations'][0]['field']=='hs_code' else 'cmr_box10_printed_statistical_code')]
        for key,value in changes:
            bad=deepcopy(base);bad['lines'][0]['document_fact_allocations'][0][key]=value
            with self.subTest(key=key),self.assertRaises(Exception):goods.save_goods(1,1,bad)
            self.assertEqual(before,self.helper.helper.snapshot())
        bad=deepcopy(base);bad['lines'][0]['origin']='UZ'
        with self.assertRaises(Exception):goods.save_goods(1,1,bad)
        for field,value in [('description','Another item'),('quantity','987'),('line_amount','789')]:
            bad=deepcopy(base);bad['lines'][0][field]=value
            with self.subTest(item_identity=field),self.assertRaises(Exception):goods.save_goods(1,1,bad)
        bad=deepcopy(base);bad['lines'][0]['document_fact_allocations'][0]['classification_verified']=True
        with self.assertRaises(ValidationError):goods.save_goods(1,1,bad)

    def test_existing_value_never_overwritten_and_item_identity_change_revokes_carry(self):
        saved=goods.save_goods(1,1,self.payload());later=deepcopy(self.initial)
        later.update(request_id=str(uuid4()),expected_revision=2);later['lines']=deepcopy(saved['lines'])
        for field,value in [('description','Different goods'),('quantity','11'),('logical_document_id',str(uuid4())),('origin','UZ')]:
            bad=deepcopy(later);bad['lines'][0][field]=value
            with self.subTest(field=field),self.assertRaises(Exception):goods.save_goods(1,1,bad)

    def test_old_dto_has_no_new_null_and_no_single_item_association_default(self):
        old=goods.GoodsSaveIn.model_validate(self.initial).model_dump(mode='json')
        self.assertNotIn('document_fact_allocations',old['lines'][0])
        state=goods.inspect_goods(1,1)
        self.assertTrue(state['document_fact_proposals']['candidates'])
        self.assertIsNone(state['lines'][0]['origin']);self.assertIsNone(state['lines'][0]['hs_code'])

    def test_read_only_pg_report_with_saved_gross_evidence_has_no_for_update(self):
        if self.fx.engine.dialect.name!='postgresql':self.skipTest('Private PG13 read-only assertion')
        # Add a real invoice citation for the existing manual gross value.
        body=deepcopy(self.initial);body.update(request_id=str(uuid4()),expected_revision=1)
        body['lines'][0].update(gross_weight='3',field_provenance={'gross_weight':{'document_id':1,'page':2,'start':58,'end':59,'raw_value':'x'}})
        # Select an actual one-character source, not fabricated text.
        with self.fx.sessions() as db:
            doc=db.get(DraftDocument,1);r=doc.extracted_fields['_source']['review'];p=r['pages'][1]
            a=p['start'];body['lines'][0]['field_provenance']['gross_weight'].update(start=a,end=a+1,raw_value=r['text'][a:a+1])
        saved=goods.save_goods(1,1,body)
        with self.fx.sessions() as db:
            db.execute(text('SET TRANSACTION READ ONLY'))
            draft,docs,client=goods.packages._context(db,1,1,lock=False)
            source=preview.inspect_register_in_session(db,draft_id=1,actor_user_id=1,lock_context=False)
            goods._report(db,draft,docs,client,source,goods._ledger(draft,client)['entries'][-1]['request'],lock_sources=False)
            # Keep the GET transaction open: an unrelated normal Save must not
            # wait for any source row lock acquired by this report.
            follow=deepcopy(body);follow.update(request_id=str(uuid4()),expected_revision=2)
            follow['lines']=deepcopy(saved['lines'])
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(goods.save_goods,1,1,follow)
                try:
                    self.assertEqual(future.result(timeout=12)['revision'],3)
                finally:
                    db.rollback()
            db.rollback()


class PackingFactCarryTests(unittest.TestCase):
    def setUp(self):
        self.helper=packing_fixtures.PackingUnitReviewTests();self.helper.setUp();self.addCleanup(self.helper.doCleanups)
    def test_origin_code_enrichment_carries_only_same_complete_item_context(self):
        saved=goods.save_goods(1,1,self.helper.payload());body=self.helper.payload()
        body.update(request_id=str(uuid4()),expected_revision=2);body['lines']=deepcopy(saved['lines'])
        body['lines'][0].update(origin='LT',hs_code='02071470')
        self.assertEqual(goods.save_goods(1,1,body)['revision'],3)
    def test_description_quantity_invoice_physical_or_source_context_changes_fail(self):
        saved=goods.save_goods(1,1,self.helper.payload());body=self.helper.payload()
        body.update(request_id=str(uuid4()),expected_revision=2);body['lines']=deepcopy(saved['lines'])
        for field,value in [('description','Different item'),('quantity','11'),('logical_document_id',str(uuid4())),('gross_weight','9999')]:
            bad=deepcopy(body);bad['lines'][0][field]=value
            with self.subTest(field=field),self.assertRaises(Exception):goods.save_goods(1,1,bad)
        for key,value in [('source_fingerprint','f'*64),('link_revision',99)]:
            bad=deepcopy(body);bad['lines'][0]['packing_allocation'][key]=value
            with self.subTest(key=key),self.assertRaises(Exception):goods.save_goods(1,1,bad)


if __name__=='__main__':unittest.main()
