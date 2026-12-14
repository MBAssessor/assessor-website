"""Exact R590 syntax over all thirteen IE515 trader identifier fields."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_trader_identifier_format as trader


SPEC = profile("ex-ie515-3.10")


def schema(path, spec=SPEC):
    node = spec["tree"]
    for tag in path.split("."):
        node = rows(node, tag)[0]
    return node


def put(tree, leaf, raw, *, indices=None):
    indices = indices or {}
    parent = tree
    actual = "Declaration"
    canonical = ""
    for tag in leaf.split("."):
        canonical = canonical + "." + tag if canonical else tag
        index = indices.get(canonical, 1)
        children = rows(parent, tag)
        while len(children) < index:
            parent["children"].append(blank(schema(canonical)))
            children = rows(parent, tag)
        parent = children[index - 1]
        actual += f"/{tag}[{index}]"
    parent["text"] = raw
    return actual


class TraderIdentifierFormatTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        before, spec_before = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("no DB query")):
            issues, conditions, coverage = trader.validate_trader_identifier_format(
                spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(spec, spec_before)
        self.assertEqual(coverage["rules"], [trader.RULE])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(c["status"] in ("constraint", "pending")
                            for c in conditions))
        self.assertTrue(all(i["kind"] == "conditional" for i in issues))
        return issues, conditions

    def test_literal_full_schema_and_thirteen_field_bindings(self):
        self.assertEqual(sha256(SPEC["rules"][trader.RULE].encode()).hexdigest(),
                         trader.RULE_SHA256)
        self.assertEqual(len(trader.LEAF_PAGE), 13)
        self.assertEqual(set(trader._bindings(SPEC)),
                         {trader.ROOT + "." + leaf for leaf in trader.LEAF_PAGE})
        self.assertTrue(all(trader._bindings(SPEC).values()))
        for suffix, expected in trader.NODE_SHA256.items():
            node = SPEC["tree"] if suffix == "" else schema(suffix)
            self.assertEqual(trader._node_digest(node), expected)

    def test_every_linked_path_reports_exact_occurrence_page_and_rule(self):
        for leaf, page in trader.LEAF_PAGE.items():
            with self.subTest(leaf=leaf):
                tree = blank(SPEC["tree"])
                path = put(tree, leaf, "lt1")
                issues, conditions = self.direct(tree)
                selected = [c for c in conditions if c["path"] == path]
                self.assertEqual(len(selected), 1)
                self.assertEqual((selected[0]["rules"], selected[0]["source_pages"],
                                  selected[0]["status"]),
                                 ([trader.RULE], [page], "constraint"))
                self.assertEqual([(i["path"], i["source_pages"]) for i in issues],
                                 [(path, [page])])

    def test_ascii_minimum_maximum_and_overlength_owned_by_generic(self):
        leaf = "GoodsShipment.GoodsItem.Consignee.identificationNumber"
        for raw in ("LT1", "AB!", "LT" + "A" * 15, "ZZ~"):
            with self.subTest(valid=raw):
                tree = blank(SPEC["tree"])
                put(tree, leaf, raw)
                issues, conditions = self.direct(tree)
                self.assertEqual(issues, [])
                self.assertEqual(len([c for c in conditions if c["status"] == "constraint"]), 1)
        tree = blank(SPEC["tree"])
        put(tree, leaf, "LT" + "A" * 16)
        self.assertEqual(self.direct(tree)[0], [])  # maxLength17 is generic.
        for raw in ("L", "LT", "1T1", "Lt1", "lt1", "LT ", "LT\t", "LT\n",
                    "LT\r", "LT\x7f", "LTŽ", "LT🙂", " L1", "LT\u00a0"):
            with self.subTest(invalid=repr(raw)):
                tree = blank(SPEC["tree"])
                path = put(tree, leaf, raw)
                issues, _ = self.direct(tree)
                self.assertEqual([i["path"] for i in issues], [path])

    def test_missing_optional_groups_and_empty_required_leaves_do_not_duplicate(self):
        self.assertEqual(self.direct(blank(SPEC["tree"])), ([], []))
        tree = blank(SPEC["tree"])
        put(tree, "Exporter.identificationNumber", "")
        put(tree, "GoodsShipment.GoodsItem.Authorisation.holderOfAuthorisation", "")
        self.assertEqual(self.direct(tree), ([], []))

    def test_repeated_groups_and_items_keep_exact_indices(self):
        tree = blank(SPEC["tree"])
        first = put(tree, "GoodsShipment.AdditionalSupplyChainActor.identificationNumber",
                    "lt1")
        second = put(tree, "GoodsShipment.AdditionalSupplyChainActor.identificationNumber",
                     "lt2", indices={"GoodsShipment.AdditionalSupplyChainActor": 2})
        third = put(tree, "GoodsShipment.GoodsItem.Authorisation.holderOfAuthorisation",
                    "lt3", indices={"GoodsShipment.GoodsItem": 2,
                                    "GoodsShipment.GoodsItem.Authorisation": 2})
        issues, conditions = self.direct(tree)
        self.assertEqual({issue["path"] for issue in issues}, {first, second, third})
        self.assertEqual([condition["source_pages"] for condition in conditions
                          if condition["path"] in (first, second, third)],
                         [[132], [132], [146]])

    def test_duplicate_leaf_or_singleton_ancestor_pending_without_page(self):
        leaf = "Exporter.identificationNumber"
        tree = blank(SPEC["tree"])
        first = put(tree, leaf, "lt1")
        exporter = rows(tree, "Exporter")[0]
        exporter["children"].append({"tag": "identificationNumber", "text": "lt2",
                                     "children": []})
        issues, conditions = self.direct(tree)
        self.assertEqual(issues, [])
        selected = [c for c in conditions if c["path"].startswith(first.rsplit("[", 1)[0])]
        self.assertEqual(len(selected), 2)
        self.assertTrue(all(c["status"] == "pending" and c["source_pages"] == []
                            for c in selected))
        tree = blank(SPEC["tree"])
        first = put(tree, leaf, "lt1")
        tree["children"].append(deepcopy(rows(tree, "Exporter")[0]))
        issues, conditions = self.direct(tree)
        self.assertEqual(issues, [])
        self.assertEqual([c["path"] for c in conditions if "Exporter" in c["path"]],
                         [first, first.replace("Exporter[1]", "Exporter[2]")])
        self.assertTrue(all(c["source_pages"] == [] for c in conditions
                            if "Exporter" in c["path"]))

    def test_each_leaf_facet_and_ancestor_drift_fail_closed(self):
        for leaf in trader.LEAF_PAGE:
            with self.subTest(leaf=leaf):
                spec = deepcopy(SPEC)
                schema(leaf, spec)["facets"]["pattern"] = ["other"]
                self.assertFalse(trader._bindings(spec)[trader.ROOT + "." + leaf])
                tree = blank(SPEC["tree"])
                path = put(tree, leaf, "lt1")
                issues, conditions = self.direct(tree, spec)
                self.assertEqual(issues, [])
                selected = [c for c in conditions if c["path"] == path]
                self.assertEqual((selected[0]["status"], selected[0]["source_pages"]),
                                 ("pending", []))
        for change in ("rule", "root", "shipment", "duplicate_schema", "record_type",
                       "extra_link", "duplicate_linked_path"):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                if change == "rule": spec["rules"][trader.RULE] += " changed"
                elif change == "root": spec["tree"]["source_page"] = True
                elif change == "shipment": schema("GoodsShipment", spec)["max"] = 2
                elif change == "duplicate_schema":
                    parent = schema("Exporter", spec)
                    parent["children"].append(deepcopy(rows(parent, "identificationNumber")[0]))
                elif change == "record_type": spec["record_type"] = "IM"
                else:
                    sibling = deepcopy(schema("Exporter.identificationNumber", spec))
                    sibling["path"] = (trader.ROOT + ".Exporter.identificationNumber"
                                       if change == "duplicate_linked_path" else
                                       trader.ROOT + ".Exporter.extraR590")
                    sibling["tag"] = "extraR590"
                    schema("Exporter", spec)["children"].append(sibling)
                target = ("GoodsShipment.AdditionalSupplyChainActor.identificationNumber"
                          if change == "shipment" else "Exporter.identificationNumber")
                self.assertFalse(trader._bindings(spec)[trader.ROOT + "." + target])

    def test_prior_issues_unchanged_and_no_clock(self):
        class PoisonClock:
            @staticmethod
            def today(): raise AssertionError("no local date")

            @staticmethod
            def now(): raise AssertionError("no local date")

        tree = blank(SPEC["tree"])
        path = put(tree, "Declarant.identificationNumber", "lt1")
        prior = [{"path": path, "message": "existing participant condition"}]
        with patch.dict(vars(trader), {"date": PoisonClock, "datetime": PoisonClock}):
            issues, conditions = self.direct(tree, existing_issues=prior)
        self.assertEqual(prior[0]["message"], "existing participant condition")
        self.assertEqual([issue["path"] for issue in issues], [path])
        self.assertTrue(all(c["status"] != "pass" for c in conditions))

    def test_foreign_profile_no_ie515_obligation(self):
        self.assertEqual(trader.validate_trader_identifier_format({"id": "other"}, {}),
                         ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
