"""CERTEX candidates create external-fact pending, never code acceptance."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_certex_external_context as certex


SPEC = profile("ex-ie515-3.10")
SHIP_SUPPORT = "Declaration/GoodsShipment[1]/SupportingDocument[1]/type[1]"
SHIP_ADDITIONAL = "Declaration/GoodsShipment[1]/AdditionalReference[1]/type[1]"
ITEM_SUPPORT = "Declaration/GoodsShipment[1]/GoodsItem[1]/SupportingDocument[1]/type[1]"
ITEM_ADDITIONAL = "Declaration/GoodsShipment[1]/GoodsItem[1]/AdditionalReference[1]/type[1]"


def schema_group(level, tag):
    root = SPEC["tree"]
    shipment = rows(root, "GoodsShipment")[0]
    parent = shipment if level == "ship" else rows(shipment, "GoodsItem")[0]
    return rows(parent, tag)[0]


def add_row(parent, level, tag, code, number="CERT-1"):
    document = blank(schema_group(level, tag))
    rows(document, "type")[0]["text"] = code
    rows(document, "referenceNumber")[0]["text"] = number
    parent["children"].append(document)
    return document


def fixture():
    tree = blank(SPEC["tree"])
    shipment = rows(tree, "GoodsShipment")[0]
    item = rows(shipment, "GoodsItem")[0]
    return tree, shipment, item


class CertexExternalContextTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        original, spec_original = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("no certificate DB lookup")):
            issues, conditions, coverage = certex.validate_certex_external_context(
                spec, tree, **kwargs)
        self.assertEqual(tree, original)
        self.assertEqual(spec, spec_original)
        self.assertEqual(issues, [])
        self.assertEqual(coverage["rules"], [certex.R1209])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(row["status"] == "pending" for row in conditions))
        return conditions

    def test_pinned_profile_sources_and_all_four_schema_paths(self):
        paths, literal = certex._bindings(SPEC)
        self.assertTrue(all(paths.values()))
        self.assertTrue(all(literal.values()))
        for rule, expected in certex.RULE_SHA256.items():
            self.assertEqual(sha256(SPEC["rules"][rule].encode()).hexdigest(), expected)
        self.assertNotIn("R1226LT", SPEC["rules"])
        tree, shipment, item = fixture()
        add_row(shipment, "ship", "SupportingDocument", "C640")
        add_row(shipment, "ship", "AdditionalReference", "Y123")
        add_row(item, "item", "SupportingDocument", "E013")
        add_row(item, "item", "AdditionalReference", "Y154")
        conditions = self.direct(tree)
        self.assertEqual([(row["path"], row["source_pages"])
                          for row in conditions],
                         [(SHIP_SUPPORT, [131]), (SHIP_ADDITIONAL, [131]),
                          (ITEM_SUPPORT, [144]), (ITEM_ADDITIONAL, [145])])
        self.assertTrue(all("CERTEX" in row["reason"] for row in conditions))

    def test_every_source_named_candidate_is_pending_not_membership_proof(self):
        for code in sorted(certex.SUPPORTING_LINE | certex.SUPPORTING_ODS):
            with self.subTest(kind="support", code=code):
                tree, shipment, _ = fixture()
                add_row(shipment, "ship", "SupportingDocument", code)
                self.assertEqual([row["path"] for row in self.direct(tree)],
                                 [SHIP_SUPPORT])
        for code in sorted(certex.ADDITIONAL_FGAS):
            with self.subTest(kind="additional", code=code):
                tree, _, item = fixture()
                add_row(item, "item", "AdditionalReference", code)
                self.assertEqual([row["path"] for row in self.direct(tree)],
                                 [ITEM_ADDITIONAL])
        for code in ("L049", "L050", "L065"):
            tree, _, item = fixture()
            add_row(item, "item", "SupportingDocument", code, "BAD")
            prior = [{"path": ITEM_SUPPORT, "message": "existing 3CMP invalid code"}]
            conditions = self.direct(tree, existing_issues=prior,
                                     unavailable_lists=["3CMP", "snapshot"])
            self.assertEqual([row["status"] for row in conditions], ["pending"])
            self.assertEqual(prior, [{"path": ITEM_SUPPORT,
                                      "message": "existing 3CMP invalid code"}])

    def test_ordinary_unknown_format_only_and_misplaced_types_no_condition(self):
        tree, shipment, item = fixture()
        for code in ("N380", "L100", "Y123", "C640 ", "c640", ""):
            add_row(shipment, "ship", "SupportingDocument", code)
        for code in ("C640", "E013", "Y123 ", "y123", ""):
            add_row(item, "item", "AdditionalReference", code)
        self.assertEqual(self.direct(tree), [])
        self.assertEqual(self.direct(blank(SPEC["tree"])), [])

    def test_actual_duplicate_type_with_candidate_pending_without_page(self):
        tree, shipment, _ = fixture()
        doc = add_row(shipment, "ship", "SupportingDocument", "C640")
        doc["children"].append({"tag": "type", "text": "N380", "children": []})
        self.assertEqual([(row["path"], row["source_pages"])
                          for row in self.direct(tree)], [(SHIP_SUPPORT, [])])
        rows(doc, "type")[0]["text"] = "N380"
        rows(doc, "type")[1]["text"] = "C640"
        self.assertEqual([(row["path"], row["source_pages"])
                          for row in self.direct(tree)],
                         [(SHIP_SUPPORT.removesuffix("[1]") + "[2]", [])])
        rows(doc, "type")[0]["text"] = "E013"
        self.assertEqual([row["source_pages"] for row in self.direct(tree)], [[], []])

    def test_repeated_documents_and_goods_keep_exact_type_occurrences(self):
        tree, shipment, item = fixture()
        add_row(shipment, "ship", "SupportingDocument", "C678")
        add_row(shipment, "ship", "SupportingDocument", "N853")
        add_row(item, "item", "AdditionalReference", "Y161")
        shipment["children"].append(deepcopy(item))
        conditions = self.direct(tree)
        self.assertEqual([row["path"] for row in conditions],
                         [SHIP_SUPPORT,
                          SHIP_SUPPORT.replace("SupportingDocument[1]", "SupportingDocument[2]"),
                          ITEM_ADDITIONAL,
                          ITEM_ADDITIONAL.replace("GoodsItem[1]", "GoodsItem[2]")])

    def test_missing_reference_or_invalid_format_stays_external_pending(self):
        tree, shipment, item = fixture()
        support = add_row(shipment, "ship", "SupportingDocument", "C644", "")
        support["children"] = [row for row in support["children"]
                               if row["tag"] != "referenceNumber"]
        add_row(item, "item", "AdditionalReference", "Y168", "BAD")
        prior = [{"path": ITEM_ADDITIONAL, "message": "existing generic code issue"}]
        self.assertEqual([row["path"] for row in self.direct(tree,
                                                              existing_issues=prior)],
                         [SHIP_SUPPORT, ITEM_ADDITIONAL])
        self.assertEqual(prior, [{"path": ITEM_ADDITIONAL,
                                  "message": "existing generic code issue"}])

    def test_definition_schema_and_local_candidate_guard_drift_no_pages(self):
        for change, affected in (
            ("r1209", {SHIP_SUPPORT, SHIP_ADDITIONAL, ITEM_SUPPORT, ITEM_ADDITIONAL}),
            ("r1224", {SHIP_SUPPORT}),
            ("r1212", {ITEM_SUPPORT}),
            ("r1221", {SHIP_ADDITIONAL, ITEM_ADDITIONAL}),
            ("ship_support_type", {SHIP_SUPPORT}),
            ("ship_support_ref", {SHIP_SUPPORT}),
            ("item_support_type", {ITEM_SUPPORT}),
            ("ship_additional_type", {SHIP_ADDITIONAL}),
            ("item_additional_ref", {ITEM_ADDITIONAL}),
            ("root", {SHIP_SUPPORT, SHIP_ADDITIONAL, ITEM_SUPPORT, ITEM_ADDITIONAL}),
        ):
            with self.subTest(change=change):
                tree, shipment, item = fixture()
                add_row(shipment, "ship", "SupportingDocument", "C640")
                add_row(shipment, "ship", "AdditionalReference", "Y123")
                add_row(item, "item", "SupportingDocument", "E013")
                add_row(item, "item", "AdditionalReference", "Y168")
                spec = deepcopy(SPEC)
                root = spec["tree"]
                schema_ship = rows(root, "GoodsShipment")[0]
                schema_item = rows(schema_ship, "GoodsItem")[0]
                if change.startswith("r") and change[1:].isdigit():
                    spec["rules"][change.upper() + "LT"] += " changed"
                elif change == "root": root["source_page"] = True
                else:
                    level, kind, field = change.split("_", 2)
                    parent = schema_ship if level == "ship" else schema_item
                    tag = "SupportingDocument" if kind == "support" else "AdditionalReference"
                    node = rows(rows(parent, tag)[0],
                                "type" if field == "type" else "referenceNumber")[0]
                    if field == "type": node["codelist"] = "other"
                    else: node["facets"]["maxLength"] = "71"
                conditions = self.direct(tree, spec)
                self.assertEqual({row["path"] for row in conditions
                                  if row["source_pages"] == []}, affected)
        tree, shipment, _ = fixture()
        add_row(shipment, "ship", "SupportingDocument", "C640")
        with patch.object(certex.local_certificates, "LINE_REQUIRED", set()):
            self.assertEqual([row["source_pages"] for row in self.direct(tree)], [[]])

    def test_no_clock_or_db_query_and_foreign_profile_no_op(self):
        class PoisonClock:
            @staticmethod
            def today():
                raise AssertionError("not CERTEX evidence")

        tree, shipment, _ = fixture()
        add_row(shipment, "ship", "SupportingDocument", "C640")
        with patch.dict(vars(certex), {"date": PoisonClock, "datetime": PoisonClock}):
            self.assertEqual(len(self.direct(tree)), 1)
        self.assertEqual(certex.validate_certex_external_context({"id": "other"}, {}),
                         ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
