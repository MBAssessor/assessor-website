"""Synthetic continued-invoice/reference boundaries; original offsets retained."""
from copy import deepcopy
import unittest

from app.domain.document_register.candidates import analyze_review
from test_document_register_heading_regions import bundle


def first(number='ZX No.000731'):
    return f'INVOICE {number}\nDate: 2031.02.18\nCurrency: EUR\nTotal Amount: 12.00\n'


def continued(number='ZX No.000731', mark='Continue from page 1', own_quality=''):
    return ('Shipping information\n' + 'x'*450 + '\n' + mark + '\nQuality certificate No.Q-701\n'
            + own_quality + 'Other item rows\n' + 'y'*400 + f'\nINVOICE {number}\nItem 2\n')


class InvoiceContinuationTests(unittest.TestCase):
    def test_adjacent_same_explicit_invoice_number_continues_without_duplicated_financial_totals(self):
        text,pages=bundle('CMR\nNo: ROAD1',first(),continued(),'CERTIFICATE OF ORIGIN',
                         'Date: 2031.02.18\nQUALITY CERTIFICATE\nNo: Q-701\nWe certify that quality requirements are met.')
        saved=deepcopy((text,pages))
        result=analyze_review(text,pages)
        self.assertEqual([(d['document_kind'],d['page_start'],d['page_end']) for d in result['documents']],
                         [('cmr',1,1),('invoice',2,3),('origin_certificate',4,4),('quality_certificate',5,5)])
        invoice=result['documents'][1]
        self.assertEqual({'ZX No.000731'},{f['normalized_value'] for f in invoice['field_candidates'] if f['field_name']=='document_number'})
        self.assertNotIn('Q-701',[f['raw_value'] for f in invoice['field_candidates']])
        self.assertIn('continuation_requires_review',invoice['uncertainties'])
        self.assertTrue(any(e['page']==3 and 'Continue from page 1' in e['raw_value'] for e in invoice['kind_evidence']))
        for evidence in invoice['kind_evidence']+invoice['field_candidates']:
            self.assertEqual(text[evidence['start']:evidence['end']],evidence['raw_value'])
        self.assertEqual((text,pages),saved)

    def test_wrong_or_missing_number_mark_and_page_gap_do_not_merge(self):
        for second in [continued('ZX No.000732'),continued(number=''),continued(mark='Item continuation unclear'),
                       continued(mark='Continue from page 2'),continued()+'INVOICE ZX No.000732\n']:
            with self.subTest(second=second[-60:]):
                result=analyze_review(*bundle(first(),second))
                self.assertEqual(result['documents'][0]['page_end'],1)
        result=analyze_review(*bundle(first(),'Unidentified intermediate page',continued()))
        self.assertEqual(result['documents'][0]['page_end'],1)

    def test_own_quality_form_beside_same_invoice_header_remains_unmerged(self):
        for quality in ['We certify that the quality requirements are met.\n',
                        'Date: 2031.02.17\n', 'QUALITY CERTIFICATE\nNo: Q-702\n',
                        'z'*950+'\nQUALITY CERTIFICATE\nNo: Q-702\n']:
            result=analyze_review(*bundle(first(),continued(own_quality=quality)))
            self.assertEqual(result['documents'][0]['page_end'],1)

    def test_same_number_without_explicit_continue_mark_is_not_merged(self):
        result=analyze_review(*bundle(first(),first()))
        self.assertEqual([(d['page_start'],d['page_end']) for d in result['documents']],[(1,1),(2,2)])

    def test_ocr_date_before_reordered_21_and_24_markers_does_not_guess_issue_date(self):
        result=analyze_review(*bundle('CMR\n4 Loading place and date\n2031.02.17\n'
            'Unknown OCR column Date 2031 02 18\n\n24\n\n21\nUnreadable text'))
        self.assertEqual([f for f in result['documents'][0]['field_candidates'] if f['field_name']=='issue_date'],[])


if __name__=='__main__':unittest.main()
