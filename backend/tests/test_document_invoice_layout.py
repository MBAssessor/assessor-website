"""Invoice geometry semantics, provenance and ambiguity regressions."""
from copy import deepcopy
import unittest

from app.domain.document_register.invoice_layout import extract_invoice_layout_observations, number_candidates
from tests.test_document_layout_tables import context, word


def headers():
    return [word('Item', 10, 20), word('Description', 100, 20, 100),
            word('BarCode', 400, 20, 60), word('Custom', 490, 20, 50), word('code', 545, 20, 35),
            word('Unit', 600, 20), word('Qty.', 700, 20), word('Price', 820, 20),
            word('Amount', 940, 20, 60)]


def row(y=80, q='20,700.000', price='0,330', amount='6,831.00', identity='SKU-A'):
    return [word(identity, 10, y, 60), word('Chicken', 100, y, 55), word('MDM', 165, y, 35),
            word('24513059', 400, y, 60), word('02071410', 490, y, 60), word('kg', 600, y),
            word(q, 700, y, 90), word(price, 820, y, 60), word(amount, 940, y, 75)]


def fixture(specs=None, **kwargs):
    review, doc, layout = context([headers() + (specs if specs is not None else row())], width=1100, **kwargs)
    doc['document_kind'] = 'invoice'
    return review, doc, layout


