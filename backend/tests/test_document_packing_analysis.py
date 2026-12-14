"""Geometry-only packing arithmetic and source-bound review safety."""
from copy import deepcopy
import unittest

from app.domain.document_register.packing_analysis import analyze_packing
from test_document_layout_tables import context, headers, row, word


def fixture(*, split=True, units='kg', total_net='1800', total_gross='1860', duplicate=False):
    specs = headers(False) + row('139', 80) + row('139' if duplicate else '140', 120, net='300' if split else '900')
    if split:
        specs += [word('B2', 150, 142), word('600', 460, 142)]
    specs += [word('2', 150, 180, 15), word('pallets', 145, 200, 60),
              word(total_gross, 310, 180, 40), word(units, 355, 180, 15),
              word(total_net, 460, 180, 40), word(units, 505, 180, 15)]
    return context([specs])


def comma_fixture(*, second='930,125', total='1860.25', count='2', unit='kg', confidence=95):
    specs = headers(False) + row('139', 80, gross='930,125') + row('140', 120, gross=second)
    specs += [word(count, 150, 180, 15), word('pallets', 145, 200, 60),
              word(total, 310, 180, 65, confidence=confidence), word(unit, 380, 180, 15),
              word('1800', 460, 180, 40), word(unit, 505, 180, 15)]
    return context([specs])


