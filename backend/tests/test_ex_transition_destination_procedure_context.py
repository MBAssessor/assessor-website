"""Pending-only R742/R912 destination and procedure context."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_transition_destination_procedure_context as context


SPEC = profile("ex-ie515-3.10")
ITEM = "Declaration/GoodsShipment[1]/GoodsItem[1]"


def schema_item(spec=SPEC):
    return rows(rows(spec["tree"], "GoodsShipment")[0], "GoodsItem")[0]


def goods(tree):
    return rows(rows(tree, "GoodsShipment")[0], "GoodsItem")


def set_field(parent, tag, raw):
    existing = rows(parent, tag)
    if existing:
        existing[0]["text"] = raw
    else:
        parent["children"].append({"tag": tag, "text": raw, "children": []})


def fixture(*, selector="EX", countries=(), procedures=()):
    tree = blank(SPEC["tree"])
    if selector is not None:
        set_field(tree, "declarationType", selector)
    shipment = rows(tree, "GoodsShipment")[0]
    first = rows(shipment, "GoodsItem")[0]
    for index in range(max(len(countries), len(procedures), 1)):
        item = first if index == 0 else blank(schema_item())
        if index > 0:
            shipment["children"].append(item)
        if index < len(countries) and countries[index] is not None:
            set_field(item, "countryOfDestination", countries[index])
        if index < len(procedures) and procedures[index] is not None:
            group = rows(item, "Procedure")[0]
            set_field(group, "requestedProcedure", procedures[index])
    return tree


class TransitionDestinationProcedureContextTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        before, spec_before = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("no DB query")):
            issues, conditions, coverage = (
                context.validate_transition_destination_procedure_context(
                    spec, tree, **kwargs))
        self.assertEqual(tree, before)
        self.assertEqual(spec, spec_before)
        self.assertEqual(issues, [])
        self.assertEqual(coverage["rules"], [context.R742, context.R912])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(c["status"] == "pending" for c in conditions))
        return conditions

    def test_literal_and_exact_schema_bindings(self):
        bound, _ = context._bindings(SPEC)
        self.assertEqual(bound, {context.R742: True, context.R912: True})
        for rule, digest in context.RULE_SHA256.items():
            self.assertEqual(sha256(SPEC["rules"][rule].encode()).hexdigest(), digest)
        found = self.direct(fixture(countries=("AD", "QQ"), procedures=("76", "10")))
        self.assertEqual([(c["path"], c["rules"], c["source_pages"])
                          for c in found],
                         [(ITEM.replace("GoodsItem[1]", "GoodsItem[2]") +
                           "/countryOfDestination[1]", [context.R742], [140]),
                          (ITEM + "/Procedure[1]/requestedProcedure[1]",
                           [context.R912], [142])])

    def test_missing_optional_country_and_actual_single_or_equal_values(self):
        self.assertEqual(self.direct(fixture(countries=(), procedures=("10",))), [])
        self.assertEqual(self.direct(fixture(countries=("ZZ",), procedures=("10",))), [])
        self.assertEqual(self.direct(fixture(countries=("ZZ", "ZZ"),
                                             procedures=("10", "10"))), [])
        self.assertEqual(self.direct(fixture(countries=(None, "DE"),
                                             procedures=("10", "10"))), [])

    def test_explicit_inclusions_exclusions_and_unknown_distinct_countries(self):
        for pair, affected in (
            (("AD", "DE"), ()),
            (("QQ", "QR"), ()),
            (("AD", "QQ"), (2,)),
            (("AD", "ZZ"), (2,)),
            (("QQ", "ZZ"), (1, 2)),
            (("ZZ", "YY"), (1, 2)),
            (("SM", "QV"), (2,)),
            (("IT", "QQ"), (2,)),
        ):
            with self.subTest(countries=pair):
                found = self.direct(fixture(countries=pair, procedures=("10", "10")))
                self.assertEqual([c["path"] for c in found],
                                 [ITEM.replace("GoodsItem[1]", f"GoodsItem[{index}]") +
                                  "/countryOfDestination[1]" for index in affected])
                self.assertTrue(all(c["source_pages"] == [140] for c in found))
        # Source-listed values are membership facts only for R742's explicit
        # inclusions/exclusions; an ordinary 419COM-looking value remains unknown.
        self.assertEqual(self.direct(fixture(countries=("AD", "AD"))), [])

    def test_known_ex_co_postsets_and_unknown_selector(self):
        for selector, allowed, outside in (
            ("EX", ("10", "11", "21", "22", "23", "31"), ("76", "77", "99")),
            ("CO", ("10", "76", "77"), ("11", "21", "31", "99")),
        ):
            for procedure in allowed:
                with self.subTest(selector=selector, allowed=procedure):
                    self.assertEqual(self.direct(fixture(selector=selector,
                                                         procedures=(procedure,))), [])
            for procedure in outside:
                with self.subTest(selector=selector, outside=procedure):
                    found = self.direct(fixture(selector=selector,
                                                procedures=(procedure,)))
                    self.assertEqual([(c["path"], c["rules"], c["source_pages"])
                                      for c in found],
                                     [(ITEM + "/Procedure[1]/requestedProcedure[1]",
                                       [context.R912], [142])])
        self.assertEqual(self.direct(fixture(selector="ZZ", procedures=("10",))), [])
        found = self.direct(fixture(selector="ZZ", procedures=("21",)))
        self.assertEqual(found[0]["source_pages"], [])
        self.assertEqual(found[0]["rules"], [context.R912])
        self.assertEqual(self.direct(fixture(selector="EX", procedures=(None,))), [])

    def test_malformed_and_duplicate_supplied_sources_fail_closed(self):
        tree = fixture(countries=("AD",), procedures=("10",))
        item = goods(tree)[0]
        item["children"].append({"tag": "countryOfDestination", "text": "QQ",
                                 "children": []})
        rows(item, "Procedure")[0]["children"].append(
            {"tag": "requestedProcedure", "text": "10", "children": []})
        found = self.direct(tree)
        self.assertEqual([c["source_pages"] for c in found], [[], [], [], []])
        self.assertEqual([c["rules"] for c in found],
                         [[context.R742], [context.R742], [context.R912], [context.R912]])
        tree = fixture(countries=("QQ",), procedures=("10",))
        tree["children"].append({"tag": "declarationType", "text": "CO",
                                 "children": []})
        found = self.direct(tree)
        self.assertEqual([(c["rules"], c["source_pages"]) for c in found],
                         [([context.R912], [])])
        tree = fixture(countries=("A ", "QQ"), procedures=("1e", "10"))
        found = self.direct(tree)
        self.assertEqual({c["rules"][0] for c in found}, {context.R742, context.R912})
        self.assertTrue(all(c["source_pages"] == [] for c in found))

    def test_rule_field_ancestor_and_record_type_drift_without_source_pages(self):
        for change, affected in (
            ("r742", {context.R742}),
            ("r912", {context.R912}),
            ("country_facet", {context.R742}),
            ("country_page", {context.R742}),
            ("duplicate_country_schema", {context.R742}),
            ("selector_facets", {context.R912}),
            ("requested_rules", {context.R912}),
            ("procedure_ancestor", {context.R912}),
            ("item_ancestor", {context.R742, context.R912}),
            ("root_page", {context.R742, context.R912}),
            ("record_type", {context.R742, context.R912}),
        ):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                item = schema_item(spec)
                country = rows(item, "countryOfDestination")[0]
                procedure = rows(item, "Procedure")[0]
                request = rows(procedure, "requestedProcedure")[0]
                if change in ("r742", "r912"):
                    spec["rules"][change.upper() + "LT"] += " changed"
                elif change == "country_facet": country["facets"]["length"] = "3"
                elif change == "country_page": country["source_page"] = 999
                elif change == "duplicate_country_schema": item["children"].append(deepcopy(country))
                elif change == "selector_facets": rows(spec["tree"], "declarationType")[0]["facets"] = {}
                elif change == "requested_rules": request["rules"] = []
                elif change == "procedure_ancestor": procedure["max"] = 2
                elif change == "item_ancestor": item["max"] = 1000
                elif change == "root_page": spec["tree"]["source_page"] = True
                else: spec["record_type"] = "IM"
                found = self.direct(fixture(countries=("ZZ",),
                                            procedures=("10",)), spec)
                self.assertEqual({c["rules"][0] for c in found}, affected)
                self.assertTrue(all(c["source_pages"] == [] for c in found))

    def test_no_clock_or_query_and_prior_issues_unchanged(self):
        class PoisonClock:
            @staticmethod
            def today(): raise AssertionError("not customs validationDate")

            @staticmethod
            def now(): raise AssertionError("not customs validationDate")

        prior = [{"path": ITEM + "/countryOfDestination[1]", "message": "419COM"}]
        with patch.dict(vars(context), {"date": PoisonClock, "datetime": PoisonClock}):
            found = self.direct(fixture(countries=("AD", "QQ"),
                                        procedures=("76", "10")),
                                existing_issues=prior, unavailable_lists=["491COM"])
        self.assertEqual(len(found), 2)
        self.assertEqual(prior[0]["message"], "419COM")

    def test_foreign_profile_no_ie515_obligation(self):
        self.assertEqual(context.validate_transition_destination_procedure_context(
            {"id": "other"}, {}),
            ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
