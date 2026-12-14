"""Original-backed common shipment fields, never allocation or Apply authority."""
from copy import deepcopy
from uuid import uuid4
from unittest.mock import patch
import unittest
from pydantic import ValidationError
from app.domain.document_register import shipment
from app.domain.document_register.shipment_field_proposals import build_field_proposals,match_field,PROGRAM_REASON
import test_document_shipment as fixtures
from app.domain.document_register import goods,reviews,document_links as links
from test_document_packing_analysis import comma_fixture
from app.domain.document_register.packing_analysis import analyze_packing

INVOICE='11111111-1111-4111-8111-111111111111'
LINE='22222222-2222-4222-8222-222222222222'


def report():
    def field(value,raw):return {'value':value,'evidence':{'document_id':6,'source_sha256':'b'*64,'page':2,'start':0,'end':len(raw),'raw_value':raw}}
    return {'source_current':True,'source_fingerprint':'a'*64,'registry_revision':2,'goods_revision':1,
        'saved_goods':{'source_current':True,'lines':[{'line_id':LINE,'logical_document_id':INVOICE,'currency':'EUR','line_amount':'11000','net_weight':'20000','mass_unit':'kg'}],
            'invoice_totals':[{'logical_document_id':INVOICE,'currency':'EUR','goods_total':'11000'}]},
        'registry_documents':[{'logical_document_id':INVOICE,'confirmed':True,'page_start':2,'page_end':3}],
        'reconciliation':{'original_documents':[{'logical_document_id':INVOICE,'document_kind':'invoice','document_id':6,'source_sha256':'b'*64,
            'fields':{'currency':field('EUR','EUR'),'total_amount':field('11000','11,000.00'),
                'incoterm':field('FCA','FCA'),'net_weight':field('20000','20,000.000'),'mass_unit':field('kg','kg')}}]}}


def selection(candidate,proposals):
    return {k:deepcopy(candidate[k]) for k in ('field','value','logical_document_id','page','reason')} | {
        'automatic_candidate':{'candidate_id':candidate['candidate_id'],'proposal_fingerprint':proposals['proposal_fingerprint']}}


def packing_report():
    r=report();review,doc,layout=comma_fixture(unit='kr')
    r['saved_goods']['revision']=r['goods_revision']
    doc['logical_document_id']='33333333-3333-4333-8333-333333333333'
    analysis=analyze_packing(review,doc,layout)
    proof={'source_fingerprint':r['source_fingerprint'],'registry_revision':r['registry_revision'],
        'goods_revision':0,'link_revision':1,'link_receipt_sha256':'f'*64,'packing_logical_id':doc['logical_document_id'],
        'source_sha256':doc['source_sha256'],'packing_review_fingerprint':analysis['review_fingerprint'],
        'unit':'kg','unit_reviewed':True,'original_page':1}
    line=r['saved_goods']['lines'][0]
    line.update(net_weight='1800',gross_weight='1860.25',packing_allocation=proof,
        packages=[{'package_id':f"pallet:{doc['source_sha256'][:16]}:{row['package_id']}",
            'marks':row['package_id'],'count':1,'type_code':'PX','parent_package_id':None} for row in analysis['rows']])
    r['saved_goods']['report']={'arithmetic_consistent':True,'packing_unit_decisions':[{
        'line_id':line['line_id'],'actor_id':1,'kind':'operator_original_unit_review','unit':'kg','is_ocr_fact':False,
        'source':deepcopy(proof),'printed_totals':deepcopy(analysis['printed_total_observation']),'physical_package_count':2}]}
    r['packing_reviews']=[analysis]
    r['packing_links']={'revision':1,'source_fingerprint':r['source_fingerprint'],'registry_revision':r['registry_revision'],
        'links':[{'packing_logical_id':doc['logical_document_id'],'invoice_logical_id':INVOICE,'receipt_sha256':'f'*64}]}
    r['registry_documents'].append({'logical_document_id':doc['logical_document_id'],'document_kind':'packing_list',
        'confirmed':True,'document_id':doc['document_id'],'page_start':1,'page_end':1})
    return r


