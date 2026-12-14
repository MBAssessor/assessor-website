"""R581 checks only five original IE515 fields without minExclusive."""
from copy import deepcopy
from decimal import localcontext
import hashlib
import unittest

from app.services.customs_forms import blank, inspect, profile
from app.services.ex_goods_validation import rows
from app.services.ex_positive_validation import (
    FIELDS, RULE_SHA256, validate_positive_conditions,
)


SPEC = profile("ex-ie515-3.10")
SHIPMENT = "Declaration/GoodsShipment[1]"
ITEM = SHIPMENT + "/GoodsItem[1]"


def node(tag, text="", children=None):
    return {"tag": tag, "text": text, "children": list(children or [])}


def item(tree, index=1):
    return rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[index - 1]


def fixture(group, field, value=None):
    tree = blank(SPEC["tree"])
    values = [node(field, value)] if value is not None else []
    item(tree)["children"].append(node(group, children=values))
    return tree


class PositiveConditionsTests(unittest.TestCase):
    def check(self, tree, spec=SPEC, **kwargs):
        before = deepcopy(tree)
        issues, conditions, coverage = validate_positive_conditions(spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(coverage["rules"], ["R581LT"])
        self.assertFalse(coverage["complete"])
        self.assertIn("penkis", coverage["notes"][0])
        return issues, conditions

    def field_result(self, group, field, value, spec=SPEC, **kwargs):
        issues, conditions = self.check(fixture(group, field, value), spec, **kwargs)
        path = ITEM + f"/{group}[1]/{field}[1]"
        return [issue for issue in issues if issue["path"] == path], next(
            condition for condition in conditions if condition["path"] == path)

    def test_exact_five_field_bindings_and_rule_text(self):
        self.assertEqual(hashlib.sha256(SPEC["rules"]["R581LT"].encode()).hexdigest(),
                         RULE_SHA256)
        self.assertEqual(set(FIELDS), {
            ("Vehicle", "capacityOfEngine"), ("Vehicle", "powerOfEngine"),
            ("SupportingDocument", "documentLineItemNumber"),
            ("SupportingDocument", "amount"), ("SupportingDocument", "quantity")})
        for (group, field), info in FIELDS.items():
            with self.subTest(group=group, field=field):
                _, condition = self.field_result(group, field, "1")
                self.assertEqual(condition["source_pages"], [info["page"]])
                self.assertEqual(condition["status"], "constraint")

    def test_zero_negative_positive_and_blank_for_each_field(self):
        for group, field in FIELDS:
            with self.subTest(group=group, field=field):
                for value in ("0", "-0", "+0.00" if field in {"amount", "quantity"} else "+0", "-1"):
                    issues, condition = self.field_result(group, field, value)
                    self.assertEqual(len(issues), 1, (group, field, value))
                    self.assertEqual(condition["status"], "constraint")
                    self.assertEqual(issues[0]["rules"], ["R581LT"])
                for value in ("1", None, "", " \t\r\n"):
                    issues, condition = self.field_result(group, field, value)
                    self.assertEqual(issues, [], (group, field, value))
                    self.assertEqual(condition["status"], "optional" if value is None or not value.strip() else "constraint")

    def test_xml_numeric_lexical_and_value_space_facets(self):
        invalid = ("NaN", "Infinity", "1e2", "1,0", "1 0", "١", "\u00a01", "--1", "1.2.3")
        for group, field in FIELDS:
            for value in invalid:
                with self.subTest(group=group, field=field, value=value):
                    issues, condition = self.field_result(group, field, value)
                    self.assertEqual(issues, [])
                    self.assertEqual(condition["status"], "pending")
        for group, field, value in (
            ("Vehicle", "capacityOfEngine", "100000"),
            ("Vehicle", "powerOfEngine", "10000"),
            ("SupportingDocument", "documentLineItemNumber", "100000"),
            ("SupportingDocument", "documentLineItemNumber", "1.0"),
            ("SupportingDocument", "amount", "1.001"),
            ("SupportingDocument", "amount", "12345678901234567"),
            ("SupportingDocument", "quantity", "1.0000001"),
            ("SupportingDocument", "quantity", "12345678901234567"),
        ):
            with self.subTest(group=group, field=field, value=value):
                self.assertEqual(self.field_result(group, field, value)[1]["status"], "pending")
        with localcontext() as context:
            context.prec = 2
            for group, field, value in (
                ("SupportingDocument", "amount", "99999999999999.99"),
                ("SupportingDocument", "amount", "1.2300"),
                ("SupportingDocument", "quantity", "0.000001"),
                ("SupportingDocument", "quantity", "1.0000000"),
                ("Vehicle", "capacityOfEngine", "00001"),
            ):
                with self.subTest(group=group, field=field, value=value):
                    issues, condition = self.field_result(group, field, value)
                    self.assertEqual(issues, [])
                    self.assertEqual(condition["status"], "constraint")

    def test_schema_rule_and_duplicate_field_drift_fail_pending(self):
        changes = ("definition", "facets", "page", "de", "rules", "system", "children",
                   "duplicate_field", "parent_path")
        for change in changes:
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                shipment = rows(spec["tree"], "GoodsShipment")[0]
                goods = rows(shipment, "GoodsItem")[0]
                group = rows(goods, "SupportingDocument")[0]
                field = rows(group, "amount")[0]
                if change == "definition": spec["rules"]["R581LT"] += " changed"
                elif change == "facets": field["facets"]["fractionDigits"] = "3"
                elif change == "page": field["source_page"] = 145
                elif change == "de": field["de"] = None
                elif change == "rules": field["rules"] = []
                elif change == "system": field["system"] = True
                elif change == "children": field["children"].append(deepcopy(field))
                elif change == "duplicate_field": group["children"].append(deepcopy(field))
                elif change == "parent_path": group["path"] += "Changed"
                issues, conditions = self.check(fixture("SupportingDocument", "amount", "0"), spec)
                self.assertEqual(issues, [])
                self.assertTrue(all(condition["status"] == "pending" for condition in conditions))
        tree = fixture("SupportingDocument", "amount", "0")
        group = rows(item(tree), "SupportingDocument")[0]
        group["children"].append(deepcopy(rows(group, "amount")[0]))
        self.assertEqual(self.field_result("SupportingDocument", "amount", "0",
                                           existing_issues=[{"path": ITEM + "/SupportingDocument[1]/amount[1]"}])[1]["status"],
                         "pending")
        issues, conditions = self.check(tree)
        self.assertEqual(issues, [])
        self.assertEqual(next(condition for condition in conditions
                              if condition["path"].endswith("/amount[1]"))["status"], "pending")

    def test_public_inspection_keeps_five_issues_and_existing_facet_blocker(self):
        tree = blank(SPEC["tree"])
        goods = item(tree)
        goods["children"].append(node("Vehicle", children=[
            node("capacityOfEngine", "0"), node("powerOfEngine", "-0")]))
        goods["children"].append(node("SupportingDocument", children=[
            node("documentLineItemNumber", "0"), node("amount", "+0.00"),
            node("quantity", "-0.000000")]))
        rows(goods, "netMass")[0]["text"] = "0"
        before = deepcopy(tree)
        report = inspect(SPEC["id"], tree)
        self.assertEqual(tree, before)
        issues = [issue for issue in report["issues"] if issue.get("kind") == "conditional"
                  and issue["rules"] == ["R581LT"]]
        paths = {issue["path"] for issue in issues}
        self.assertEqual(paths, {
            ITEM + "/Vehicle[1]/capacityOfEngine[1]",
            ITEM + "/Vehicle[1]/powerOfEngine[1]",
            ITEM + "/SupportingDocument[1]/documentLineItemNumber[1]",
            ITEM + "/SupportingDocument[1]/amount[1]",
            ITEM + "/SupportingDocument[1]/quantity[1]",
        })
        self.assertTrue(any(issue["path"].endswith("/netMass[1]")
                            and issue.get("kind") != "conditional" for issue in report["issues"]))
        self.assertFalse(report["ready_for_submission"])
        self.assertFalse(report["business_rules_checked"])
        self.assertFalse(report["conditional_checks"]["complete"])
        self.assertIn("R581LT", report["conditional_checks"]["rules"])

    def test_indexed_second_goods_item_vehicle_and_second_document_are_isolated(self):
        tree = fixture("Vehicle", "capacityOfEngine", "1")
        first = item(tree)
        first["children"].append(node("SupportingDocument", children=[node("amount", "1")]))
        first["children"].append(node("SupportingDocument", children=[node("amount", "0")]))
        second = deepcopy(first)
        second["children"] = [child for child in second["children"]
                              if child["tag"] != "SupportingDocument"]
        rows(rows(second, "Vehicle")[0], "capacityOfEngine")[0]["text"] = "0"
        rows(tree, "GoodsShipment")[0]["children"].append(second)
        issues, conditions = self.check(tree)
        self.assertEqual([issue["path"] for issue in issues], [
            ITEM + "/SupportingDocument[2]/amount[1]",
            ITEM.replace("GoodsItem[1]", "GoodsItem[2]") + "/Vehicle[1]/capacityOfEngine[1]"])
        self.assertTrue(all(item["status"] in {"constraint", "optional"} for item in conditions))


if __name__ == "__main__":
    unittest.main()
