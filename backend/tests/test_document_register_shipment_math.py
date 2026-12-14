"""Scoped pure arithmetic checks; not real-document or PG acceptance."""
from copy import deepcopy
from decimal import localcontext
import unittest

from app.domain.document_register.shipment_math import calculate_shipment


def row(identity="a", **changes):
    value = {"line_id": identity, "invoice_id": "INV1", "description": "Goods",
             "line_amount": "0.3", "currency": "EUR", "source": {"document_id": 1},
             "quantity": "3", "unit_price": "0.1", "unit": "pcs", "origin": "LT",
             "hs_code": "123456", "conditions": {}}
    return {**value, **changes}


def group(ids=None, **changes):
    return {"group_id": "g1", "line_ids": ["a", "b"] if ids is None else ids,
            "reviewed_conditions": True, "reason": "Manually checked", **changes}


class ShipmentMathTests(unittest.TestCase):
    def test_exact_decimal_and_ambient_precision(self):
        with localcontext() as ctx:
            ctx.prec = 2
            result = calculate_shipment([row(), row("b", line_amount="1234567890123456.123456")], [])
        self.assertEqual(result["invoice_reconciliation"][0]["line_amount_sum"], "1234567890123456.423456")
        self.assertEqual(len(result["warnings"]), 1)  # missing total only; unit price ignored
        result = calculate_shipment([row()], [{"invoice_id": "INV1", "currency": "EUR", "goods_total": "0.300000"}])
        self.assertEqual(result["invoice_reconciliation"][0]["status"], "exact")
        self.assertEqual(result["warnings"], [])

    def test_mismatch_informative_never_overwrites_final_price(self):
        result = calculate_shipment([row(line_amount="0.2")], [{"invoice_id": "INV1", "currency": "EUR", "goods_total": "0.3"}])
        self.assertEqual(result["invoice_reconciliation"][0]["difference"], "-0.1")
        self.assertEqual(result["original_lines"][0]["line_amount"], "0.2")
        self.assertFalse(result["complete"])
        self.assertFalse(result["ready"])
        self.assertFalse(result["provenance_verified"])

    def test_legacy_unit_price_never_controls_arithmetic_or_groups(self):
        rows=[row(unit_price='9999999999999999.999999')]
        before=deepcopy(rows)
        result=calculate_shipment(rows,[{'invoice_id':'INV1','currency':'EUR','goods_total':'0.3'}])
        self.assertEqual(result['warnings'],[])
        self.assertEqual(result['original_lines'],before)
        self.assertEqual(rows,before)

    def test_group_explicit_preserves_all_rows_and_input(self):
        rows = [row(), row("b"), row("c", invoice_id="INV2")]
        original = deepcopy(rows)
        result = calculate_shipment(rows, [], [group()])
        self.assertEqual(result["groups"][0]["line_amount_sum"], "0.6")
        self.assertEqual(result["groups"][0]["quantity_sum"], "6")
        self.assertEqual(result["ungrouped_line_ids"], ["c"])
        self.assertEqual(rows, original)
        result["original_lines"][0]["source"]["document_id"] = 4
        self.assertEqual(rows, original)
        self.assertFalse(result["groups"][0]["legal_validity_confirmed"])
        self.assertEqual(calculate_shipment(rows, [])["groups"], [])

    def test_group_context_never_inferred_or_mixed(self):
        for field, changed in (("currency", "USD"), ("unit", "kg"), ("origin", "TR"),
                               ("hs_code", "999999"), ("conditions", {"procedure": "other"})):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "group_context_mismatch"):
                calculate_shipment([row(), row("b", **{field: changed})], [], [group()])
        for field in ("unit", "origin", "hs_code", "conditions"):
            with self.subTest(missing=field), self.assertRaisesRegex(ValueError, "group_context_mismatch"):
                calculate_shipment([row(**{field: None}), row("b", **{field: None})], [], [group()])

    def test_quantity_missing_is_not_zero_and_weight_not_inferred(self):
        result = calculate_shipment([row(), row("b", quantity=None, net_weight="1")], [], [group()])
        self.assertIsNone(result["groups"][0]["quantity_sum"])
        self.assertNotIn("net_weight_sum", result["groups"][0])
        self.assertNotIn("gross_weight_sum", result["groups"][0])

    def test_invalid_decimal_and_no_partial_response(self):
        for value in (True, 0.1, "NaN", "Infinity", "-1", "1e2", "1,2", " 1", "1.", "1.0000001", "12345678901234567"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate_shipment([row(line_amount=value)], [])

    def test_duplicate_ids_totals_and_group_members(self):
        total = {"invoice_id": "INV1", "currency": "EUR", "goods_total": "1"}
        for rows, totals, groups in (([row(), row()], [], []), ([row()], [total, total], []),
                                    ([row()], [], [group(["a", "a"])]),
                                    ([row()], [], [group(["missing"])]),
                                    ([row()], [], [group(["a"]), group(["a"], group_id="g2")]),
                                    ([row()], [], [group(["a"]), group(["a"])]) ):
            with self.assertRaises(ValueError):
                calculate_shipment(rows, totals, groups)

    def test_strict_schema_review_and_opaque_source(self):
        for changes in ({"tax": "1"}, {"source": {}}, {"source": {"key": 0.1}}, {"conditions": []}):
            with self.assertRaises(ValueError):
                calculate_shipment([row(**changes)], [])
        for changes in ({"reviewed_conditions": 1}, {"reason": "no"}, {"unknown": True}):
            with self.assertRaises(ValueError):
                calculate_shipment([row(), row("b")], [], [group(**changes)])

    def test_invoices_and_currencies_reconcile_separately(self):
        result = calculate_shipment([row(), row("b", currency="USD"), row("c", invoice_id="INV2")],
                                    [{"invoice_id": "NO_LINES", "currency": "EUR", "goods_total": "0"}])
        self.assertEqual(len(result["invoice_reconciliation"]), 4)
        self.assertEqual(result["invoice_reconciliation"][-1]["status"], "missing_lines")

    def test_complete_group_masses_and_missing_values_remain_unknown(self):
        rows = [row(net_weight='1.25', gross_weight='1.5'),
                row('b', net_weight='2.75', gross_weight='3.5')]
        with localcontext() as ctx:
            ctx.prec = 1
            result = calculate_shipment(rows, [], [group()])
        self.assertEqual(result['mass_summary']['net_weight_kg'], '4')
        self.assertEqual(result['groups'][0]['mass_summary']['gross_weight_kg'], '5')
        partial = calculate_shipment([rows[0], row('b')], [])['mass_summary']
        self.assertIsNone(partial['gross_weight_kg'])
        self.assertEqual(partial['known_gross_weight_kg'], '1.5')
        self.assertEqual(partial['gross_weight_missing_line_ids'], ['b'])
        self.assertIsNone(calculate_shipment([], [])['mass_summary']['gross_weight_kg'])

    def test_impossible_or_non_decimal_gross_rejected(self):
        for value in ('0.5', 2.0, True, '-1', '1e3'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate_shipment([row(net_weight='1', gross_weight=value)], [])

    def test_shared_physical_package_counted_once_not_split_by_goods(self):
        package = {'package_id': 'pallet:1', 'type_code': 'PX', 'count': 1}
        rows = [row(packages=[package]), row('b', packages=[deepcopy(package)])]
        result = calculate_shipment(rows, [], [group()])
        self.assertEqual(result['package_summary']['total_root_count'], 1)
        self.assertEqual(result['package_summary']['shared_package_ids'], ['pallet:1'])
        self.assertEqual(result['groups'][0]['package_summary']['total_root_count'], 1)
        partial = calculate_shipment(rows, [], [group(['a'])])['groups'][0]['package_summary']
        self.assertIsNone(partial['total_root_count'])
        self.assertEqual(partial['shared_outside_selection_ids'], ['pallet:1'])
        self.assertFalse(partial['allocation_inferred'])

    def test_hierarchy_does_not_add_pallets_and_cartons(self):
        packages = [{'package_id': 'p1', 'type_code': 'PX', 'count': 1},
                    {'package_id': 'c1', 'type_code': 'CT', 'count': 10, 'parent_package_id': 'p1'}]
        result = calculate_shipment([row(packages=packages)], [])['package_summary']
        self.assertEqual(result['root_counts_by_type'], {'PX': 1})
        self.assertEqual(result['known_nested_counts_by_type'], {'CT': 10})
        self.assertEqual(result['total_root_count'], 1)

    def test_unknown_packages_not_zero_and_not_inferred_from_description(self):
        result = calculate_shipment([row(description='Goods 1x15kg')], [])['package_summary']
        self.assertIsNone(result['total_root_count'])
        self.assertIsNone(result['root_counts_by_type'])
        self.assertEqual(result['missing_line_ids'], ['a'])

    def test_package_conflicts_cycles_unknown_parents_and_schema(self):
        p = {'package_id': 'p1', 'type_code': 'PX', 'count': 1}
        with self.assertRaisesRegex(ValueError, 'shared_package_definition_conflict'):
            calculate_shipment([row(packages=[p]), row('b', packages=[{**p, 'count': 2}])], [])
        invalid = [[], [p, p], [{**p, 'count': True}], [{**p, 'count': 0}],
                   [{**p, 'count': 1_000_000_001}], [{**p, 'weight': '1'}],
                   [{**p, 'parent_package_id': 'missing'}],
                   [{**p, 'parent_package_id': 'p2'},
                    {**p, 'package_id': 'p2', 'parent_package_id': 'p1'}]]
        for packages in invalid:
            with self.subTest(packages=packages), self.assertRaises(ValueError):
                calculate_shipment([row(packages=packages)], [])

    def test_parent_associated_with_other_goods_does_not_give_zero_group_total(self):
        rows = [row(packages=[{'package_id': 'p', 'type_code': 'PX', 'count': 1}]),
                row('b', packages=[{'package_id': 'c', 'type_code': 'CT', 'count': 3,
                                    'parent_package_id': 'p'}])]
        result = calculate_shipment(rows, [], [group(['b'])])
        self.assertIsNone(result['groups'][0]['package_summary']['total_root_count'])
        self.assertEqual(result['groups'][0]['package_summary']['parent_outside_selection_ids'], ['p'])


if __name__ == "__main__":
    unittest.main()
