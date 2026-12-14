"""Anonymous synthetic OCR-order fixtures; no DB, original PDFs or private data."""
from copy import deepcopy
import unittest

from app.domain.document_register.candidates import ANALYZER_VERSION, analyze_review


def bundle(*bodies):
    text = '\n'.join(bodies); offset = 0; pages = []
    for number, body in enumerate(bodies, 1):
        pages.append({'page': number, 'start': offset, 'end': offset + len(body),
            'method': 'tesseract_local', 'uncertain': True, 'text_available': bool(body.strip())})
        offset += len(body) + 1
    return text, pages


def invoice(prefix=1050, *, date=True, total=True, currency=True):
    # OCR can place address/reference columns before the actual own title.
    context = 'Shipping information\n' + 'x' * prefix + '\nQuality certificate No. Q-701\n'
    own = 'INVOICE ZX No.000731\n'
    if date:own += 'Date: 2031.02.18\n'
    own += 'Latest payment date: 2031.03.21\n'
    if currency:own += 'Currency: EUR\n'
    own += 'Seller: Fictional supplier\nConsignee: Fictional customer\n'
    if total:own += 'Total Amount,EUR 1,234.50\n'
    return context + own


class DocumentRegisterHeadingRegionTests(unittest.TestCase):
    def document(self, body):
        result = analyze_review(*bundle(body))
        self.assertEqual(len(result['documents']), 1, result)
        return result['documents'][0]

    def test_shifted_own_invoice_is_found_beyond_legacy_heading_region(self):
        body = invoice(950)
        self.assertGreater(body.index('INVOICE ZX'), 800)
        doc = self.document(body)
        self.assertEqual(doc['document_kind'], 'invoice')
        self.assertEqual(doc['status'], 'proposed')
        self.assertEqual([field['raw_value'] for field in doc['field_candidates'] if field['field_name'] == 'document_number'], ['ZX No.000731'])
        self.assertEqual([field['normalized_value'] for field in doc['field_candidates'] if field['field_name'] == 'issue_date'], ['2031-02-18'])

    def test_early_numbered_quality_reference_does_not_replace_financially_supported_own_invoice(self):
        body = 'Quality certificate No. Q-701\n' + invoice(1050)
        doc = self.document(body)
        self.assertEqual(doc['document_kind'], 'invoice')
        self.assertNotIn('Q-701', [field['raw_value'] for field in doc['field_candidates']])

    def test_late_own_number_and_date_follow_accepted_header_not_old_2000_char_window(self):
        body = 'Issue date: 2030-12-19\n' + invoice(2400)
        doc = self.document(body)
        self.assertEqual(doc['document_kind'], 'invoice')
        self.assertEqual({field['normalized_value'] for field in doc['field_candidates'] if field['field_name'] == 'issue_date'}, {'2031-02-18'})
        self.assertEqual({field['raw_value'] for field in doc['field_candidates'] if field['field_name'] == 'document_number'}, {'ZX No.000731'})

    def test_one_financial_signal_does_not_promote_late_invoice_title(self):
        for body in [invoice(total=False), invoice(currency=False)]:
            with self.subTest(body=body[-100:]):
                result = analyze_review(*bundle(body))
                self.assertFalse(any(doc['document_kind'] == 'invoice' for doc in result['documents']))

    def test_currency_and_commercial_table_are_independent_signals(self):
        body = invoice(total=False) + 'Item  Quantity  Price  Amount\nSYN-1  2  3.00  6.00'
        self.assertEqual(self.document(body)['document_kind'], 'invoice')

    def test_own_title_search_is_bounded(self):
        result = analyze_review(*bundle(invoice(6500)))
        self.assertFalse(any(doc['document_kind'] == 'invoice' for doc in result['documents']))

    def test_quality_page_dated_inline_invoice_reference_stays_quality(self):
        body = ('Form SYN-Q\nDate: 2031.02.18\nQuality certificate No: Q-701\n'
                'We certify that this synthetic batch meets the stated quality requirements.\n'
                '2031.02.18 Invoice zx000731\nProtein content: 10\n')
        doc = self.document(body)
        self.assertEqual(doc['document_kind'], 'quality_certificate')
        self.assertFalse(any('zx000731' in field['raw_value'].lower() for field in doc['field_candidates']))

    def test_standalone_quality_header_remains_ambiguous_beside_true_invoice(self):
        result = analyze_review(*bundle('QUALITY CERTIFICATE\nNo: Q-701\n' + invoice(1050)))
        self.assertEqual(result['documents'], [])
        self.assertEqual(result['unassigned_pages'][0]['reason'], 'conflicting_headings')

    def test_numbered_quality_with_own_date_or_independent_prose_is_not_downgraded_to_reference(self):
        for own in ['Date: 2031.02.17\nQuality certificate No. Q-701\n',
                    'Quality certificate No. Q-701\nWe certify that this batch meets quality specifications.\n']:
            with self.subTest(own=own):
                result = analyze_review(*bundle(own + invoice(1000)))
                self.assertEqual(result['documents'], [])
                self.assertEqual(result['unassigned_pages'][0]['reason'], 'conflicting_headings')

    def test_two_different_own_invoice_numbers_in_one_page_remain_ambiguous(self):
        result = analyze_review(*bundle('INVOICE ZX No.000730\n' + invoice(1050)))
        self.assertEqual(result['documents'], [])
        self.assertEqual(result['unassigned_pages'][0]['reason'], 'conflicting_headings')

    def test_cmr_invoice_number_field_is_not_an_invoice_document_heading(self):
        for ref in ['Invoice No.: ZX000731', 'Invoice No.000731', 'Invoice Number: ZX000731']:
            doc = self.document('CMR\n' + ref + '\nLoading place: Synthetic town')
            self.assertEqual(doc['document_kind'], 'cmr')
            self.assertEqual(doc['field_candidates'], [])

    def test_payment_date_is_not_selected_without_an_own_invoice_date(self):
        doc = self.document(invoice(date=False))
        self.assertEqual(doc['document_kind'], 'invoice')
        self.assertEqual([field for field in doc['field_candidates'] if field['field_name'] == 'issue_date'], [])

    def test_far_date_after_table_does_not_extend_the_own_header_region(self):
        doc = self.document(invoice(date=False) + 'Item description\n' + 'z' * 700 + '\nDate: 2031.02.19')
        self.assertEqual([field for field in doc['field_candidates'] if field['field_name'] == 'issue_date'], [])

    def test_ambiguous_own_date_order_stays_unknown(self):
        doc = self.document(invoice().replace('Date: 2031.02.18', 'Date: 03/04/2031'))
        fields = [field for field in doc['field_candidates'] if field['field_name'] == 'issue_date']
        self.assertEqual(len(fields), 1); self.assertIsNone(fields[0]['normalized_value'])
        self.assertIn('ambiguous_date_order', fields[0]['uncertainties'])

    def test_unicode_global_offsets_refer_to_unchanged_original_text(self):
        text, pages = bundle('😀 Synthetic unassigned cover', invoice(2300))
        before = deepcopy((text, pages))
        result = analyze_review(text, pages)
        self.assertEqual(len(result['documents']), 1)
        doc = result['documents'][0]
        for evidence in doc['kind_evidence'] + doc['field_candidates']:
            self.assertEqual(evidence['page'], 2)
            self.assertEqual(text[evidence['start']:evidence['end']], evidence['raw_value'])
        self.assertEqual((text, pages), before)

    def test_windows_line_endings_preserve_offsets_and_classification(self):
        text, pages = bundle(invoice(1050).replace('\n', '\r\n'))
        doc = analyze_review(text, pages)['documents'][0]
        self.assertEqual(doc['document_kind'], 'invoice')
        for field in doc['field_candidates']:
            self.assertEqual(text[field['start']:field['end']], field['raw_value'])

    def test_headerless_next_page_is_not_automatically_attached(self):
        result = analyze_review(*bundle(invoice(), 'Item details without a document title or page counter'))
        self.assertEqual(result['documents'][0]['page_end'], 1)
        self.assertEqual(result['unassigned_pages'], [{'page': 2, 'reason': 'document_kind_unknown'}])

    def test_analyzer_only_returns_proposals_and_cannot_overwrite_saved_human_input(self):
        text, pages = bundle(invoice())
        saved = {'source_fingerprint': 'a' * 64, 'revision': 3, 'confirmed': True,
                 'document_kind': 'quality_certificate', 'document_number': 'SYN-OLD-7'}
        before = deepcopy((text, pages, saved))
        result = analyze_review(text, pages)
        self.assertEqual(ANALYZER_VERSION, 'label_rules_v11')
        self.assertEqual(result['analyzer_version'], ANALYZER_VERSION)
        self.assertEqual(result['documents'][0]['document_kind'], 'invoice')
        self.assertEqual(result['documents'][0]['status'], 'proposed')
        self.assertTrue(all(field['method'] == ANALYZER_VERSION for field in result['documents'][0]['field_candidates']))
        self.assertEqual((text, pages, saved), before)


if __name__ == '__main__':unittest.main()