def cmr_report():
    from test_cmr_shipment_layout import fixture
    from app.domain.document_register.cmr_shipment_layout import extract
    r=report();review,doc,layout=fixture(plate='OC8747/PN292',confidence=50.44)
    doc['logical_document_id']='44444444-4444-4444-8444-444444444444'
    cmr=extract(review,doc,layout);cmr['invoice_matches']=[{'logical_document_id':INVOICE,'document_number':'AVP No.6953836'}]
    r['cmr_shipment_fields']=[cmr]
    r['registry_documents'].append({'logical_document_id':doc['logical_document_id'],'document_kind':'cmr',
        'document_id':doc['document_id'],'confirmed':True,'page_start':1,'page_end':1})
    return r


class ShipmentFieldProposalTests(unittest.TestCase):
    def test_cmr_place_has_exact_box5_invoice_relation_and_invoice_FCA_authority(self):
        r=cmr_report();p=build_field_proposals(r,1)
        place=next(f for f in p['fields'] if f['field']=='incoterm_place')
        self.assertEqual(place['value'],'Vilnius');self.assertEqual(place['page'],1)
        self.assertEqual(place['logical_document_id'],r['cmr_shipment_fields'][0]['logical_document_id'])
        self.assertFalse(any(f['field']=='vehicle' for f in p['fields']))
        self.assertTrue(match_field(selection(place,p),p,[LINE]))
        r['reconciliation']['original_documents'][0]['fields']['incoterm']['value']='DAP'
        changed=build_field_proposals(r,1)
        self.assertFalse(any(f['field']=='incoterm_place' for f in changed['fields']))
        self.assertFalse(match_field(selection(place,p),changed,[LINE]))

    def test_missing_ambiguous_invoice_relation_or_multiple_CMR_is_not_guessed(self):
        for mutate in [lambda r:r['cmr_shipment_fields'][0].update(invoice_matches=[]),
            lambda r:r['cmr_shipment_fields'].append(deepcopy(r['cmr_shipment_fields'][0]))]:
            r=cmr_report();mutate(r)
            self.assertFalse(any(f['field'] in {'incoterm_place','vehicle'} for f in build_field_proposals(r,1)['fields']))

    def test_packing_totals_require_saved_manual_allocation_and_fresh_original_rows(self):
        r=packing_report();before=deepcopy(r);p=build_field_proposals(r,1)
        self.assertEqual(p['version'],'shipment_field_proposals_v2')
        extra={f['field']:f for f in p['fields'] if f['field'] in {'gross_weight','package_count'}}
        self.assertEqual({k:v['value'] for k,v in extra.items()},{'gross_weight':'1860.25','package_count':'2'})
        self.assertTrue(all(v['logical_document_id']==r['packing_reviews'][0]['logical_document_id'] for v in extra.values()))
        self.assertTrue(all(v['evidence']['document_id']==1 and v['page']==1 for v in extra.values()))
        self.assertEqual(r,before)

    def test_stale_or_partial_packing_never_produces_a_shared_total(self):
        mutations=[lambda r:r['packing_links'].update(revision=2),
            lambda r:r['packing_links']['links'][0].update(receipt_sha256='0'*64),
            lambda r:r['packing_reviews'][0]['rows'][0].update(gross_weight=None),
            lambda r:r['packing_reviews'][0]['printed_total_observation']['fields']['gross_weight'].update(value='1'),
            lambda r:r['saved_goods']['report']['packing_unit_decisions'][0].update(is_ocr_fact=True),
            lambda r:r['saved_goods']['lines'][0]['packages'].pop(),
            lambda r:r['saved_goods'].update(revision=99),
            lambda r:r['saved_goods']['lines'].append({**deepcopy(r['saved_goods']['lines'][0]),'line_id':str(uuid4()),'packing_allocation':None}),
            lambda r:r['saved_goods']['lines'][0].update(gross_weight='1')]
        for mutate in mutations:
            r=packing_report();mutate(r);p=build_field_proposals(r,1)
            with self.subTest(mutate=mutate):
                self.assertFalse(any(f['field'] in {'gross_weight','package_count'} for f in p['fields']))

    def test_packing_candidate_match_changes_with_current_link_and_goods_binding(self):
        r=packing_report();p=build_field_proposals(r,1);candidate=next(f for f in p['fields'] if f['field']=='gross_weight')
        item=selection(candidate,p);self.assertTrue(match_field(item,p,[LINE]))
        r['goods_revision']+=1
        changed=build_field_proposals(r,1)
        self.assertFalse(match_field(item,changed,[LINE]))

    def test_four_direct_fields_provenance_and_no_place_guess(self):
        source=report();before=deepcopy(source);p=build_field_proposals(source,0)
        self.assertEqual({f['field']:f['value'] for f in p['fields']},{'currency':'EUR','total_amount':'11000','incoterm':'FCA','net_weight':'20000'})
        self.assertTrue(all(f['requires_review'] for f in p['fields']));self.assertFalse(p['can_apply'] or p['can_send'])
        self.assertIn('incoterm_place',[t['field'] for t in p['todo']]);self.assertEqual(before,source)
        self.assertEqual(next(f for f in p['fields'] if f['field']=='total_amount')['evidence']['raw_value'],'11,000.00')

    def test_incomplete_item_mass_never_inherits_invoice_total(self):
        for value in (None,'1'):
            r=report();r['saved_goods']['lines'][0]['net_weight']=value;p=build_field_proposals(r,0)
            self.assertNotIn('net_weight',[f['field'] for f in p['fields']])
            self.assertIn('net_weight',[f['field'] for f in p['todo']])

    def test_multiple_invoices_stale_sources_or_totals_are_not_chosen(self):
        r=report();r['saved_goods']['lines'].append({**r['saved_goods']['lines'][0],'line_id':str(uuid4()),'logical_document_id':str(uuid4())})
        self.assertEqual(build_field_proposals(r,0)['fields'],[])
        r=report();r['source_current']=False;self.assertEqual(build_field_proposals(r,0)['fields'],[])
        r=report();r['saved_goods']['invoice_totals'][0]['goods_total']='9000'
        self.assertNotIn('total_amount',[f['field'] for f in build_field_proposals(r,0)['fields']])

    def test_bindings_change_with_source_revision_and_exact_evidence(self):
        r=report();base=build_field_proposals(r,0)
        for change in ('source','registry','goods','evidence'):
            modified=deepcopy(r)
            if change=='source':modified['source_fingerprint']='c'*64
            elif change=='registry':modified['registry_revision']+=1
            elif change=='goods':modified['goods_revision']+=1
            else:modified['reconciliation']['original_documents'][0]['fields']['currency']['evidence']['start']=1
            p=build_field_proposals(modified,0);self.assertNotEqual(base['proposal_fingerprint'],p['proposal_fingerprint'])
            self.assertFalse(match_field(selection(base['fields'][0],base),p,[LINE]))
        self.assertFalse(match_field(selection(base['fields'][0],base),base,[]))

    def test_changed_value_page_reason_or_forged_candidate_rejected(self):
        p=build_field_proposals(report(),0);item=selection(p['fields'][0],p)
        self.assertTrue(match_field(item,p,[LINE]))
        for changes in ({'value':'USD'},{'page':3},{'reason':'Other review'},{'logical_document_id':str(uuid4())}):
            self.assertFalse(match_field({**deepcopy(item),**changes},p,[LINE]))
        bad=deepcopy(item);bad['automatic_candidate']['candidate_id']='f'*64
        self.assertFalse(match_field(bad,p,[LINE]))

    def test_wrong_document_identity_or_unknown_original_mass_unit(self):
        r=report();r['reconciliation']['original_documents'][0]['fields']['currency']['evidence']['source_sha256']='f'*64
        self.assertNotIn('currency',[f['field'] for f in build_field_proposals(r,0)['fields']])
        r=report();del r['reconciliation']['original_documents'][0]['fields']['mass_unit']
        self.assertNotIn('net_weight',[f['field'] for f in build_field_proposals(r,0)['fields']])

    def test_historical_field_shape_does_not_gain_null_binding(self):
        old={'field':'currency','value':'EUR','logical_document_id':INVOICE,'page':2,'reason':'Manual reviewed source'}
        self.assertEqual(shipment.ShipmentField.model_validate(old).model_dump(mode='json'),old)
        p=build_field_proposals(report(),0);new=selection(p['fields'][0],p)
        self.assertEqual(shipment.ShipmentField.model_validate(new).model_dump(mode='json'),new)
        new['automatic_candidate']['verified_by_client']=True
        with self.assertRaises(ValidationError):shipment.ShipmentField.model_validate(new)


class ShipmentProgramBindingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.ShipmentTests();self.helper.setUp();self.addCleanup(self.helper.doCleanups)
    def proposed(self):
        r=report();body=self.helper.payload();identity=self.helper.invoice['logical_id']
        r.update(source_fingerprint=body['expected_source_fingerprint'],registry_revision=body['expected_registry_revision'],goods_revision=body['expected_goods_revision'])
        r['saved_goods']['lines'][0].update(line_id=body['line_ids'][0],logical_document_id=identity,net_weight='2.5')
        r['saved_goods']['invoice_totals'][0].update(logical_document_id=identity,goods_total='0.3')
        r['registry_documents'][0]['logical_document_id']=identity
        r['reconciliation']['original_documents'][0]['logical_document_id']=identity
        return build_field_proposals(r,0),body
    def test_apply_rechecks_current_program_binding_and_receipt_replays(self):
        p,body=self.proposed();body['fields']=[selection(next(f for f in p['fields'] if f['field']=='currency'),p)]
        with patch.object(shipment,'_field_proposals',return_value=p) as fresh:
            result=shipment.apply_shipment(1,1,body);self.assertEqual(fresh.call_count,1)
        self.assertTrue(result['current']);self.assertNotIn('automatic_candidate',result['applied']['fields']['currency'])
        with patch.object(shipment,'_field_proposals',side_effect=AssertionError('historical replay must not rebuild authority')):
            replay=shipment.apply_shipment(1,1,body)
        self.assertTrue(replay['replayed']);self.assertEqual(replay['operation_receipt'],result['operation_receipt'])
    def test_tampered_binding_blocks_before_any_shipment_write(self):
        p,body=self.proposed();body['fields']=[selection(next(f for f in p['fields'] if f['field']=='currency'),p)]
        body['fields'][0]['automatic_candidate']['proposal_fingerprint']='f'*64
        before=self.helper.snapshot()
        with patch.object(shipment,'_field_proposals',return_value=p),self.assertRaisesRegex(Exception,'program_candidate_changed'):
            shipment.apply_shipment(1,1,body)
        self.assertEqual(before,self.helper.snapshot())


