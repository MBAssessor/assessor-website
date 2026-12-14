"""Exact R620LT/R756LT comparisons from pinned iMDAS volume III v3.10."""
import copy
from decimal import localcontext
import hashlib
import json
import unittest
from unittest.mock import patch

from app.services.customs_forms import inspect
from app.services.ex_totals_validation import PAGES, validate_totals_conditions
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import put_at


SHIP = "GoodsShipment[1]"
ITEM = SHIP + "/GoodsItem[1]"
CONS = SHIP + "/Consignment[1]"


def amount(tree, item=1, total="", payable=()):
    item_path = SHIP + f"/GoodsItem[{item}]"
    if total is not None:
        put_at(tree, item_path + "/totalDutiesAndTaxesAmount", total)
    for index, value in enumerate(payable, 1):
        tax = item_path + f"/DutiesAndTaxes[{index}]"
        put_at(tree, tax + "/sequenceNumber", str(index))
        put_at(tree, tax + "/taxType", "A00")
        put_at(tree, tax + "/payableTaxAmount", value)
    return tree


def mass(tree, shipment=1, consignment=None, items=()):
    ship = f"GoodsShipment[{shipment}]"
    if consignment is not None:
        put_at(tree, ship + "/Consignment/grossMass", consignment)
    for index, value in enumerate(items, 1):
        if value is not None:
            put_at(tree, ship + f"/GoodsItem[{index}]/grossMass", value)
    return tree


