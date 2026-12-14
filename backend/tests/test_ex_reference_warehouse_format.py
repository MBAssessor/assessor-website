"""Exact raw R1250/R939 lexical checks without requiredness or rewrites."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_reference_warehouse_format as lexical


SPEC = profile("ex-ie515-3.10")
WAREHOUSE_PATH = "Declaration/GoodsShipment[1]/Warehouse[1]/identifier[1]"
UCR_PATH = "Declaration/GoodsShipment[1]/GoodsItem[1]/referenceNumberUCR[1]"


def schema_parts(spec=SPEC):
    shipment = rows(spec["tree"], "GoodsShipment")[0]
    return rows(shipment, "Warehouse")[0], rows(shipment, "GoodsItem")[0]


def actual_parts(tree):
    shipment = rows(tree, "GoodsShipment")[0]
    return rows(shipment, "Warehouse"), rows(shipment, "GoodsItem")


def field(parent, tag, raw):
    leaves = rows(parent, tag)
    if leaves:
        leaves[0]["text"] = raw
    else:
        parent["children"].append({"tag": tag, "text": raw, "children": []})


def fixture(*, warehouse=None, ucr=None):
    tree = blank(SPEC["tree"])
    shipment = rows(tree, "GoodsShipment")[0]
    if warehouse is not None:
        group = blank(schema_parts()[0])
        field(group, "identifier", warehouse)
        shipment["children"].append(group)
    if ucr is not None:
        field(rows(shipment, "GoodsItem")[0], "referenceNumberUCR", ucr)
    return tree


class ReferenceWarehouseFormatTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        before, spec_before = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("no DB query")):
            issues, conditions, coverage = lexical.validate_reference_warehouse_format(
                spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(spec, spec_before)
        self.assertEqual(coverage["rules"], [lexical.R1250, lexical.R939])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(c["status"] in ("constraint", "pending")
                            for c in conditions))
        self.assertTrue(all(i["kind"] == "conditional" for i in issues))
        return issues, conditions

    def test_literal_and_exact_schema_bindings(self):
        self.assertEqual(lexical._bindings(SPEC)[0],
                         {lexical.R1250: True, lexical.R939: True})
        for rule, expected in lexical.RULE_SHA256.items():
            self.assertEqual(sha256(SPEC["rules"][rule].encode()).hexdigest(),
                             expected)
        issues, conditions = self.direct(fixture(warehouse="A", ucr="B"))
        self.assertEqual(issues, [])
        self.assertEqual([(c["path"], c["rules"], c["source_pages"])
                          for c in conditions],
                         [(WAREHOUSE_PATH, [lexical.R1250], [132]),
                          (UCR_PATH, [lexical.R939], [140])])

    def test_warehouse_ascii_space_is_lexically_valid_without_trim(self):
        for raw in (" ", " " * 35, " A ", "!~", "A" * 35):
            with self.subTest(raw=repr(raw)):
                issues, conditions = self.direct(fixture(warehouse=raw))
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]["status"], "constraint")
                self.assertEqual(conditions[0]["source_pages"], [132])
        # This local lexical verdict does not remove any separate structural
        # requiredness or establish a meaningful warehouse identity.

    def test_warehouse_forbidden_characters_and_length_are_separate(self):
        for raw in ("A\tB", "A\nB", "A\rB", "A\x00B", "A\x7fB",
                    "Ž", "🙂", "A\u00a0B"):
            with self.subTest(raw=repr(raw)):
                issues, conditions = self.direct(fixture(warehouse=raw))
                self.assertEqual([(i["path"], i["rules"], i["source_pages"])
                                  for i in issues],
                                 [(WAREHOUSE_PATH, [lexical.R1250], [132])])
                self.assertEqual(conditions[0]["status"], "constraint")
        issues, _ = self.direct(fixture(warehouse="A" * 36))
        self.assertEqual(issues, [])  # Existing maxLength issue owns this.

    def test_ucr_edges_internal_spaces_and_length_boundaries(self):
        for raw in ("A", "AB", "A B", "A  B", "A" * 35, "!~"):
            with self.subTest(valid=repr(raw)):
                issues, conditions = self.direct(fixture(ucr=raw))
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]["status"], "constraint")
        for raw in (" A", "A ", " A ", " ", "A\tB", "A\nB", "A\rB",
                    "A\x7fB", "AŽ", "🙂"):
            with self.subTest(invalid=repr(raw)):
                issues, conditions = self.direct(fixture(ucr=raw))
                self.assertEqual([(i["path"], i["rules"], i["source_pages"])
                                  for i in issues],
                                 [(UCR_PATH, [lexical.R939], [140])])
                self.assertEqual(conditions[0]["status"], "constraint")
        self.assertEqual(self.direct(fixture(ucr="A" * 36))[0], [])

    def test_missing_and_empty_values_do_not_duplicate_requiredness(self):
        self.assertEqual(self.direct(fixture()), ([], []))
        self.assertEqual(self.direct(fixture(warehouse="", ucr="")), ([], []))
        tree = fixture(warehouse="", ucr="")
        warehouse = actual_parts(tree)[0][0]
        warehouse["children"] = [c for c in warehouse["children"]
                                 if c["tag"] != "identifier"]
        self.assertEqual(self.direct(tree), ([], []))

    def test_repeated_items_and_duplicate_sources_are_indexed_pending(self):
        tree = fixture(warehouse="A", ucr="B")
        shipment = rows(tree, "GoodsShipment")[0]
        shipment["children"].append(deepcopy(actual_parts(tree)[1][0]))
        issues, conditions = self.direct(tree)
        self.assertEqual(issues, [])
        self.assertEqual([c["path"] for c in conditions],
                         [WAREHOUSE_PATH, UCR_PATH,
                          UCR_PATH.replace("GoodsItem[1]", "GoodsItem[2]")])
        self.assertTrue(all(c["status"] == "constraint" for c in conditions))
        tree = fixture(warehouse="A", ucr="B")
        warehouse, item = actual_parts(tree)[0][0], actual_parts(tree)[1][0]
        warehouse["children"].append({"tag": "identifier", "text": "C",
                                      "children": []})
        item["children"].append({"tag": "referenceNumberUCR", "text": "D",
                                 "children": []})
        issues, conditions = self.direct(tree)
        self.assertEqual(issues, [])
        self.assertEqual([c["status"] for c in conditions], ["pending"] * 4)
        self.assertTrue(all(c["source_pages"] == [] for c in conditions))
        self.assertEqual([c["path"] for c in conditions],
                         [WAREHOUSE_PATH,
                          WAREHOUSE_PATH.replace("identifier[1]", "identifier[2]"),
                          UCR_PATH,
                          UCR_PATH.replace("referenceNumberUCR[1]",
                                           "referenceNumberUCR[2]")])

    def test_rule_schema_ancestor_and_duplicate_group_drift_pending(self):
        for change, expected in (
            ("r1250", {lexical.R1250}),
            ("r939", {lexical.R939}),
            ("warehouse_facet", {lexical.R1250}),
            ("warehouse_page", {lexical.R1250}),
            ("ucr_facet", {lexical.R939}),
            ("ucr_rules", {lexical.R939}),
            ("warehouse_group", {lexical.R1250}),
            ("item_group", {lexical.R939}),
            ("duplicate_schema", {lexical.R1250}),
            ("root_page", {lexical.R1250, lexical.R939}),
            ("record_type", {lexical.R1250, lexical.R939}),
        ):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                warehouse, item = schema_parts(spec)
                identifier = rows(warehouse, "identifier")[0]
                ucr = rows(item, "referenceNumberUCR")[0]
                if change in ("r1250", "r939"):
                    spec["rules"][change.upper() + "LT"] += " changed"
                elif change == "warehouse_facet": identifier["facets"]["pattern"] = []
                elif change == "warehouse_page": identifier["source_page"] = 999
                elif change == "ucr_facet": ucr["facets"]["pattern"] = []
                elif change == "ucr_rules": ucr["rules"] = []
                elif change == "warehouse_group": warehouse["max"] = 2
                elif change == "item_group": item["max"] = 1000
                elif change == "duplicate_schema": warehouse["children"].append(
                    deepcopy(identifier))
                elif change == "root_page": spec["tree"]["source_page"] = True
                else: spec["record_type"] = "IM"
                issues, conditions = self.direct(fixture(warehouse="A", ucr="B"), spec)
                self.assertEqual(issues, [])
                affected = [c for c in conditions if c["rules"][0] in expected]
                self.assertEqual({c["rules"][0] for c in affected}, expected)
                self.assertTrue(all(c["status"] == "pending" and
                                    c["source_pages"] == [] for c in affected))

    def test_prior_issues_unchanged_and_no_clock(self):
        class PoisonClock:
            @staticmethod
            def today(): raise AssertionError("no local date")

            @staticmethod
            def now(): raise AssertionError("no local date")

        prior = [{"path": WAREHOUSE_PATH, "message": "generic maxLength"}]
        with patch.dict(vars(lexical), {"date": PoisonClock, "datetime": PoisonClock}):
            issues, conditions = self.direct(
                fixture(warehouse="A" * 36, ucr=" A"), existing_issues=prior)
        self.assertEqual(prior[0]["message"], "generic maxLength")
        self.assertEqual([i["rules"] for i in issues], [[lexical.R939]])
        self.assertEqual(len(conditions), 2)

    def test_foreign_profile_no_ie515_obligation(self):
        self.assertEqual(lexical.validate_reference_warehouse_format(
            {"id": "other"}, {}),
            ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