class ShipmentPackingBindingIntegrationTests(unittest.TestCase):
    def setUp(self):
        from test_document_packing_unit_review import PackingUnitReviewTests
        from test_document_links import link_payload
        self.base=PackingUnitReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        applied=reviews.apply_review(1,1,self.base.helper.apply_payload(self.base.registry))
        self.link=links.record_link(1,1,link_payload(applied,revision=1))
        body=self.base.payload();body['expected_registry_revision']=applied['revision']
        body['lines'][0]['packing_allocation'].update(registry_revision=applied['revision'],
            link_revision=self.link['revision'],link_receipt_sha256=self.link['links'][0]['receipt_sha256'])
        self.saved=goods.save_goods(1,1,body)
        self.view=shipment.inspect_shipment(1,1)

    def payload(self):
        p=self.view['field_proposals']
        return {'request_id':str(uuid4()),'expected_revision':0,'expected_registry_revision':self.view['registry_revision'],
            'expected_goods_revision':self.view['goods_revision'],'expected_source_fingerprint':self.view['source_fingerprint'],
            'line_ids':[line['line_id'] for line in self.saved['lines']],
            'fields':[selection(f,p) for f in p['fields'] if f['field'] in {'gross_weight','package_count'}],
            'reviewed':True,'reason':'Synthetic current packing totals reviewed'}

    def test_real_private_pg_candidates_apply_and_replay_without_new_goods(self):
        body=self.payload();self.assertEqual(len(body['fields']),2)
        before=self.base.snapshot();saved=shipment.apply_shipment(1,1,body)
        self.assertEqual(saved['applied']['fields']['gross_weight']['value'],'1860.25')
        self.assertEqual(saved['applied']['fields']['package_count']['value'],2)
        self.assertEqual(before[1:3],self.base.snapshot()[1:3])
        after=self.base.snapshot();replay=shipment.apply_shipment(1,1,body)
        self.assertEqual(replay['operation_receipt'],saved['operation_receipt']);self.assertEqual(after,self.base.snapshot())

    def test_link_revocation_after_view_rejects_old_program_candidates(self):
        from test_document_links import link_payload
        reg=self.base.registry
        reg={**reg,'revision':self.view['registry_revision']}
        links.record_link(1,1,link_payload(reg,revision=self.link['revision'],action='revoke'))
        before=self.base.snapshot()
        with self.assertRaisesRegex(Exception,'program_candidate_changed'):
            shipment.apply_shipment(1,1,self.payload())
        self.assertEqual(before,self.base.snapshot())


if __name__=='__main__':unittest.main()
