"""Printed invoice subtotal semantics and exact-source regressions."""
from copy import deepcopy
import unittest

from app.domain.document_register.invoice_total_layout import extract_invoice_totals
from app.domain.document_register.invoice_layout import extract_invoice_layout_observations
from tests.test_document_layout_tables import context, word
from tests.test_document_invoice_layout import headers, row


def total(y=115, amount='6,831.00', confidence=95, currency='EUR'):
    return [word('Total', 700, y, 45), word('Amount,'+currency, 770, y, 120),
            word(amount, 940, y, 80, confidence=confidence)]


def grand(y=190, amount='6,831.00', currency='EUR'):
    return [word('Grand', 650, y, 60), word('Total,', 720, y, 60), word(currency, 800, y, 40), word(amount, 940, y, 80)]


def fixture(extra=None, **kw):
    review, doc, layout=context([headers()+row()+(extra if extra is not None else total())], width=1100, height=400, **kw)
    doc['document_kind']='invoice'
    return review,doc,layout


def parse(args):
    lines=extract_invoice_layout_observations(*args)['lines']
    return extract_invoice_totals(*args,invoice_lines=lines)


class InvoiceTotalsTests(unittest.TestCase):
    def test_printed_goods_total_is_cited_not_computed_or_written(self):
        args=fixture();before=deepcopy(args);result=parse(args)
        self.assertEqual(result['fields']['total_amount']['value'],'6831')
        self.assertEqual(result['fields']['currency']['value'],'EUR')
        for obs in result['fields'].values():
            source=obs['evidence'];self.assertEqual(args[0]['text'][source['start']:source['end']],source['raw_value'])
        self.assertEqual(args,before);self.assertTrue(result['requires_review']);self.assertFalse(result['can_apply'] or result['can_send'])

    def test_medium_confidence_requires_independent_grand_and_all_row_amounts(self):
        args=fixture(total(confidence=56)+grand());result=parse(args)
        self.assertEqual(result['fields']['total_amount']['value'],'6831')
        self.assertIn('invoice_total_low_confidence_corroborated',[x['code'] for x in result['warnings']])
        self.assertEqual(len(result['candidates'][0]['corroborating_evidence']),1)
        for extra in [total(confidence=56),total(confidence=49)+grand(),total(confidence=56)+grand(amount='9,999.00')]:
            self.assertEqual(parse(fixture(extra))['fields'],{})
        review,doc,layout=args
        self.assertEqual(extract_invoice_totals(review,doc,layout,invoice_lines=[])['fields'],{})

    def test_medium_confidence_cannot_ignore_extra_commercial_row(self):
        args=fixture(row(100,amount='1.00',identity='SKU-B')+total(135,confidence=56)+grand())
        lines=extract_invoice_layout_observations(*args)['lines']
        self.assertEqual(extract_invoice_totals(*args,invoice_lines=lines[:1])['fields'],{})

    def test_medium_confidence_cannot_hide_item_with_unreadable_amount(self):
        args=fixture(row(100,amount='???',identity='SKU-B')+total(135,confidence=56)+grand())
        lines=extract_invoice_layout_observations(*args)['lines']
        self.assertEqual(len(lines),1)
        result=extract_invoice_totals(*args,invoice_lines=lines)
        self.assertEqual(result['fields'],{})
        self.assertNotIn('invoice_total_low_confidence_corroborated',[item['code'] for item in result['warnings']])

    def test_grand_total_or_plain_total_without_currency_is_not_goods_total(self):
        for extra in [grand(),[word('Total',700,115),word('Amount',770,115,80),word('6,831.00',940,115,80)]]:
            result=parse(fixture(extra));self.assertEqual(result['fields'],{});self.assertFalse(result['blocked'])

    def test_positive_vat_does_not_replace_goods_subtotal_by_grand_total(self):
        extra=total()+[word('VAT',770,145),word('1,434.51',940,145,80)]+grand(amount='8,265.51')
        result=parse(fixture(extra));self.assertEqual(result['fields']['total_amount']['value'],'6831')

    def test_tax_packaging_and_adjustments_before_total_are_not_goods_total(self):
        for label in ['VAT','Packaging','Freight','Insurance','Discount','Handling']:
            result=parse(fixture([word(label,700,100,100),word('10',940,100)]+total(135)))
            self.assertEqual(result['fields'],{});self.assertTrue(result['blocked'])

    def test_ambiguous_decimals_multiple_totals_currencies_and_duplicate_labels_block(self):
        scenarios=[total(amount='1,000'),total()+total(150),total()+grand(currency='USD'),
                   total()+[word('USD',890,115,35)],total()+[word('Total',650,115,45)]]
        for extra in scenarios:
            with self.subTest(extra=extra):
                result=parse(fixture(extra));self.assertEqual(result['fields'],{});self.assertTrue(result['blocked'])

    def test_conflicting_supplied_fields_are_never_overwritten(self):
        for field,value in [('total_amount','7000'),('currency','USD')]:
            args=fixture();source=extract_invoice_totals(*args,invoice_lines=[])['fields']['total_amount']['evidence']
            args[1]['fields']={field:{'value':value,'evidence':source}}
            before=deepcopy(args);result=parse(args)
            self.assertEqual(result['fields'],{});self.assertTrue(result['blocked']);self.assertEqual(args,before)
        args=fixture();source=parse(args)['fields']['total_amount']['evidence']
        args[1]['fields']={'total_amount':{'value':'6831.00','evidence':source}}
        self.assertEqual(parse(args)['fields']['total_amount']['value'],'6831')

    def test_other_source_kind_or_bad_offsets_are_rejected(self):
        args=fixture();args[2]['source_sha256']='b'*64
        with self.assertRaises(ValueError):parse(args)
        args=fixture();args[1]['document_kind']='packing_list'
        with self.assertRaises(ValueError):parse(args)
        args=fixture();args[2]['words'][-1]['start']+=1
        with self.assertRaises(ValueError):parse(args)

    def test_missing_layout_is_unknown_and_scope_does_not_cross_pages(self):
        args=fixture();args[2]['words']=[];args[2]['page_sizes']=[]
        result=parse(args);self.assertEqual(result['fields'],{});self.assertFalse(result['blocked'])
        review,doc,layout=context([headers()+row(),headers()+row()+total()],width=1100,height=400)
        doc.update(document_kind='invoice',page_end=1)
        self.assertEqual(parse((review,doc,layout))['fields'],{})

    def test_rotated_coordinates_keep_exact_evidence(self):
        specs=headers()+row()+total()
        rotated=[(text,400-y-h,x,h,w,confidence) for text,x,y,w,h,confidence in specs]
        args=context([rotated],width=400,height=1100);args[1]['document_kind']='invoice'
        self.assertEqual(parse(args)['fields']['total_amount']['value'],'6831')

    def test_currency_left_of_total_and_same_band_adjustment_are_not_promoted(self):
        for extra in [[word('EUR',600,115,40),word('Total',700,115,45),word('Amount',770,115,80),word('6,831.00',940,115,80)],
                      total()+[word('Freight',550,115,70)]]:
            result=parse(fixture(extra));self.assertEqual(result['fields'],{});self.assertTrue(result['blocked'])

    def test_other_invoice_page_without_geometry_blocks_partial_geometric_promotion(self):
        review,doc,layout=context([headers()+row()+total(),[word('Continuation',10,20,100)]],width=1100,height=400)
        doc['document_kind']='invoice'
        result=parse((review,doc,layout));self.assertEqual(result['fields'],{});self.assertTrue(result['blocked'])
