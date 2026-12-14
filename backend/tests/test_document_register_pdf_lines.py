import unittest
from app.domain.document_register.pdf_lines import extract_invoice_table_candidates


def review(bodies):
    text='\n'.join(bodies);pages=[];offset=0
    for index,body in enumerate(bodies,1):
        pages.append({'page':index,'start':offset,'end':offset+len(body),'method':'tesseract_local','uncertain':True,'text_available':bool(body.strip())});offset+=len(body)+1
    return text,pages


class PdfTableCandidateTests(unittest.TestCase):
    def parse(self,bodies,start=1,end=None):
        text,pages=review(bodies)
        return text,extract_invoice_table_candidates(text,pages,document_id=1,logical_document_id='synthetic-invoice',page_start=start,page_end=end or len(pages))
    def test_exact_unicode_columns_and_no_total_duplication(self):
        text,result=self.parse(['Description  Qty  Amount  Currency\n😀 Gloves  3  0.30  USD\nTotal  3  0.30  USD'])
        self.assertEqual(len(result['candidates']),1)
        for field in result['candidates'][0]['fields']:
            source=field['source'];self.assertEqual(text[source['start']:source['end']],source['raw_value'])
        self.assertFalse(result['complete'] or result['eligible_for_mapping'])
    def test_only_confirmed_invoice_segment_pages_and_headers(self):
        _,result=self.parse(['Description  Qty  Amount\nWrong CMR goods  1  99', 'Description  Qty  Amount\nInvoice goods  2  10', 'Description  Qty  Amount\nWrong packing  3  88'],2,2)
        self.assertEqual(result['candidates'][0]['fields'][0]['raw_value'],'Invoice goods')
        self.assertEqual(len(result['candidates']),1)
    def test_single_space_layout_is_not_guessed_and_comma_is_not_normalized(self):
        _,result=self.parse(['Description Qty Amount\nGloves 3 1,200'])
        self.assertEqual(result['candidates'],[])
        _,result=self.parse(['Description\tQty\tAmount\nGloves\t3\t1,200'])
        self.assertIsNone(result['candidates'][0]['fields'][-1]['normalized_value'])
    def test_headers_must_repeat_on_next_page_and_structure_failure_visible(self):
        _,result=self.parse(['Description  Qty  Amount\nGloves  3  0.30\nBroken row  2','Gloves  5  0.50'])
        self.assertEqual(len(result['candidates']),1)
        self.assertIn('pdf_table_row_structure_uncertain',result['warnings'])
    def test_duplicate_columns_rejected(self):
        _,result=self.parse(['Description  Amount  Amount\nGloves  3  0.30'])
        self.assertEqual(result['candidates'],[])
        self.assertIn('pdf_table_duplicate_headers',result['warnings'])


if __name__=='__main__':unittest.main()