class InvoiceLayoutTests(unittest.TestCase):
    def parse(self, *args):
        return extract_invoice_layout_observations(*args)

    def test_realistic_mixed_grouped_locale_values_without_price(self):
        args = fixture()
        original = deepcopy(args)
        value = self.parse(*args)
        self.assertEqual(len(value['lines']), 1)
        fields = value['lines'][0]['fields']
        self.assertEqual({k: fields[k]['value'] for k in ('description', 'quantity', 'line_amount', 'unit', 'hs_code')},
                         {'description': 'Chicken MDM', 'quantity': '20700',
                          'line_amount': '6831', 'unit': 'kg', 'hs_code': '02071410'})
        self.assertTrue({'unit_price', 'origin', 'net_weight', 'gross_weight', 'package_count', 'currency'}.isdisjoint(fields))
        self.assertEqual(args, original)
        self.assertFalse(value['can_apply'])
        self.assertFalse(value['can_send'])
        for field in fields.values():
            evidence = field['evidence']
            self.assertEqual(args[0]['text'][evidence['start']:evidence['end']], evidence['raw_value'])

    def test_same_description_does_not_deduplicate_physical_lines(self):
        result = self.parse(*fixture(row() + row(120)))
        self.assertEqual(len(result['lines']), 2)
        self.assertNotEqual(result['lines'][0]['line_id'], result['lines'][1]['line_id'])

    def test_small_scan_skew_uses_header_only_and_preserves_source_geometry(self):
        specs = headers()
        specs[-1] = word('Amount', 940, 20, 60, 34)
        specs += row(60)
        specs = [(t,x,y+round(.018*x),w,h,c) for t,x,y,w,h,c in specs]
        args = context([specs], width=1100);args[1]['document_kind']='invoice'
        original = deepcopy(args)
        result = self.parse(*args)
        self.assertEqual(len(result['lines']),1)
        self.assertEqual(result['lines'][0]['fields']['quantity']['value'],'20700')
        self.assertEqual(result['lines'][0]['fields']['line_amount']['value'],'6831')
        self.assertIn('invoice_layout_header_skew_leveled',[w['code'] for w in result['warnings']])
        self.assertEqual(args,original)

    def test_unknown_unit_keeps_independent_facts_without_inventing_unit(self):
        for unit in ('кд','???'):
            specs=[word(unit,600,80) if w[0]=='kg' else w for w in row()]
            result=self.parse(*fixture(specs))
            fields=result['lines'][0]['fields']
            self.assertEqual(fields['line_amount']['value'],'6831')
            self.assertEqual(fields['quantity']['value'],'20700')
            self.assertNotIn('unit',fields)
            self.assertIn('invoice_layout_unit_uncertain',[w['code'] for w in result['warnings']])

    def test_low_confidence_unit_cannot_inherit_seller_or_guess_kg(self):
        specs=[(*w[:-1],40) if w[0]=='kg' else w for w in row()]
        result=self.parse(*fixture(specs))
        self.assertEqual(len(result['lines']),1)
        self.assertNotIn('unit',result['lines'][0]['fields'])

    def test_large_skew_is_not_fitted_to_commercial_values(self):
        specs=headers()+row(60)
        specs=[(t,x,y+round(.1*x),w,h,c) for t,x,y,w,h,c in specs]
        args=context([specs],width=1100);args[1]['document_kind']='invoice'
        self.assertEqual(self.parse(*args)['lines'],[])

    def test_totals_and_packaging_never_become_goods(self):
        specs = row() + [word('Total', 10, 115, 50), word('Amount', 100, 115, 60), word('6,831.00', 940, 115, 75)]
        specs += row(150, identity='EURO')
        result = self.parse(*fixture(specs))
        self.assertEqual(len(result['lines']), 1)
        self.assertNotIn('total_amount', result['document'].get('fields', {}))

    def test_no_unique_arithmetic_interpretation_no_row(self):
        value = self.parse(*fixture(row(q='1,000', price='2,000', amount='2,000')))
        self.assertEqual(value['lines'], [])
        self.assertIn('invoice_layout_number_uncertain', [w['code'] for w in value['warnings']])

    def test_arithmetic_mismatch_and_unreadable_price_do_not_block_row(self):
        value = self.parse(*fixture(row(amount='7,000.00', price='UNREADABLE')))
        self.assertEqual(value['lines'][0]['fields']['line_amount']['value'], '7000')
        self.assertNotIn('unit_price', value['lines'][0]['fields'])

    def test_price_header_and_cell_not_required(self):
        specs = [w for w in headers() + row() if w[0] not in {'Price', '0,330'}]
        args = context([specs], width=1100); args[1]['document_kind']='invoice'
        self.assertEqual(self.parse(*args)['lines'][0]['fields']['quantity']['value'], '20700')

    def test_price_cannot_disambiguate_quantity(self):
        self.assertEqual(self.parse(*fixture(row(q='1,000',price='2',amount='2')))['lines'], [])

    def test_missing_or_low_confidence_commercial_cells_no_row(self):
        specs = row()
        specs[-1] = (*specs[-1][:-1], 40)
        self.assertEqual(self.parse(*fixture(specs))['lines'], [])
        self.assertEqual(self.parse(*fixture(row()[:-1]))['lines'], [])

    def test_reordered_ocr_text_uses_columns_and_keeps_contiguous_cells(self):
        specs = row()
        specs[-3], specs[-1] = specs[-1], specs[-3]
        result = self.parse(*fixture(specs))
        self.assertEqual(result['lines'][0]['fields']['quantity']['value'], '20700')

    def test_multiword_numeric_cell_requires_contiguous_exact_text(self):
        specs = row(q='20')
        specs[-3] = word('20', 700, 80, 18)
        specs.insert(len(specs) - 2, word('700,000', 730, 80, 60))
        self.assertEqual(self.parse(*fixture(specs))['lines'][0]['fields']['quantity']['value'], '20700')
        # An unrelated text span between numeric words must not be excised.
        specs.insert(len(specs) - 3, word('OTHER', 200, 150))
        self.assertEqual(self.parse(*fixture(specs))['lines'], [])

    def test_merged_descriptor_and_barcode_prefix_exact_source_substring(self):
        specs = row()
        specs[3] = word('fro24513059', 380, 80, 85)
        result = self.parse(*fixture(specs))
        self.assertEqual(result['lines'][0]['fields']['description']['value'], 'Chicken MDM fro')
        self.assertIn('invoice_layout_merged_description_barcode', [w['code'] for w in result['warnings']])

    def test_kind_source_text_and_coordinates_fail_closed(self):
        for change in ('source', 'text', 'position', 'kind'):
            review, doc, layout = fixture()
            if change == 'source': layout['source_sha256'] = 'b' * 64
            if change == 'text': review['text'] += ' altered'
            if change == 'position': layout['words'][0]['left'] = -1
            if change == 'kind': doc['document_kind'] = 'packing_list'
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.parse(review, doc, layout)

    def test_duplicate_header_ambiguity_no_row(self):
        review, doc, layout = fixture()
        # Two complete, valid table header candidates on a page are deliberately
        # unsupported rather than assigning their body rows by guessed bounds.
        args = context([headers() + row() + [tuple([t, x, y+140, w, h, c]) for t,x,y,w,h,c in headers()] + row(220)],width=1100,height=400)
        args[1]['document_kind'] = 'invoice'
        self.assertEqual(self.parse(*args)['lines'], [])

    def test_document_facts_preserved_without_inheriting_them_into_goods(self):
        review, doc, layout = fixture()
        currency = next(w for w in layout['words'] if w['text'] == 'kg')
        # Supplied document metadata itself is validated by cross_document.
        evidence = {'document_id':1,'source_sha256':doc['source_sha256'],'page':1,
                    'start':currency['start'],'end':currency['end'],'raw_value':'kg'}
        doc['fields'] = {'mass_unit': {'value':'kg','evidence':evidence}}
        result = self.parse(review, doc, layout)
        self.assertEqual(result['document']['fields'], doc['fields'])
        self.assertNotIn('mass_unit', result['lines'][0]['fields'])

    def test_hs_edge_table_bar_preserves_exact_evidence(self):
        specs = row()
        code = next(item for item in specs if item[0] == '02071410')
        specs.insert(specs.index(code) + 1, word('|', code[1] + code[3] + 3, code[2], 3))
        result = self.parse(*fixture(specs))
        field = result['lines'][0]['fields']['hs_code']
        self.assertEqual(field['value'], '02071410')
        self.assertEqual(field['evidence']['raw_value'], '02071410 |')

    def test_hs_internal_bar_and_multiple_codes_are_not_repaired(self):
        for raw in ('0207|1410', '02071410?', '02071410 02071470'):
            specs = row()
            index = next(i for i,item in enumerate(specs) if item[0] == '02071410')
            old = specs[index]
            specs[index] = word(raw, old[1], old[2], old[3])
            result = self.parse(*fixture(specs))
            self.assertNotIn('hs_code', result['lines'][0]['fields'])

    def test_number_candidates_do_not_guess_ambiguous_separator(self):
        self.assertEqual(number_candidates('1,000'), ['1', '1000'])
        self.assertEqual(number_candidates('20,700.000'), ['20700'])
        self.assertEqual(number_candidates('20.700,000'), ['20700'])
        self.assertEqual(number_candidates('20 700,000'), ['20700'])
        for invalid in ('-1', '1e3', '1,23,4.00', '1/2', 'NaN'):
            self.assertEqual(number_candidates(invalid), [])

    def test_rotation_is_evidence_geometry_only(self):
        specs = headers() + row()
        rotated = [(text, 300 - y - h, x, h, w, confidence)
                   for text, x, y, w, h, confidence in specs]
        review, doc, layout = context([rotated], width=300, height=1100)
        doc['document_kind'] = 'invoice'
        result = self.parse(review, doc, layout)
        self.assertEqual(result['lines'][0]['fields']['line_amount']['value'], '6831')
        self.assertIn('invoice_layout_coordinate_rotation', [w['code'] for w in result['warnings']])

    def test_outside_reviewed_pages_not_used(self):
        review, doc, layout = context([headers() + row(), headers() + row(identity='SECOND')],width=1100)
        doc.update(document_kind='invoice',page_start=2,page_end=2)
        result = self.parse(review, doc, layout)
        self.assertEqual(len(result['lines']), 1)
        self.assertEqual(result['lines'][0]['references'][0]['value'], 'SECOND')
        self.assertTrue(all(field['evidence']['page'] == 2 for field in result['lines'][0]['fields'].values()))

    def test_two_item_tokens_on_same_baseline_do_not_duplicate_goods(self):
        specs = row() + [word('SECOND',50,80,35)]
        result = self.parse(*fixture(specs))
        self.assertEqual(result['lines'],[])
        self.assertIn('invoice_layout_item_cell_ambiguous',[w['code'] for w in result['warnings']])

    def test_low_confidence_item_identity_does_not_become_goods(self):
        specs = row();specs[0]=(*specs[0][:-1],40)
        self.assertEqual(self.parse(*fixture(specs))['lines'],[])
        specs=row()+[word('SECOND',50,80,35,confidence=40)]
        self.assertEqual(self.parse(*fixture(specs))['lines'],[])
