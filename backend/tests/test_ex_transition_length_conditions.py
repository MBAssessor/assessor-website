"""Pending-only R911/R925/R931 limits on actually supplied IE515 text."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_transition_length_validation as lengths


SPEC = profile("ex-ie515-3.10")
ITEM = "Declaration/GoodsShipment[1]/GoodsItem[1]"
DESCRIPTION = ITEM + "/descriptionOfGoods[1]"
MARKS = ITEM + "/Packaging[1]/shippingMarks[1]"
INFO = ITEM + "/AdditionalInformation[1]/text[1]"


def goods(tree):
    return rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[0]


def field(parent, tag, raw):
    target = rows(parent, tag)
    if target:
        target[0]["text"] = raw
    else:
        parent["children"].append({"tag": tag, "text": raw, "children": []})


def fixture(*, description=None, marks=None, info=None):
    tree = blank(SPEC["tree"])
    item = goods(tree)
    if description is not None:
        field(item, "descriptionOfGoods", description)
    if marks is not None:
        field(rows(item, "Packaging")[0], "shippingMarks", marks)
    if info is not None:
        schema_item = rows(rows(SPEC["tree"], "GoodsShipment")[0], "GoodsItem")[0]
        schema_info = rows(schema_item, "AdditionalInformation")[0]
        occurrence = blank(schema_info)
        field(occurrence, "text", info)
        item["children"].append(occurrence)
    return tree


class TransitionLengthConditionsTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        before, spec_before = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("no DB query")):
            issues, conditions, coverage = lengths.validate_transition_length_conditions(
                spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(spec, spec_before)
        self.assertEqual(issues, [])
        self.assertEqual(coverage["rules"], [lengths.R911, lengths.R925, lengths.R931])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(row["status"] == "pending" for row in conditions))
        return conditions

    def test_literal_bindings_and_all_three_long_values(self):
        self.assertEqual(lengths._bindings(SPEC)[0],
                         {lengths.R911: True, lengths.R925: True, lengths.R931: True})
        for rule in (lengths.R911, lengths.R925, lengths.R931):
            self.assertEqual(sha256(SPEC["rules"][rule].encode()).hexdigest(),
                             lengths.RULE_SHA256[rule])
        conditions = self.direct(fixture(description="A" * 281, marks="B" * 43,
                                         info="C" * 71))
        self.assertEqual([(row["path"], row["rules"], row["source_pages"])
                          for row in conditions],
                         [(DESCRIPTION, [lengths.R911], [141]),
                          (MARKS, [lengths.R925], [149]),
                          (INFO, [lengths.R931], [143])])
        self.assertTrue(all("TPendDate" in row["reason"] for row in conditions))

    def test_exact_and_shorter_bound_values_create_no_condition_or_pass(self):
        self.assertEqual(self.direct(fixture(description="A" * 280,
                                             marks="B" * 42, info="C" * 70)), [])
        self.assertEqual(self.direct(fixture(description="a", marks="b", info="c")), [])
        self.assertEqual(self.direct(fixture(description="", marks="", info="")), [])
        self.assertEqual(self.direct(fixture()), [])
        self.assertEqual(self.direct(fixture(description="A" * 281,
                                             marks="B" * 42, info="C" * 70))[0]["path"],
                         DESCRIPTION)

    def test_raw_unicode_and_whitespace_lengths_are_not_normalized(self):
        self.assertEqual(self.direct(fixture(description="🙂" * 280,
                                             marks=" " * 42, info="\t" * 70)), [])
        conditions = self.direct(fixture(description="🙂" * 281,
                                         marks=" " * 43, info="\t" * 71))
        self.assertEqual([row["path"] for row in conditions],
                         [DESCRIPTION, MARKS, INFO])

    def test_repeated_goods_packaging_and_information_keep_exact_indices(self):
        tree = fixture(description="A" * 281, marks="B" * 43, info="C" * 71)
        first = goods(tree)
        first["children"].append(deepcopy(rows(first, "Packaging")[0]))
        first["children"].append(deepcopy(rows(first, "AdditionalInformation")[0]))
        rows(tree, "GoodsShipment")[0]["children"].append(deepcopy(first))
        paths = [row["path"] for row in self.direct(tree)]
        self.assertEqual(len(paths), 10)
        self.assertIn(DESCRIPTION.replace("GoodsItem[1]", "GoodsItem[2]"), paths)
        self.assertIn(MARKS.replace("Packaging[1]", "Packaging[2]"), paths)
        self.assertIn(INFO.replace("AdditionalInformation[1]", "AdditionalInformation[2]"),
                      paths)
        self.assertTrue(all(row["source_pages"] for row in self.direct(tree)))

    def test_optional_group_absent_and_duplicated_leaf_are_distinct(self):
        tree = fixture(description="short", marks="", info=None)
        self.assertEqual(self.direct(tree), [])
        package = rows(goods(tree), "Packaging")[0]
        package["children"].append({"tag": "shippingMarks", "text": "short",
                                    "children": []})
        conditions = self.direct(tree)
        self.assertEqual([row["path"] for row in conditions],
                         [MARKS.replace("[1]", "[1]", 1).removesuffix("[1]") + "[2]"])
        self.assertEqual(conditions[0]["source_pages"], [])
        field(package, "shippingMarks", "short")
        rows(package, "shippingMarks")[0]["text"] = "entered"
        self.assertEqual([row["source_pages"] for row in self.direct(tree)], [[], []])

    def test_malformed_raw_and_existing_issue_remain_pending_without_mutation(self):
        tree = fixture(description="A" * 281, marks="B" * 43, info="C" * 71)
        item = goods(tree)
        rows(item, "descriptionOfGoods")[0]["text"] = "\ud800"
        rows(rows(item, "Packaging")[0], "shippingMarks")[0]["text"] = 12
        rows(rows(item, "AdditionalInformation")[0], "text")[0]["text"] = "\x00"
        prior = [{"path": DESCRIPTION, "message": "existing generic issue"}]
        conditions = self.direct(tree, existing_issues=prior,
                                 unavailable_lists=["snapshot"])
        self.assertEqual([row["source_pages"] for row in conditions], [[], [], []])
        self.assertEqual(prior, [{"path": DESCRIPTION,
                                  "message": "existing generic issue"}])

    def test_rule_field_and_ancestor_drift_never_suppress_short_supplied_values(self):
        for change, affected in (
            ("r911", {DESCRIPTION}),
            ("r925", {MARKS}),
            ("r931", {INFO}),
            ("description_facet", {DESCRIPTION}),
            ("marks_rules", {MARKS}),
            ("text_page", {INFO}),
            ("packaging_ancestor", {MARKS}),
            ("information_ancestor", {INFO}),
            ("duplicate_description_schema", {DESCRIPTION}),
            ("record_type", {DESCRIPTION, MARKS, INFO}),
            ("bool_root_page", {DESCRIPTION, MARKS, INFO}),
        ):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                root = spec["tree"]
                item = rows(rows(root, "GoodsShipment")[0], "GoodsItem")[0]
                description = rows(item, "descriptionOfGoods")[0]
                packaging = rows(item, "Packaging")[0]
                marks = rows(packaging, "shippingMarks")[0]
                information = rows(item, "AdditionalInformation")[0]
                info_text = rows(information, "text")[0]
                if change in ("r911", "r925", "r931"):
                    spec["rules"][getattr(lengths, change.upper())] += " changed"
                elif change == "description_facet": description["facets"]["maxLength"] = "500"
                elif change == "marks_rules": marks["rules"] = []
                elif change == "text_page": info_text["source_page"] = 999
                elif change == "packaging_ancestor": packaging["max"] = 100
                elif change == "information_ancestor": information["status"] = "R"
                elif change == "duplicate_description_schema": item["children"].append(
                    deepcopy(description))
                elif change == "record_type": spec["record_type"] = "IM"
                else: root["source_page"] = True
                conditions = self.direct(fixture(description="a", marks="b", info="c"),
                                         spec)
                self.assertEqual({row["path"] for row in conditions}, affected)
                self.assertTrue(all(row["source_pages"] == [] for row in conditions))

    def test_no_local_clock_or_transition_activation(self):
        class PoisonClock:
            @staticmethod
            def today():
                raise AssertionError("not customs validationDate")

            @staticmethod
            def now():
                raise AssertionError("not customs validationDate")

        with patch.dict(vars(lengths), {"date": PoisonClock, "datetime": PoisonClock}):
            conditions = self.direct(fixture(description="x" * 281,
                                             marks="y" * 43, info="z" * 71))
        self.assertEqual(len(conditions), 3)
        self.assertTrue(all(row["status"] == "pending" for row in conditions))

    def test_foreign_profile_no_ie515_obligation(self):
        self.assertEqual(lengths.validate_transition_length_conditions({"id": "other"}, {}),
                         ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
