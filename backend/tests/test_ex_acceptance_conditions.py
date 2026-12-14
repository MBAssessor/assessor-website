"""Exact local R965 presence branch; no acceptance-date or TP activation."""
import copy
import hashlib
import sqlite3
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.services.customs_forms import blank, inspect, profile
from app.services.ex_acceptance_validation import (
    RULE_SHA256, validate_acceptance_conditions,
)
from app.services.ex_goods_validation import rows


SPEC = profile("ex-ie515-3.10")
SOURCE = "Declaration/additionalDeclarationType[1]"
TARGET = "Declaration/GoodsShipment[1]/dateOfAcceptance[1]"


def node(tag, text="", children=None):
    return {"tag": tag, "text": text, "children": list(children or [])}


def fixture(additional="R", acceptance=None):
    tree = blank(SPEC["tree"])
    source = rows(tree, "additionalDeclarationType")
    if additional is None:
        tree["children"] = [item for item in tree["children"]
                            if item["tag"] != "additionalDeclarationType"]
    else:
        source[0]["text"] = additional
    shipment = rows(tree, "GoodsShipment")[0]
    shipment["children"] = [item for item in shipment["children"]
                            if item["tag"] != "dateOfAcceptance"]
    if acceptance is not None:
        shipment["children"].append(node("dateOfAcceptance", acceptance))
    return tree


def only(report):
    return ([item for item in report["issues"] if item.get("rules") == ["R965LT"]],
            [item for item in report["field_conditions"] if item["rules"] == ["R965LT"]])


class AcceptanceConditionsTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        before = copy.deepcopy(tree)
        issues, conditions, coverage = validate_acceptance_conditions(spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(coverage["rules"], ["R965LT"])
        self.assertFalse(coverage["complete"])
        self.assertNotIn("R966LT", coverage["rules"])
        return issues, conditions

    def public(self, tree):
        before = copy.deepcopy(tree)
        report = inspect(SPEC["id"], tree)
        self.assertEqual(tree, before)
        self.assertFalse(report["ready_for_submission"])
        self.assertFalse(report["business_rules_checked"])
        self.assertFalse(report["conditional_checks"]["complete"])
        self.assertIn("R965LT", report["conditional_checks"]["rules"])
        self.assertIn("R966LT", report["conditional_checks"]["rules"])
        return only(report)

    def test_exact_source_and_field_bindings(self):
        self.assertEqual(hashlib.sha256(SPEC["rules"]["R965LT"].encode()).hexdigest(), RULE_SHA256)
        _, conditions = self.direct(fixture("R"))
        self.assertEqual([(item["path"], item["status"], item["source_pages"])
                          for item in conditions], [(TARGET, "required", [124, 129])])

    def test_known_required_and_prohibited_branches_and_blank_leaf(self):
        for additional in ("R", "Z"):
            with self.subTest(additional=additional):
                issues, conditions = self.direct(fixture(additional))
                self.assertEqual([item["status"] for item in conditions], ["required"])
                self.assertEqual(len(issues), 1)
                issues, conditions = self.direct(fixture(additional, "2026-01-01T10:00:00"))
                self.assertEqual([item["status"] for item in conditions], ["required"])
                self.assertEqual(issues, [])
                issues, _ = self.direct(fixture(additional, " \t"))
                self.assertEqual(len(issues), 1)  # FieldChecks treats a blank leaf as unused.
        for additional in ("A", "B", "C", "D", "E", "F", "X", "Y"):
            with self.subTest(additional=additional):
                issues, conditions = self.direct(fixture(additional))
                self.assertEqual([item["status"] for item in conditions], ["prohibited"])
                self.assertEqual(issues, [])
                issues, _ = self.direct(fixture(additional, "2026-01-01T10:00:00"))
                self.assertEqual(len(issues), 1)
                issues, _ = self.direct(fixture(additional, " \t"))
                self.assertEqual(issues, [])

    def test_unknown_invalid_duplicate_and_unavailable_source_stays_pending(self):
        for additional in (None, "", " ", " R", "R ", "V", "U", "?", "r", "AA"):
            with self.subTest(additional=additional):
                issues, conditions = self.direct(fixture(additional))
                self.assertEqual(issues, [])
                self.assertEqual([item["status"] for item in conditions], ["pending"])
        tree = fixture("R")
        tree["children"].append(node("additionalDeclarationType", "R"))
        self.assertEqual(self.direct(tree)[1][0]["status"], "pending")
        with self.assertRaises(HTTPException) as caught:
            inspect(SPEC["id"], tree)
        self.assertEqual(caught.exception.status_code, 422)
        for unavailable in ("17CMP", "snapshot"):
            self.assertEqual(self.direct(fixture("R"), unavailable_lists=[unavailable])[1][0]["status"],
                             "pending")
        self.assertEqual(self.direct(fixture("R"),
                                     existing_issues=[{"path": SOURCE}])[1][0]["status"], "pending")
        with patch("app.services.ex_acceptance_validation.dated_lists", return_value=({}, ["17CMP"])):
            self.assertEqual(self.direct(fixture("R"))[1][0]["status"], "pending")
        for error in (OSError("snapshot missing"), sqlite3.OperationalError("snapshot unreadable")):
            with self.subTest(error=type(error).__name__), patch(
                    "app.services.ex_acceptance_validation.dated_lists", side_effect=error):
                issues, conditions = self.direct(fixture("R"))
                self.assertEqual(issues, [])
                self.assertEqual([item["status"] for item in conditions], ["pending"])

    def test_shipment_and_target_ambiguity_stays_pending(self):
        absent = fixture("R")
        absent["children"] = [item for item in absent["children"] if item["tag"] != "GoodsShipment"]
        self.assertEqual(self.direct(absent)[1][0]["status"], "pending")
        duplicate = fixture("R")
        duplicate["children"].append(copy.deepcopy(rows(duplicate, "GoodsShipment")[0]))
        self.assertTrue(all(item["status"] == "pending" for item in self.direct(duplicate)[1]))
        target = fixture("R", "2026-01-01T10:00:00")
        rows(target, "GoodsShipment")[0]["children"].append(node("dateOfAcceptance", "2026-01-02T10:00:00"))
        self.assertEqual(self.direct(target)[1][0]["status"], "pending")
        malformed = fixture("R", "2026-01-01T10:00:00")
        rows(rows(malformed, "GoodsShipment")[0], "dateOfAcceptance")[0]["children"].append(node("unknown"))
        self.assertEqual(self.direct(malformed)[1][0]["status"], "pending")

    def test_description_and_schema_drift_stays_pending(self):
        changes = [("rule", None, None),
                   ("source", "source_page", 125),
                   ("source", "codelist", "other"),
                   ("source", "min", 0),
                   ("source", "system", True),
                   ("source", "children", [copy.deepcopy(SPEC["tree"]["children"][0])]),
                   ("target", "source_page", 130),
                   ("target", "rules", []),
                   ("target", "facets", {"base": "date"}),
                   ("target", "system", True),
                   ("target", "children", [copy.deepcopy(SPEC["tree"]["children"][0])]),
                   ("shipment", "max", 2)]
        for where, key, value in changes:
            with self.subTest(where=where, key=key):
                spec = copy.deepcopy(SPEC)
                children = spec["tree"]["children"]
                source = next(item for item in children if item["tag"] == "additionalDeclarationType")
                shipment = next(item for item in children if item["tag"] == "GoodsShipment")
                target = next(item for item in shipment["children"] if item["tag"] == "dateOfAcceptance")
                if where == "rule":
                    spec["rules"]["R965LT"] += " altered"
                else:
                    {"source": source, "shipment": shipment, "target": target}[where][key] = value
                issues, conditions = self.direct(fixture("R"), spec)
                self.assertEqual(issues, [])
                self.assertEqual([item["status"] for item in conditions], ["pending"])
        for duplicate in ("source", "shipment", "target"):
            with self.subTest(duplicate=duplicate):
                spec = copy.deepcopy(SPEC)
                children = spec["tree"]["children"]
                if duplicate == "target":
                    children = next(item for item in children if item["tag"] == "GoodsShipment")["children"]
                tag = {"source": "additionalDeclarationType", "shipment": "GoodsShipment",
                       "target": "dateOfAcceptance"}[duplicate]
                children.append(copy.deepcopy(next(item for item in children if item["tag"] == tag)))
                issues, conditions = self.direct(fixture("R"), spec)
                self.assertEqual(issues, [])
                self.assertEqual([item["status"] for item in conditions], ["pending"])

    def test_integrated_inspect_and_reversible_source_mutation(self):
        tree = fixture("A", "2026-01-01T10:00:00")
        baseline = copy.deepcopy(tree)
        issues, conditions = self.public(tree)
        self.assertEqual([item["status"] for item in conditions], ["prohibited"])
        self.assertEqual([item["path"] for item in issues], [TARGET])
        rows(tree, "additionalDeclarationType")[0]["text"] = "R"
        self.assertEqual([item["status"] for item in self.public(tree)[1]], ["required"])
        tree = copy.deepcopy(baseline)
        self.assertEqual(self.public(tree), (issues, conditions))


if __name__ == "__main__":
    unittest.main()
