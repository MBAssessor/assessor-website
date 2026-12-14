"""Entered R966/R973 dates remain pending without customs validation time."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_date_context_validation as dates


SPEC = profile("ex-ie515-3.10")
ROOT_PATH = "Declaration/dateAndTimeOfPresentationOfGoods[1]"
SHIP_PATH = "Declaration/GoodsShipment[1]/dateOfAcceptance[1]"
ITEM_PATH = "Declaration/GoodsShipment[1]/GoodsItem[1]/dateOfAcceptance[1]"


def node(tag, text=""):
    return {"tag": tag, "text": text, "children": []}


def fixture(*, root=None, shipment=None, item=None):
    tree = blank(SPEC["tree"])
    ship = rows(tree, "GoodsShipment")[0]
    goods = rows(ship, "GoodsItem")[0]
    for parent, raw in ((tree, root), (ship, shipment), (goods, item)):
        if raw is not None:
            tag = "dateAndTimeOfPresentationOfGoods" if parent is tree else "dateOfAcceptance"
            existing = rows(parent, tag)
            if len(existing) == 1:
                existing[0]["text"] = raw
            else:
                parent["children"].append(node(tag, raw))
    return tree


class DateContextConditionsTests(unittest.TestCase):
    def check(self, tree, spec=SPEC, **kwargs):
        before, spec_before = deepcopy(tree), deepcopy(spec)
        issues, conditions, coverage = dates.validate_date_context_conditions(
            spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(spec, spec_before)
        self.assertEqual(issues, [])
        self.assertEqual(coverage["rules"], ["R966LT", "R973LT"])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(item["status"] == "pending" for item in conditions))
        return conditions

    def test_literal_rules_and_all_three_bound_supplied_fields(self):
        for rule in (dates.R966, dates.R973):
            self.assertEqual(sha256(SPEC["rules"][rule].encode("utf-8")).hexdigest(),
                             dates.RULE_SHA256[rule])
        spec_ship = rows(SPEC["tree"], "GoodsShipment")[0]
        ship_date = rows(spec_ship, "dateOfAcceptance")[0]
        self.assertEqual(ship_date["rules"], ["R965LT"])
        self.assertIn("R966LT", ship_date["description"])
        conditions = self.check(fixture(root="2099-01-01T10:00:00Z",
                                        shipment="2020-01-01T00:00:00Z",
                                        item="2099-01-01T00:00:00Z"))
        self.assertEqual([(c["path"], c["rules"], c["source_pages"]) for c in conditions],
                         [(ROOT_PATH, ["R973LT"], [125]),
                          (SHIP_PATH, ["R966LT"], [129]),
                          (ITEM_PATH, ["R966LT"], [140])])
        self.assertTrue(all("validationDate" in c["reason"] for c in conditions))

    def test_missing_or_empty_optional_values_create_no_date_condition(self):
        self.assertEqual(self.check(fixture()), [])
        self.assertEqual(self.check(fixture(root="", shipment="", item="")), [])
        self.assertEqual([c["path"] for c in self.check(fixture(item="2020-01-01"))],
                         [ITEM_PATH])

    def test_invalid_raw_prior_issue_and_duplicate_occurrences_stay_pending(self):
        tree = fixture(root="not-a-date", shipment=" ", item="2099-99-99")
        prior = [{"path": ITEM_PATH, "message": "Existing generic format issue"}]
        self.assertEqual([c["path"] for c in self.check(tree, existing_issues=prior,
                                                       unavailable_lists=["snapshot"])],
                         [ROOT_PATH, SHIP_PATH, ITEM_PATH])
        self.assertEqual(prior, [{"path": ITEM_PATH,
                                  "message": "Existing generic format issue"}])
        ship = rows(tree, "GoodsShipment")[0]
        ship["children"].append(node("dateOfAcceptance", "bad second date"))
        self.assertEqual([c["path"] for c in self.check(tree) if "/GoodsItem[" not in c["path"]],
                         [ROOT_PATH, SHIP_PATH,
                          "Declaration/GoodsShipment[1]/dateOfAcceptance[2]"])
        rows(ship, "dateOfAcceptance")[0]["text"] = 123
        self.assertEqual(self.check(tree)[1]["status"], "pending")

    def test_actual_second_goods_item_has_its_own_path(self):
        tree = fixture(item="2020-01-01T00:00:00Z")
        ship = rows(tree, "GoodsShipment")[0]
        second = deepcopy(rows(ship, "GoodsItem")[0])
        ship["children"].append(second)
        conditions = self.check(tree)
        self.assertEqual([c["path"] for c in conditions],
                         [ITEM_PATH, ITEM_PATH.replace("GoodsItem[1]", "GoodsItem[2]")])
        self.assertEqual([c["source_pages"] for c in conditions], [[140], [140]])

    def test_definition_and_each_schema_drift_do_not_claim_field_page(self):
        for change, affected in (
            ("r966", {SHIP_PATH, ITEM_PATH}),
            ("r973", {ROOT_PATH}),
            ("root_facet", {ROOT_PATH}),
            ("shipment_description", {SHIP_PATH}),
            ("shipment_rules", {SHIP_PATH}),
            ("item_page", {ITEM_PATH}),
            ("item_ancestor_max", {ITEM_PATH}),
            ("record_type", {ROOT_PATH, SHIP_PATH, ITEM_PATH}),
            ("root_bool_page", {ROOT_PATH, SHIP_PATH, ITEM_PATH}),
            ("duplicate_target_schema", {SHIP_PATH}),
        ):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                root = spec["tree"]
                ship = rows(root, "GoodsShipment")[0]
                item = rows(ship, "GoodsItem")[0]
                if change == "r966": spec["rules"][dates.R966] += " changed"
                elif change == "r973": spec["rules"][dates.R973] += " changed"
                elif change == "root_facet":
                    rows(root, "dateAndTimeOfPresentationOfGoods")[0]["facets"] = {"base": "date"}
                elif change == "shipment_description":
                    rows(ship, "dateOfAcceptance")[0]["description"] = "other"
                elif change == "shipment_rules": rows(ship, "dateOfAcceptance")[0]["rules"] = []
                elif change == "item_page": rows(item, "dateOfAcceptance")[0]["source_page"] = 999
                elif change == "item_ancestor_max": item["max"] = 1000
                elif change == "record_type": spec["record_type"] = "IM"
                elif change == "root_bool_page": root["source_page"] = True
                else: ship["children"].append(deepcopy(rows(ship, "dateOfAcceptance")[0]))
                conditions = self.check(fixture(root="a", shipment="b", item="c"), spec)
                self.assertEqual({c["path"] for c in conditions if c["source_pages"] == []},
                                 affected)

    def test_no_local_clock_comparison_or_automatic_pass(self):
        class PoisonClock:
            @staticmethod
            def today():
                raise AssertionError("local date is not customs validationDate")

            @staticmethod
            def now():
                raise AssertionError("local time is not customs validation time")

        with patch.dict(vars(dates), {"date": PoisonClock, "datetime": PoisonClock}):
            past = self.check(fixture(root="2000-01-01T00:00:00Z", item="2000-01-01"))
            future = self.check(fixture(root="2099-01-01T00:00:00Z", item="2099-01-01"))
        self.assertEqual([(c["path"], c["status"]) for c in past],
                         [(c["path"], c["status"]) for c in future])

    def test_other_profile_does_not_inherit_ie515_rule(self):
        self.assertEqual(dates.validate_date_context_conditions({"id": "other"}, {}),
                         ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
