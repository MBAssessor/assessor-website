"""R731/R1236 office conditions remain explicit without trusted context."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_office_context_validation as offices


SPEC = profile("ex-ie515-3.10")
EXPORT = "Declaration/CustomsOfficeOfExport[1]/referenceNumber[1]"
PRESENTATION = "Declaration/CustomsOfficeOfPresentation[1]/referenceNumber[1]"
EXIT = "Declaration/CustomsOfficeOfExit[1]/referenceNumber[1]"


def set_raw(parent, tag, raw):
    found = rows(parent, tag)
    if found:
        found[0]["text"] = raw
    else:
        parent["children"].append({"tag": tag, "text": raw, "children": []})


def fixture(*, export="LT123456", presentation="LT123456", exit_office="LT123456",
            procedure="31"):
    tree = blank(SPEC["tree"])
    for tag, raw in (("CustomsOfficeOfExport", export),
                     ("CustomsOfficeOfPresentation", presentation),
                     ("CustomsOfficeOfExit", exit_office)):
        if raw is not None:
            set_raw(rows(tree, tag)[0], "referenceNumber", raw)
    goods = rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[0]
    if procedure is not None:
        set_raw(rows(goods, "Procedure")[0], "requestedProcedure", procedure)
    return tree


class OfficeContextConditionsTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        original, profile_original = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("office context must not query DB")):
            issues, conditions, coverage = offices.validate_office_context_conditions(
                spec, tree, **kwargs)
        self.assertEqual(tree, original)
        self.assertEqual(spec, profile_original)
        self.assertEqual(issues, [])
        self.assertEqual(coverage["rules"], [offices.R731, offices.R1236])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(c["status"] == "pending" for c in conditions))
        return conditions

    def test_literal_definitions_and_all_target_source_bindings(self):
        for rule in (offices.R731, offices.R1236):
            self.assertEqual(sha256(SPEC["rules"][rule].encode()).hexdigest(),
                             offices.RULE_SHA256[rule])
        self.assertEqual(offices._bindings(SPEC)[:2], (True, True))
        conditions = self.direct(fixture())
        self.assertEqual([(c["path"], c["rules"], c["source_pages"], c["de"])
                          for c in conditions],
                         [(EXPORT, [offices.R731], [129], "17 02 001 000"),
                          (PRESENTATION, [offices.R1236], [129], "17 09 001 000"),
                          (EXIT, [offices.R1236], [128], "17 01 001 000")])
        self.assertIn("94LT", conditions[0]["reason"])
        self.assertIn("31", conditions[1]["reason"])
        self.assertIn("COL", conditions[2]["reason"])

    def test_unentered_targets_do_not_create_requiredness(self):
        self.assertEqual(self.direct(fixture(export="", presentation="", exit_office="")), [])
        self.assertEqual([c["path"] for c in self.direct(fixture(
            export=None, presentation="LT123456", exit_office=None))], [PRESENTATION])
        self.assertEqual([c["path"] for c in self.direct(fixture(
            export="LT123456", presentation="", exit_office=""))], [EXPORT])

    def test_non31_syntax_does_not_prove_dated_code_membership(self):
        for raw in ("10", "30", "40", "99"):
            with self.subTest(raw=raw):
                conditions = self.direct(fixture(procedure=raw))
                self.assertEqual([c["path"] for c in conditions],
                                 [EXPORT, PRESENTATION, EXIT])
                self.assertIn("446COM", conditions[1]["reason"])

    def test_any_item_31_and_unknown_source_retain_both_r1236_targets(self):
        for first, second in (("30", "31"), ("31", "30"), ("31", "bad")):
            with self.subTest(first=first, second=second):
                tree = fixture(procedure=first)
                shipment = rows(tree, "GoodsShipment")[0]
                goods = rows(shipment, "GoodsItem")[0]
                second_goods = deepcopy(goods)
                set_raw(rows(second_goods, "Procedure")[0], "requestedProcedure", second)
                shipment["children"].append(second_goods)
                conditions = self.direct(tree)
                self.assertEqual([c["path"] for c in conditions],
                                 [EXPORT, PRESENTATION, EXIT])

    def test_unknown_invalid_duplicate_or_unavailable_trigger_stays_pending(self):
        for raw in (None, "", " ", "3１", "AA", "311", 31):
            with self.subTest(raw=raw):
                conditions = self.direct(fixture(procedure=raw))
                self.assertEqual([c["path"] for c in conditions],
                                 [EXPORT, PRESENTATION, EXIT])
                self.assertIn("nepatvirtintas", conditions[1]["reason"])
        tree = fixture(procedure="30")
        goods = rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[0]
        procedure = rows(goods, "Procedure")[0]
        procedure["children"].append(deepcopy(rows(procedure, "requestedProcedure")[0]))
        self.assertEqual(len(self.direct(tree)), 3)
        prior = [{"path": ("Declaration/GoodsShipment[1]/GoodsItem[1]/Procedure[1]"
                          "/requestedProcedure[1]"), "message": "prior format issue"}]
        self.assertEqual(len(self.direct(fixture(procedure="30"), existing_issues=prior)), 3)
        self.assertEqual(len(self.direct(fixture(procedure="30"),
                                         unavailable_lists=["446COM"])), 3)
        self.assertEqual(len(self.direct(fixture(procedure="30"),
                                         unavailable_lists=["snapshot"])), 3)

    def test_raw_offices_equality_and_30500_do_not_infer_exception_or_failure(self):
        tree = fixture(export="?", presentation="LT000001", exit_office="LT000001")
        shipment = rows(tree, "GoodsShipment")[0]
        shipment["children"].append({"tag": "AdditionalInformation", "text": "",
                                     "children": [{"tag": "code", "text": "30500",
                                                   "children": []}]})
        prior = [{"path": PRESENTATION, "message": "prior invalid reference"}]
        conditions = self.direct(tree, existing_issues=prior,
                                 unavailable_lists=["COL", "518COM", "94LT"])
        self.assertEqual([c["path"] for c in conditions], [EXPORT, PRESENTATION, EXIT])
        self.assertTrue(all(c["status"] == "pending" for c in conditions))
        self.assertEqual(prior, [{"path": PRESENTATION,
                                  "message": "prior invalid reference"}])

    def test_duplicate_target_occurrences_keep_pending_without_source_page(self):
        tree = fixture()
        office = rows(tree, "CustomsOfficeOfPresentation")[0]
        office["children"].append(deepcopy(rows(office, "referenceNumber")[0]))
        conditions = self.direct(tree)
        presentation = [c for c in conditions if "CustomsOfficeOfPresentation" in c["path"]]
        self.assertEqual([c["source_pages"] for c in presentation], [[], []])
        self.assertEqual([c["path"] for c in presentation],
                         [PRESENTATION, PRESENTATION.removesuffix("[1]") + "[2]"])

    def test_rule_target_source_and_ancestor_drift_claim_no_field_pages(self):
        for change, affected in (
            ("r731", {EXPORT}),
            ("r1236", {PRESENTATION, EXIT}),
            ("export_list", {EXPORT}),
            ("presentation_rules", {PRESENTATION, EXIT}),
            ("exit_page", {PRESENTATION, EXIT}),
            ("requested_rules", {PRESENTATION, EXIT}),
            ("procedure_ancestor", {PRESENTATION, EXIT}),
            ("duplicate_requested", {PRESENTATION, EXIT}),
            ("record_type", {EXPORT, PRESENTATION, EXIT}),
            ("bool_root_page", {EXPORT, PRESENTATION, EXIT}),
        ):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                root = spec["tree"]
                export = rows(rows(root, "CustomsOfficeOfExport")[0], "referenceNumber")[0]
                presentation = rows(rows(root, "CustomsOfficeOfPresentation")[0],
                                    "referenceNumber")[0]
                exit_ref = rows(rows(root, "CustomsOfficeOfExit")[0], "referenceNumber")[0]
                goods = rows(rows(root, "GoodsShipment")[0], "GoodsItem")[0]
                procedure = rows(goods, "Procedure")[0]
                requested = rows(procedure, "requestedProcedure")[0]
                if change == "r731": spec["rules"][offices.R731] += " changed"
                elif change == "r1236": spec["rules"][offices.R1236] += " changed"
                elif change == "export_list": export["codelist"] = "other"
                elif change == "presentation_rules": presentation["rules"] = []
                elif change == "exit_page": exit_ref["source_page"] = 999
                elif change == "requested_rules": requested["rules"] = []
                elif change == "procedure_ancestor": procedure["max"] = 2
                elif change == "duplicate_requested": procedure["children"].append(
                    deepcopy(requested))
                elif change == "record_type": spec["record_type"] = "IM"
                else: root["source_page"] = True
                conditions = self.direct(fixture(), spec)
                self.assertEqual({c["path"] for c in conditions if c["source_pages"] == []},
                                 affected)

    def test_foreign_profile_does_not_inherit_ie515_rules(self):
        self.assertEqual(offices.validate_office_context_conditions({"id": "other"}, {}),
                         ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
