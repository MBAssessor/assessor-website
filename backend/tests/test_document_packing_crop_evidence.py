from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import json, subprocess
from test_document_packing_analysis import fixture
from app.domain.document_register.packing_analysis import analyze_packing
from app.domain.document_register.reconciliation_layout import select_layout, needs_packing_crops, unallocated_crop_segments
from app.domain.drafts.text_extract import recheck_clean_layout


def supplemented():
    review, doc, layout = fixture(units='kr')
    checks = []
    size = layout['page_sizes'][0]
    for word in layout['words']:
        if word['top'] == 180 and word['text'] == '1800': word['confidence'] = 55
        if word['top'] == 180 and word['text'] in {'1800','kr'}:
            text = word['text'] if word['text'].isdigit() else 'кг'
            checks.append({'page':1,'start':word['start'],'end':word['end'],
                'rect':[max(0,word['left']-3),max(0,word['top']-3),min(size['width'],word['left']+word['width']+3),min(size['height'],word['top']+word['height']+3)],
                'rotation':0,'scale':3,'border':15,'language':'rus','kind':'number' if text.isdigit() else 'unit','crop_sha256':'c'*64,
                'reads':[{'psm':p,'text':text,'minimum_confidence':75,'mean_confidence':80} for p in (7,8)]})
    layout['crop_checks'] = checks
    return review, doc, layout


class PackingCropEvidenceTests(TestCase):
    def test_footer_corroboration_preserves_primary_and_solves_only_explicit_totals(self):
        review, doc, layout = supplemented(); before=deepcopy((review,layout))
        old={k:v for k,v in layout.items() if k!='crop_checks'}
        self.assertFalse(analyze_packing(review,doc,old)['ready_for_operator_assignment'])
        result=analyze_packing(review,doc,layout)
        self.assertTrue(result['ready_for_operator_assignment']);self.assertEqual(result['issues'],[])
        self.assertEqual(result['totals']['net_weight']['printed']['value'],'1800')
        self.assertEqual(result['totals']['gross_weight']['printed']['value'],'1860')
        self.assertEqual(result['totals']['mass_unit'],'kg')
        self.assertEqual(result['totals']['net_weight']['printed']['unit_evidence']['raw_value'],'kr')
        self.assertEqual((review,layout),before)

    def test_bad_secondary_read_and_missing_unit_do_not_pass(self):
        for text,confidence in [('KT',95),('кг',69.999)]:
            review,doc,layout=supplemented()
            check=next(c for c in layout['crop_checks'] if c['kind']=='unit')
            check['reads'][0].update(text=text,minimum_confidence=confidence)
            with self.assertRaises(ValueError):analyze_packing(review,doc,layout)
        review,doc,layout=supplemented();layout['crop_checks']=[c for c in layout['crop_checks'] if c['kind']=='number']
        self.assertFalse(analyze_packing(review,doc,layout)['ready_for_operator_assignment'])

    def test_secondary_checks_cannot_hide_low_confidence_physical_row(self):
        review,doc,layout=supplemented()
        next(w for w in layout['words'] if w['top']==80 and w['text']=='900')['confidence']=55
        result=analyze_packing(review,doc,layout)
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertTrue(any(i['code']=='packing_cell_low_confidence_net_weight' for i in result['issues']))

    def test_valid_secondary_layout_wins_over_old_cache_and_durable_order(self):
        review,doc,new=supplemented();old={k:v for k,v in new.items() if k!='crop_checks'}
        self.assertEqual(select_layout(review,doc['source_sha256'],old,new),new)
        self.assertEqual(select_layout(review,doc['source_sha256'],new,old),new)
        invalid=deepcopy(new);invalid['source_sha256']='f'*64
        self.assertEqual(select_layout(review,doc['source_sha256'],invalid,old),old)
        segment={**doc,'logical_id':doc['logical_document_id'],'confirmed':True}
        self.assertTrue(needs_packing_crops(review,old,[segment]))
        self.assertFalse(needs_packing_crops(review,new,[segment]))
        empty=deepcopy(new);empty['crop_checks']=[]
        self.assertFalse(needs_packing_crops(review,empty,[segment]))

    def test_accepted_manual_allocation_is_not_automatically_invalidated(self):
        review,doc,layout=supplemented();segment={'logical_id':doc['logical_document_id']}
        proof={'packing_logical_id':segment['logical_id'],'source_sha256':doc['source_sha256']}
        ledger={'entries':[{'request':{'lines':[{'packing_allocation':proof}]}}]}
        with patch('app.domain.document_register.goods._ledger',return_value=ledger):
            self.assertEqual(unallocated_crop_segments(object(),1,doc['source_sha256'],[segment]),[])
            self.assertEqual(unallocated_crop_segments(object(),1,'f'*64,[segment]),[segment])

    def test_adapter_rejects_wrong_source_and_changed_primary_receipt(self):
        review,doc,layout=supplemented();data=b'%PDF-test-only';digest=sha256(data).hexdigest()
        review['source_sha256']=layout['source_sha256']=digest
        changed=deepcopy(layout);changed['words'][0]['confidence']=80
        response={'method':'exact_layout_crop_checks','layout_v1':changed}
        with patch('app.domain.drafts.text_extract.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(response).encode())):
            with self.assertRaisesRegex(ValueError,'primary_changed'):recheck_clean_layout(data,review,layout)
        with self.assertRaises(ValueError):recheck_clean_layout(b'%PDF-other',review,layout)

    def test_adapter_bounds_timeout_and_bad_payload(self):
        review,doc,layout=supplemented();data=b'%PDF-test-only';digest=sha256(data).hexdigest()
        review['source_sha256']=layout['source_sha256']=digest
        with patch('app.domain.drafts.text_extract.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',60)):
            with self.assertRaises(TimeoutError):recheck_clean_layout(data,review,layout)
        with patch('app.domain.drafts.text_extract.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=b'[]')):
            with self.assertRaises(ValueError):recheck_clean_layout(data,review,layout)