class TestExTotalsValidation(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_totals_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(result[2]["rules"], list(PAGES))
        self.assertFalse(result[2]["complete"])
        return result

    def conditions(self, tree, rule, **kwargs):
        return [c for c in self.check(tree, **kwargs)[1] if c["rules"] == [rule]]

    def issues(self, tree, rule, **kwargs):
        return [i for i in self.check(tree, **kwargs)[0] if i["rules"] == [rule]]

    def test_undisclosed_optional_values_have_no_equality_claim(self):
        issues, conditions, coverage = self.check(document())
        self.assertEqual(issues, [])
        self.assertEqual(conditions, [])
        self.assertEqual(coverage["pending_fields"], 0)

    def test_r620_same_item_exact_sum_and_source_page(self):
        tree = amount(document(), total="0.30", payable=("0.1", "0.20"))
        row, = self.conditions(tree, "R620LT")
        self.assertEqual(row["status"], "constraint")
        self.assertEqual(row["source_pages"], [431])
        self.assertFalse(self.issues(tree, "R620LT"))
        amount(tree, total="0.31", payable=("0.1", "0.20"))
        issue, = self.issues(tree, "R620LT")
        self.assertEqual(issue["path"], "Declaration/" + ITEM + "/totalDutiesAndTaxesAmount[1]")

    def test_r620_decimal_lexical_and_context_independent_boundaries(self):
        for total, payables in [
            ("+.50", (".2", "0.30")),
            ("1.", ("+0001.000000", "0")),
            ("100000000000000.00", ("99999999999999.99", "0.01")),
        ]:
            tree = amount(document(), total=total, payable=payables)
            with self.subTest(total=total), localcontext() as context:
                context.prec = 3
                self.assertFalse(self.issues(tree, "R620LT"))
                self.assertEqual(self.conditions(tree, "R620LT")[0]["status"], "constraint")
        tree = amount(document(), total="100000000000000.00", payable=("99999999999999.99", "0.02"))
        with localcontext() as context:
            context.prec = 3
            self.assertEqual(len(self.issues(tree, "R620LT")), 1)

    def test_r620_missing_invalid_existing_issue_and_item_isolation(self):
        for total, payables in [("", ("1",)), ("1", ("",)), ("1", ("NaN",)),
                                ("1", ("1e0",)), ("1", ("1.001",)),
                                ("1", ("12345678901234567",))]:
            tree = amount(document(), total=total, payable=payables)
            with self.subTest(total=total, payables=payables):
                self.assertFalse(self.issues(tree, "R620LT"))
                self.assertTrue(any(c["status"] == "pending" for c in self.conditions(tree, "R620LT")))
        tree = amount(document(), total="1", payable=("1",))
        invalid = [{"path": "Declaration/" + ITEM + "/DutiesAndTaxes[1]/payableTaxAmount[1]"}]
        self.assertFalse(self.issues(tree, "R620LT", existing_issues=invalid))
        self.assertTrue(any(c["status"] == "pending" for c in self.conditions(tree, "R620LT", existing_issues=invalid)))
        tree = amount(document(procedures=("10", "10")), item=2, total="2", payable=("2",))
        amount(tree, item=1, total="1", payable=("2",))
        issue, = self.issues(tree, "R620LT")
        self.assertIn("GoodsItem[1]", issue["path"])

    def test_r620_total_without_group_is_pending_not_empty_sum_zero(self):
        tree = amount(document(), total="0", payable=())
        self.assertFalse(self.issues(tree, "R620LT"))
        self.assertEqual(self.conditions(tree, "R620LT")[0]["status"], "pending")
        self.assertTrue(any(i["rules"] == ["R916LT"] for i in inspect(SPEC["id"], tree)["issues"]))

    def test_r756_declared_items_only_with_exact_fraction_and_page(self):
        tree = mass(document(procedures=("10", "10", "10")), consignment="0.30",
                    items=("0.1", None, "0.20"))
        row, = self.conditions(tree, "R756LT")
        self.assertEqual(row["status"], "constraint")
        self.assertEqual(row["source_pages"], [458])
        self.assertFalse(self.issues(tree, "R756LT"))
        mass(tree, consignment="0.31")
        issue, = self.issues(tree, "R756LT")
        self.assertEqual(issue["path"], "Declaration/" + CONS + "/grossMass[1]")

    def test_r756_whitespace_lexical_and_ambient_decimal_context(self):
        tree = mass(document(procedures=("10", "10")), consignment="\t+0000001.0\n",
                    items=(".5", "0.5000000"))
        with localcontext() as context:
            context.prec = 2
            self.assertFalse(self.issues(tree, "R756LT"))
            self.assertEqual(self.conditions(tree, "R756LT")[0]["status"], "constraint")
        mass(tree, consignment="1.000001")
        self.assertEqual(len(self.issues(tree, "R756LT")), 1)

    def test_r756_missing_or_invalid_declared_mass_does_not_become_zero(self):
        for consignment, items in [("1", ()), ("1", ("bad",)), ("1", ("1e0",)),
                                   ("1", ("1.0000001",)), ("0", ("0",))]:
            tree = mass(document(), consignment=consignment, items=items)
            with self.subTest(consignment=consignment, items=items):
                self.assertFalse(self.issues(tree, "R756LT"))
                self.assertTrue(any(c["status"] == "pending" for c in self.conditions(tree, "R756LT")))
        tree = mass(document(), consignment="1", items=("1",))
        invalid = [{"path": "Declaration/" + ITEM + "/grossMass[1]"}]
        self.assertFalse(self.issues(tree, "R756LT", existing_issues=invalid))
        self.assertTrue(any(c["status"] == "pending" for c in self.conditions(tree, "R756LT", existing_issues=invalid)))

    def test_non_xml_whitespace_is_declared_invalid_not_absent(self):
        for consignment, items in [("1", ("\u00a0", "1")), ("\u00a0", ("1",))]:
            tree = mass(document(procedures=("10", "10")),
                        consignment=consignment, items=items)
            with self.subTest(consignment=consignment, items=items):
                self.assertFalse(self.issues(tree, "R756LT"))
                self.assertTrue(any(c["status"] == "pending" for c in self.conditions(tree, "R756LT")))
                self.assertFalse(any(c["status"] == "constraint" for c in self.conditions(tree, "R756LT")))
        tree = amount(document(), total="\u00a0", payable=("1",))
        self.assertEqual(self.conditions(tree, "R620LT")[-1]["status"], "pending")

    def test_altered_profile_facets_or_source_sha_fail_closed_before_field_checks(self):
        canonical = json.dumps(SPEC, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        self.assertEqual(hashlib.sha256(canonical).hexdigest(),
                         "cf34693ecb68f27aa426f0316aa4a8ac1da2b3c03b865181c6c1caecaa8f9677")
        tree = amount(mass(document(), consignment="1", items=("1",)),
                      total="1", payable=("1",))
        before = copy.deepcopy(tree)
        altered = []
        facets = copy.deepcopy(SPEC)
        def find(node, tag):
            if node.get("tag") == tag:
                return node
            return next((result for child in node.get("children", [])
                         if (result := find(child, tag)) is not None), None)
        find(facets["tree"], "totalDutiesAndTaxesAmount")["facets"]["fractionDigits"] = 3
        altered.append(facets)
        source_sha = copy.deepcopy(SPEC)
        source_sha["source_files"]["IE515.xsd"] = "0" * 64
        altered.append(source_sha)
        source_page = copy.deepcopy(SPEC)
        find(source_page["tree"], "grossMass")["source_page"] = 999
        altered.append(source_page)
        malformed = {"id": "ex-ie515-3.10", "tree": object()}
        altered.append(malformed)
        altered.append({"id": True})
        for profile in altered:
            with self.subTest(profile=profile is malformed and "malformed" or "altered"):
                with patch("app.services.ex_totals_validation.FieldChecks") as checks:
                    issues, conditions, coverage = validate_totals_conditions(profile, tree)
                    checks.assert_not_called()
                self.assertEqual(issues, [])
                self.assertEqual({tuple(c["rules"]) for c in conditions},
                                 {("R620LT",), ("R756LT",)})
                self.assertTrue(all(c["status"] == "pending" and c["source_pages"] == []
                                    for c in conditions))
                self.assertEqual(coverage["pending_fields"], 2)
                self.assertFalse(coverage["complete"])
                self.assertEqual(tree, before)

    def test_r756_shipment_isolation_and_no_undeclared_consignment_check(self):
        tree = mass(document(), consignment="1", items=("1",))
        mass(tree, shipment=2, consignment="2", items=("3",))
        issue, = self.issues(tree, "R756LT")
        self.assertIn("GoodsShipment[2]", issue["path"])
        tree = mass(document(), items=("5",))
        self.assertFalse(self.conditions(tree, "R756LT"))

    def test_other_profile_is_noop(self):
        self.assertEqual(validate_totals_conditions({"id": "other"}, {}),
            ([], [], {"rules": [], "complete": False, "pending_fields": 0, "notes": []}))


if __name__ == "__main__":
    unittest.main()
