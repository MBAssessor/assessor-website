"""Synthetic dated COL/24CMP evidence for the narrow local R1199 branch."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
from uuid import uuid4

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_national_units_validation as national


SPEC = profile("ex-ie515-3.10")
DAY = "2026-10-20"
OFFICE = "Declaration/CustomsOfficeOfPresentation[1]/referenceNumber[1]"
TARGET = ("Declaration/GoodsShipment[1]/GoodsItem[1]/DutiesAndTaxes[1]/TaxBase[1]"
          "/measurementUnitAndQualifier[1]")


def node(tag, text="", children=None):
    return {"tag": tag, "text": text, "children": list(children or [])}


def document(office="DE000001", units="N001"):
    tree = blank(SPEC["tree"])
    source = rows(tree, "CustomsOfficeOfPresentation")[0]
    rows(source, "referenceNumber")[0]["text"] = office
    item = rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[0]
    fields = [node("measurementUnitAndQualifier", units)] if units is not None else []
    item["children"].append(node("DutiesAndTaxes", children=[node("TaxBase", children=fields)]))
    return tree


class NationalUnitsConditionsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[2] / ".local" / "national-units-tests" / uuid4().hex
        self.root.mkdir(parents=True)
        self.snapshot = self.root / "synthetic.sqlite"
        with sqlite3.connect(self.snapshot) as db:
            db.execute("CREATE TABLE lists(id TEXT PRIMARY KEY,kind TEXT)")
            db.execute("CREATE TABLE entries(list_id TEXT,code TEXT,valid_from TEXT,valid_to TEXT,attributes TEXT)")
            db.executemany("INSERT INTO lists VALUES (?,?)", [("COL", "CustomsOffice"),
                                                              ("24CMP", "SimpleItem")])
            for code in ("DE000001", "LT000001"):
                db.execute("INSERT INTO entries VALUES (?,?,?,?,?)",
                           ("COL", code, "2020-01-01", "", "{}"))
            self.add_unit(db, "N001", "1")
            self.add_unit(db, "G000", "0")
            self.add_unit(db, "M000", None)
        self.enterContext(patch.object(national, "SNAPSHOT", self.snapshot))

    @staticmethod
    def add_unit(db, code, marker, *, valid_from="2020-01-01", valid_to=""):
        attributes = {"code": code, "details": [], "validFrom": valid_from, "validTo": valid_to}
        if marker is not None:
            attributes["national"] = marker
        db.execute("INSERT INTO entries VALUES (?,?,?,?,?)",
                   ("24CMP", code, valid_from, valid_to,
                    json.dumps(attributes, sort_keys=True)))

    def check(self, tree, spec=SPEC, **kwargs):
        before = deepcopy(tree)
        issues, conditions, coverage = national.validate_national_units_conditions(
            spec, tree, on=DAY, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(coverage["rules"], ["R1199LT"])
        self.assertFalse(coverage["complete"])
        return issues, conditions

    def single(self, tree, spec=SPEC, **kwargs):
        issues, conditions = self.check(tree, spec, **kwargs)
        self.assertEqual([item["path"] for item in conditions], [TARGET])
        self.assertEqual(conditions[0]["source_pages"], [129, 149])
        return issues, conditions[0]

    def test_exact_catalog_binding_and_national_one_zero(self):
        self.assertEqual(hashlib.sha256(SPEC["rules"]["R1199LT"].encode()).hexdigest(),
                         national.RULE_SHA256)
        issues, condition = self.single(document("DE000001", "N001"))
        self.assertEqual(condition["status"], "constraint")
        self.assertEqual([issue["path"] for issue in issues], [TARGET])
        self.assertEqual(issues[0]["rules"], ["R1199LT"])
        issues, condition = self.single(document("DE000001", "G000"))
        self.assertEqual(issues, [])
        self.assertEqual(condition["status"], "constraint")

    def test_lt_office_and_blank_unit_do_not_activate_prohibition(self):
        for unit in ("N001", "G000", "M000"):
            with self.subTest(unit=unit):
                issues, condition = self.single(document("LT000001", unit))
                self.assertEqual(issues, [])
                self.assertEqual(condition["status"], "optional")
        issues, condition = self.single(document("LT000001", "M000"),
                                        unavailable_lists=["24CMP"])
        self.assertEqual(issues, [])
        self.assertEqual(condition["status"], "optional")
        self.assertEqual(self.single(document("DE000001", "M000"))[1]["status"], "pending")
        issues, condition = self.single(document("DE000001", None))
        self.assertEqual(issues, [])
        self.assertEqual(condition["status"], "optional")

    def test_unknown_invalid_duplicate_source_and_unavailable_lists_pending(self):
        for office in ("", "DE00000", "de000001", "DE00000?", " DE000001", "ŽE000001",
                       "ZZ000001"):
            with self.subTest(office=office):
                issues, condition = self.single(document(office))
                self.assertEqual(issues, [])
                self.assertEqual(condition["status"], "pending")
        for name in ("COL", "24CMP", "snapshot"):
            with self.subTest(unavailable=name):
                self.assertEqual(self.single(document(), unavailable_lists=[name])[1]["status"],
                                 "pending")
        for bad_on in ("2026-2-20", "2026-02-30", "today", "", "2026-10-20T00:00:00"):
            with self.subTest(on=bad_on):
                issues, conditions, _ = national.validate_national_units_conditions(
                    SPEC, document(), on=bad_on)
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]["status"], "pending")
        duplicate_group = document()
        duplicate_group["children"].append(deepcopy(rows(duplicate_group, "CustomsOfficeOfPresentation")[0]))
        self.assertEqual(self.single(duplicate_group)[1]["status"], "pending")
        duplicate_leaf = document()
        source = rows(duplicate_leaf, "CustomsOfficeOfPresentation")[0]
        source["children"].append(deepcopy(rows(source, "referenceNumber")[0]))
        self.assertEqual(self.single(duplicate_leaf)[1]["status"], "pending")
        self.assertEqual(self.single(document(), existing_issues=[{"path": OFFICE}])[1]["status"],
                         "pending")

    def test_missing_malformed_or_conflicting_national_metadata_pending(self):
        self.assertEqual(self.single(document(units="M000"))[1]["status"], "pending")
        self.assertEqual(self.single(document(units="ZZZZ"))[1]["status"], "pending")
        with sqlite3.connect(self.snapshot) as db:
            self.add_unit(db, "BAD1", True)
            self.add_unit(db, "BAD2", "unknown")
            db.execute("INSERT INTO entries VALUES (?,?,?,?,?)",
                       ("24CMP", "BAD3", "2020-01-01", "", '{"code":"BAD3","national":"1","national":"0"}'))
            db.execute("INSERT INTO entries VALUES (?,?,?,?,?)",
                       ("24CMP", "DEEP", "2020-01-01", "",
                        "[" * 1100 + "0" + "]" * 1100))
            self.add_unit(db, "N001", "0")  # Two simultaneous, conflicting rows.
            self.add_unit(db, "EXP1", "1", valid_from="2020-01-01", valid_to="2021-01-01")
            self.add_unit(db, "FUT1", "1", valid_from="2099-01-01")
        for code in ("BAD1", "BAD2", "BAD3", "DEEP", "N001", "EXP1", "FUT1"):
            with self.subTest(code=code):
                issues, condition = self.single(document(units=code))
                self.assertEqual(issues, [])
                self.assertEqual(condition["status"], "pending")

    def test_target_ambiguity_prior_issue_and_snapshot_error_pending(self):
        tree = document()
        base = rows(rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[0], "DutiesAndTaxes")[0]
        base = rows(base, "TaxBase")[0]
        base["children"].append(node("measurementUnitAndQualifier", "G000"))
        self.assertEqual(self.single(tree)[1]["status"], "pending")
        self.assertEqual(self.single(document(units="N001"),
                                     existing_issues=[{"path": TARGET}])[1]["status"], "pending")
        with patch.object(national, "SNAPSHOT", self.root / "missing.sqlite"):
            self.assertEqual(self.single(document())[1]["status"], "pending")
        with patch.object(national.sqlite3, "connect", side_effect=sqlite3.OperationalError("synthetic")):
            self.assertEqual(self.single(document())[1]["status"], "pending")

    def test_schema_rule_drift_and_indexed_taxbase_isolation(self):
        for change in ("definition", "source_page", "source_list", "target_page",
                       "target_rules", "target_list", "target_facet", "duplicate_schema"):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                source_group = rows(spec["tree"], "CustomsOfficeOfPresentation")[0]
                source = rows(source_group, "referenceNumber")[0]
                goods = rows(rows(spec["tree"], "GoodsShipment")[0], "GoodsItem")[0]
                taxes = rows(goods, "DutiesAndTaxes")[0]
                base = rows(taxes, "TaxBase")[0]
                target = rows(base, "measurementUnitAndQualifier")[0]
                if change == "definition": spec["rules"]["R1199LT"] += " changed"
                elif change == "source_page": source["source_page"] = 130
                elif change == "source_list": source["codelist"] = "other"
                elif change == "target_page": target["source_page"] = 150
                elif change == "target_rules": target["rules"] = []
                elif change == "target_list": target["codelist"] = "other"
                elif change == "target_facet": target["facets"]["maxLength"] = "5"
                elif change == "duplicate_schema": base["children"].append(deepcopy(target))
                issues, condition = self.single(document(), spec)
                self.assertEqual(issues, [])
                self.assertEqual(condition["status"], "pending")
        tree = document(units="G000")
        item = rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[0]
        taxes = rows(item, "DutiesAndTaxes")[0]
        taxes["children"].append(node("TaxBase", children=[node("measurementUnitAndQualifier", "N001")]))
        issues, conditions = self.check(tree)
        self.assertEqual([item["status"] for item in conditions], ["constraint", "constraint"])
        self.assertEqual([issue["path"] for issue in issues], [TARGET.replace("TaxBase[1]", "TaxBase[2]")])


if __name__ == "__main__":
    unittest.main()
