"""Strict mixed-locale mass and explicit noncommercial INV continuation."""
from copy import deepcopy
import hashlib
import unittest
import tests.test_document_observations as observations
import tests.test_document_invoice_totals as totals
from app.domain.document_register.document_observations import extract_observations
from app.domain.document_register.invoice_total_layout import extract_invoice_totals


class MixedMassTests(unittest.TestCase):
    def test_explicit_kg_mixed_locale_preserves_original_evidence(self):
        for body,raw in [('Netto Weight, kg 20,000.000','20,000.000'),
                         ('Net weight kg: 20.000,000','20.000,000'),
                         ('Net weight: 20,000.000 kg','20,000.000 kg')]:
            args=observations.context([body]);before=deepcopy(args)
            found=extract_observations(*args)['document']['fields']
            self.assertEqual(found['net_weight']['value'],'20000')
            self.assertEqual(found['net_weight']['evidence']['raw_value'],raw)
            self.assertEqual(found['mass_unit']['value'],'kg');self.assertEqual(args,before)

    def test_ambiguous_malformed_and_unknown_mass_unit_remain_todo(self):
        for body in ['Net weight kg: 1,234','Net weight kg: 20,00.000',
                     'Net weight kg: 20,000.00.0','Net weight: 20,000.000']:
            result=extract_observations(*observations.context([body]))
            self.assertIsNone(result['document']['fields']['net_weight']['value'])
            self.assertTrue(any(w['code'] in ('field_normalization_uncertain','mass_unit_unknown') for w in result['warnings']))


def continued(extra='',identity='18',marker=True,offset=0):
    first=[totals.word('INVOICE AVP No.18',10,5,180)]+totals.headers()+totals.row()+totals.total()
    second=[totals.word('INVOICE AVP No.'+identity,10,5,180),
        totals.word('Continue from page 1' if marker else 'Continuation',10,50,180),
        totals.word('Signature',10,90,90)]
    if extra: second.append(totals.word(extra,940 if offset else 10,130,100))
    review,doc,layout=totals.context([first,second],width=1100,height=400)
    doc['document_kind']='invoice'
    # Each own title and the explicit continuation marker are physical lines.
    # Replacing separators keeps all original source offsets unchanged.
    text=review['text'].replace('No.18 Item','No.18\nItem')
    text=text.replace('No.'+identity+' Continue','No.'+identity+'\nContinue')
    text=text.replace('No.'+identity+' Continuation','No.'+identity+'\nContinuation')
    text=text.replace('page 1 Signature','page 1\nSignature')
    review['text']=text;layout['text_sha256']=hashlib.sha256(text.encode()).hexdigest()
    return review,doc,layout


class NoncommercialContinuationTests(unittest.TestCase):
    def test_printed_goods_total_survives_identified_signature_page(self):
        args=continued();before=deepcopy(args);result=totals.parse(args)
        self.assertEqual(result['fields']['total_amount']['value'],'6831')
        self.assertFalse(result['blocked'])
        witness=next(w for w in result['warnings'] if w['code']=='invoice_total_noncommercial_continuation')['evidence']
        for key in ('invoice_identity','continuation_marker'):
            span=witness[key];self.assertEqual(args[0]['text'][span['start']:span['end']],span['raw_value'])
        self.assertEqual(args,before)

    def test_unknown_identity_marker_or_commercial_content_stays_blocked(self):
        for kwargs in [{'identity':'19'},{'marker':False},{'extra':'ITEM'},
                       {'extra':'Freight 10'},{'extra':'Total Amount EUR 100.00'},
                       {'extra':'Grand Total EUR 6831.00'}, {'extra':'123.00','offset':1}]:
            with self.subTest(kwargs=kwargs):
                result=totals.parse(continued(**kwargs))
                self.assertEqual(result['fields'],{});self.assertTrue(result['blocked'])
                self.assertIn('invoice_total_document_scope_incomplete',[w['code'] for w in result['warnings']])

    def test_grand_total_is_never_used_in_place_of_printed_goods_total(self):
        args=continued();review,doc,layout=args
        # A standalone grand total without goods subtotal stays unresolved.
        self.assertEqual(totals.parse(totals.fixture(totals.grand()))['fields'],{})


if __name__=='__main__':unittest.main()