class PackingAnalysisTests(unittest.TestCase):
    def test_uncertain_footer_does_not_become_last_pallet_lot(self):
        review, doc, layout = fixture(units='KT')
        for item in layout['words']:
            if item['top'] == 180 and item['text'] == '1800':
                item['confidence'] = 55
        before = deepcopy((review, doc, layout))
        result = analyze_packing(review, doc, layout)
        self.assertEqual((review, doc, layout), before)
        self.assertEqual([v['value'] for v in result['rows'][-1]['lots']], ['B1', 'B2'])
        self.assertEqual(result['rows'][-1]['net_weight'], '900')
        self.assertEqual(result['totals']['net_weight']['calculated'], '1800')
        self.assertIsNone(result['printed_total_observation'])
        self.assertIsNone(result['totals']['net_weight']['printed'])
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertTrue(all(row['mass_unit'] is None for row in result['rows']))

    def test_split_net_stays_components_and_gross_counted_once(self):
        review, doc, layout = fixture()
        before = deepcopy((review, doc, layout))
        result = analyze_packing(review, doc, layout)
        self.assertEqual((review, doc, layout), before)
        self.assertEqual(len(result['rows']), 2)
        last = result['rows'][-1]
        self.assertEqual([v['value'] for v in last['net_components']], ['300', '600'])
        self.assertEqual(last['net_weight'], '900')
        self.assertEqual([v['value'] for v in last['gross_components']], ['930'])
        self.assertEqual([v['value'] for v in last['lots']], ['B1', 'B2'])
        self.assertEqual(result['totals']['gross_weight']['calculated'], '1860')
        self.assertEqual(result['totals']['net_weight']['calculated'], '1800')
        self.assertEqual(result['totals']['package_count']['value'], 2)
        self.assertTrue(result['ready_for_operator_assignment'])
        self.assertFalse(result['can_apply'] or result['can_send'])
        self.assertTrue(result['requires_review'])
        self.assertNotIn('invoice_line_id', result)
        self.assertEqual(analyze_packing(review, doc, layout)['review_fingerprint'], result['review_fingerprint'])

    def test_every_original_citation_is_an_exact_review_span(self):
        review, doc, layout = fixture()
        result = analyze_packing(review, doc, layout)
        def visit(value):
            if isinstance(value, dict):
                if 'raw_value' in value:
                    self.assertEqual(review['text'][value['start']:value['end']], value['raw_value'])
                    self.assertEqual(value['source_sha256'], doc['source_sha256'])
                    self.assertEqual(value['document_id'], doc['document_id'])
                for child in value.values(): visit(child)
            elif isinstance(value, list):
                for child in value: visit(child)
        visit(result)
        # Derived 900 is not attributed to a fabricated '900' OCR span.
        self.assertEqual([x['evidence']['raw_value'] for x in result['rows'][-1]['net_components']], ['300', '600'])

    def test_unknown_unit_is_not_fixed_by_arithmetic(self):
        review, doc, layout = fixture(units='KT')
        result = analyze_packing(review, doc, layout)
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertIsNone(result['totals']['mass_unit'])
        self.assertIsNone(result['totals']['net_weight']['printed'])
        self.assertIn('packing_summary_missing_or_ambiguous', [v['code'] for v in result['issues']])
        self.assertTrue(all(row['mass_unit'] is None for row in result['rows']))

    def test_low_confidence_summary_retains_candidates_without_trusting_units(self):
        review, doc, layout = fixture()
        for item in layout['words']:
            if item['top'] == 180 and item['text'] in {'1800', '1860', 'kg'}:
                item['confidence'] = 55
        result = analyze_packing(review, doc, layout)
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertEqual(result['totals']['net_weight']['printed']['value'], '1800')
        self.assertTrue(result['totals']['net_weight']['matches'])
        self.assertIsNone(result['totals']['mass_unit'])
        self.assertEqual({v['code'] for v in result['issues']}, {'packing_summary_low_confidence', 'packing_mass_unit_requires_review'})

    def test_duplicate_pallets_preserved_but_never_summed_as_unique_packages(self):
        result = analyze_packing(*fixture(duplicate=True))
        self.assertEqual([v['package_id'] for v in result['rows']], ['139', '139'])
        self.assertNotEqual(result['rows'][0]['row_id'], result['rows'][1]['row_id'])
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertIsNone(result['totals']['net_weight']['calculated'])
        self.assertIn('packing_duplicate_package_ids', [v['code'] for v in result['issues']])

    def test_wrong_printed_total_is_visible_and_blocks_assignment(self):
        result = analyze_packing(*fixture(total_net='1700'))
        self.assertFalse(result['totals']['net_weight']['matches'])
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertEqual(result['totals']['net_weight']['calculated'], '1800')
        self.assertIn('packing_total_mismatch', [v['code'] for v in result['issues']])

    def test_two_baselines_without_aligned_lots_are_not_summed(self):
        review, doc, layout = fixture()
        # Moving a genuine lot citation away does not invent a new OCR text.
        next(v for v in layout['words'] if v['text'] == 'B2')['left'] = 260
        result = analyze_packing(review, doc, layout)
        self.assertIsNone(result['rows'][-1]['net_weight'])
        self.assertEqual(len(result['rows'][-1]['net_components']), 2)
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertIn('packing_multiline_unresolved_net_weight', [v['code'] for v in result['issues']])

    def test_repeated_gross_on_split_subrows_is_not_summed(self):
        review, doc, layout = fixture()
        extra = word('930', 310, 142)
        # Rebuild exact layout rather than mutate a cited review span.
        specs = headers(False) + row('139', 80) + row('140', 120, net='300') + [word('B2', 150, 142), word('600', 460, 142), extra]
        specs += [word('2', 150, 180, 15), word('pallets', 145, 200, 60), word('1860', 310, 180, 40), word('kg', 355, 180, 15), word('1800', 460, 180, 40), word('kg', 505, 180, 15)]
        result = analyze_packing(*context([specs]))
        self.assertIsNone(result['rows'][-1]['gross_weight'])
        self.assertIsNone(result['totals']['gross_weight']['calculated'])
        self.assertFalse(result['ready_for_operator_assignment'])

    def test_low_confidence_row_is_not_promoted_by_correct_summary(self):
        review, doc, layout = fixture()
        next(v for v in layout['words'] if v['text'] == '600')['confidence'] = 30
        result = analyze_packing(review, doc, layout)
        self.assertIsNone(result['rows'][-1]['net_weight'])
        self.assertIsNone(result['totals']['net_weight']['calculated'])
        self.assertFalse(result['ready_for_operator_assignment'])

    def test_source_mismatch_and_foreign_kind_are_rejected(self):
        review, doc, layout = fixture()
        changed = deepcopy(layout); changed['source_sha256'] = 'b' * 64
        with self.assertRaises(ValueError): analyze_packing(review, doc, changed)
        doc['document_kind'] = 'invoice'
        with self.assertRaises(ValueError): analyze_packing(review, doc, layout)

    def test_missing_page_keeps_review_blocked_without_fabricating_rows(self):
        review, doc, layout = context([headers() + row() + row('140', 120), row('141') + row('142', 120)])
        layout['words'] = [w for w in layout['words'] if w['page'] == 1]
        layout['page_sizes'] = [s for s in layout['page_sizes'] if s['page'] == 1]
        result = analyze_packing(review, doc, layout)
        self.assertFalse(result['ready_for_operator_assignment'])
        self.assertIn('packing_page_missing', [v['code'] for v in result['issues']])


    def test_row_limit_rejects_instead_of_truncating(self):
        specs = headers(False)
        for index in range(201):
            specs += row(str(1000 + index), 80 + 20 * index)
        with self.assertRaisesRegex(ValueError, 'packing_row_limit'):
            analyze_packing(*context([specs], height=5000))

    def test_component_limit_rejects_unbounded_subrows(self):
        specs = headers(False) + row('139', 80) + row('140', 200, net='300')
        for index in range(1, 11):
            specs += [word('B' + str(index + 1), 150, 200 + index * 10), word('10', 460, 200 + index * 10)]
        specs += [word('2', 150, 330, 15), word('pallets', 145, 350, 60),
                  word('1860', 310, 330, 40), word('kg', 355, 330, 15),
                  word('1300', 460, 330, 40), word('kg', 505, 330, 15)]
        with self.assertRaisesRegex(ValueError, 'packing_(?:component|lot)_limit'):
            analyze_packing(*context([specs], height=500))

    def test_rotated_final_page_with_one_pallet_keeps_exact_continuation(self):
        first = headers(False) + row('139', 80) + row('140', 120)
        last = row('141', 80) + [word('3', 150, 140, 15), word('pallets', 145, 160, 60),
            word('2790', 310, 140, 40), word('kg', 355, 140, 15),
            word('2700', 460, 140, 40), word('kg', 505, 140, 15)]
        review, doc, layout = context([first, last])
        for item in layout['words']:
            if item['page'] == 2:
                x, y, w, h = (item[k] for k in ('left', 'top', 'width', 'height'))
                item.update(left=y, top=600-x-w, width=h, height=w)
        layout['page_sizes'][1].update(width=300, height=600, rotation_degrees=90)
        before = deepcopy((review, doc, layout))
        result = analyze_packing(review, doc, layout)
        self.assertEqual([r['package_id'] for r in result['rows']], ['139', '140', '141'])
        self.assertEqual(result['totals']['net_weight']['calculated'], '2700')
        self.assertTrue(result['ready_for_operator_assignment'])
        self.assertEqual((review, doc, layout), before)

    def test_one_continuation_anchor_without_total_footer_is_not_accepted(self):
        result = analyze_packing(*context([headers(False) + row('139', 80) + row('140', 120), row('141', 80)]))
        self.assertEqual(len(result['rows']), 2)
        self.assertIn('packing_header_missing', [i['code'] for i in result['issues']])
        self.assertFalse(result['ready_for_operator_assignment'])

    def test_repeated_physical_separator_excludes_adjacent_packaging_ocr_from_lots(self):
        specs = headers(False) + [word('Упаковка', 240, 20, 60)]
        specs += row('139', 80) + row('140', 120, net='300')
        specs += [word('B2', 150, 142), word('600', 460, 142), word('Ha', 205, 142, 12),
            word('|', 195, 70, 3, 30), word('|', 195, 110, 3, 30),
            word('2', 150, 180, 15), word('pallets', 145, 200, 60),
            word('1860', 310, 180, 40), word('kg', 355, 180, 15),
            word('1800', 460, 180, 40), word('kg', 505, 180, 15)]
        result = analyze_packing(*context([specs]))
        self.assertEqual([v['value'] for v in result['rows'][-1]['lots']], ['B1', 'B2'])
        self.assertEqual(result['rows'][-1]['net_weight'], '900')
        self.assertTrue(result['ready_for_operator_assignment'])
        # A single divider glyph is not authority to alter a column boundary.
        specs.remove(word('|', 195, 110, 3, 30))
        uncertain = analyze_packing(*context([specs]))
        self.assertFalse(uncertain['ready_for_operator_assignment'])

    def test_only_thin_horizontal_rule_is_ignored_not_a_full_height_dash(self):
        for height, accepted in [(2, True), (10, False)]:
            specs = headers(False) + row('139', 80) + row('140', 120)
            specs += [word('—', 455, 115, 12, height),
                word('2', 150, 180, 15), word('pallets', 145, 200, 60),
                word('1860', 310, 180, 40), word('kg', 355, 180, 15),
                word('1800', 460, 180, 40), word('kg', 505, 180, 15)]
            with self.subTest(height=height):
                self.assertEqual(analyze_packing(*context([specs]))['ready_for_operator_assignment'], accepted)

    def test_comma_decimal_requires_unique_whole_column_match_to_printed_total(self):
        review, doc, layout = comma_fixture()
        before = deepcopy((review, doc, layout))
        result = analyze_packing(review, doc, layout)
        profile = result['numeric_profiles']['gross_weight']
        self.assertEqual(profile['format'], 'comma_decimal')
        self.assertEqual(profile['authority'], 'unique_column_format_matching_printed_total')
        self.assertEqual(profile['printed_total']['value'], '1860.25')
        self.assertEqual(profile['component_count'], 2)
        self.assertEqual([r['gross_weight'] for r in result['rows']], ['930.125', '930.125'])
        self.assertEqual(result['totals']['gross_weight']['calculated'], '1860.25')
        self.assertTrue(result['ready_for_operator_assignment'])
        self.assertEqual((review, doc, layout), before)
        # Common layout parsing is deliberately still conservative.
        from app.domain.document_register.layout_tables import _number
        self.assertIsNone(_number('930,125'))
        self.assertEqual(result['rows'][0]['gross_components'][0]['evidence']['raw_value'], '930,125')

    def test_printed_total_can_instead_prove_grouping_not_likely_mass(self):
        result = analyze_packing(*comma_fixture(total='1860250'))
        self.assertEqual(result['numeric_profiles']['gross_weight']['format'], 'comma_grouping')
        self.assertEqual(result['totals']['gross_weight']['calculated'], '1860250')
        self.assertEqual(result['rows'][0]['gross_weight'], '930125')

    def test_format_is_not_chosen_from_wrong_ambiguous_or_low_confidence_total(self):
        for kwargs in [dict(total='1860'), dict(total='1,860.25'), dict(confidence=69), dict(count='3')]:
            with self.subTest(kwargs=kwargs):
                result = analyze_packing(*comma_fixture(**kwargs))
                self.assertEqual(result['numeric_profiles'], {})
                self.assertIsNone(result['rows'][0]['gross_weight'])
                self.assertFalse(result['ready_for_operator_assignment'])

    def test_inconsistent_column_precision_does_not_bootstrap_a_format(self):
        result = analyze_packing(*comma_fixture(second='930,12', total='1860.245'))
        self.assertEqual(result['numeric_profiles'], {})
        self.assertIsNone(result['totals']['gross_weight']['calculated'])

    def test_unknown_ocr_unit_never_becomes_kg_despite_proven_numeric_format(self):
        for unit in ('kr', 'KT'):
            with self.subTest(unit=unit):
                result = analyze_packing(*comma_fixture(unit=unit))
                self.assertEqual(result['numeric_profiles']['gross_weight']['format'], 'comma_decimal')
                self.assertEqual(result['totals']['gross_weight']['calculated'], '1860.25')
                self.assertEqual(result['printed_total_observation']['fields']['gross_weight']['value'], '1860.25')
                self.assertIsNone(result['totals']['mass_unit'])
                self.assertTrue(result['printed_total_observation']['requires_unit_review'])
                self.assertFalse(result['numeric_profiles']['gross_weight']['mass_unit_confirmed'])
                self.assertFalse(result['ready_for_operator_assignment'])

    def test_low_confidence_row_cannot_be_promoted_by_footer_format_proof(self):
        review, doc, layout = comma_fixture()
        next(w for w in layout['words'] if w['text'] == '930,125')['confidence'] = 69
        result = analyze_packing(review, doc, layout)
        self.assertEqual(result['numeric_profiles'], {})
        self.assertIsNone(result['totals']['gross_weight']['calculated'])

if __name__ == '__main__': unittest.main()
