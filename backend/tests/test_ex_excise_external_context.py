"""AIS unknowns remain separate from local C651/C658 syntax checks."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_excise_external_context as ais


SPEC = profile("ex-ie515-3.10")
DOCUMENT = "Declaration/GoodsShipment[1]/GoodsItem[1]/PreviousDocument[1]"
REFERENCE = DOCUMENT + "/referenceNumber[1]"
IDENTIFIER = DOCUMENT + "/goodsItemIdentifier[1]"


def schema_document(spec=SPEC):
    shipment = rows(spec["tree"], "GoodsShipment")[0]
    item = rows(shipment, "GoodsItem")[0]
    return rows(item, "PreviousDocument")[0]


def item_row(tree, index=0):
    return rows(rows(tree, "GoodsShipment")[0], "GoodsItem")[index]


def add_document(item, kind="C651", reference="26LT" + "A" * 16 + "1", ubr="1"):
    document = blank(schema_document())
    for tag, raw in (("type", kind), ("referenceNumber", reference),
                     ("goodsItemIdentifier", ubr)):
        rows(document, tag)[0]["text"] = raw
    item["children"].append(document)
    return document


def fixture(kind="C651", reference="26LT" + "A" * 16 + "1", ubr="1"):
    tree = blank(SPEC["tree"])
    add_document(item_row(tree), kind, reference, ubr)
    return tree


class ExciseExternalContextTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        original, profile_original = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("AIS adapter must not query DB")):
            issues, conditions, coverage = ais.validate_excise_external_context(
                spec, tree, **kwargs)
        self.assertEqual(tree, original)
        self.assertEqual(spec, profile_original)
        self.assertEqual(issues, [])
        self.assertEqual(coverage["rules"], [ais.R1040, ais.R1041])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(row["status"] == "pending" for row in conditions))
        return conditions

    def test_exact_literals_binding_and_distinct_four_pending_facts(self):
        self.assertTrue(ais._binding(SPEC)[0])
        for rule in (ais.R1040, ais.R1041):
            self.assertEqual(sha256(SPEC["rules"][rule].encode()).hexdigest(),
                             ais.RULE_SHA256[rule])
        for kind in ("C651", "C658"):
            with self.subTest(kind=kind):
                conditions = self.direct(fixture(kind))
                self.assertEqual([(row["path"], row["rules"], row["source_pages"])
                                  for row in conditions],
                                 [(REFERENCE, [ais.R1040], [142]),
                                  (REFERENCE, [ais.R1041], [142]),
                                  (IDENTIFIER, [ais.R1040], [143]),
                                  (IDENTIFIER, [ais.R1041], [143])])
                self.assertIn("AIS", conditions[0]["reason"])
                self.assertIn("kitose eksporto", conditions[1]["reason"])

    def test_selected_document_missing_reference_or_ubr_stays_pending(self):
        tree = fixture(reference="", ubr="")
        self.assertEqual(len(self.direct(tree)), 4)
        document = rows(item_row(tree), "PreviousDocument")[0]
        document["children"] = [row for row in document["children"]
                                if row["tag"] == "type"]
        conditions = self.direct(tree)
        self.assertEqual([row["path"] for row in conditions],
                         [REFERENCE, REFERENCE, IDENTIFIER, IDENTIFIER])
        self.assertEqual([row["source_pages"] for row in conditions],
                         [[142], [142], [143], [143]])
        self.assertTrue(all(row["status"] == "pending" for row in conditions))

    def test_other_and_nearby_raw_types_never_fallback_to_emcs(self):
        for kind in ("N380", "NMRN", "C650", "C651 ", " C651", "c651", "", None):
            with self.subTest(kind=kind):
                self.assertEqual(self.direct(fixture(kind=kind)), [])
        self.assertEqual(self.direct(blank(SPEC["tree"])), [])

    def test_actual_duplicate_type_candidate_is_pending_without_page(self):
        for second in ("N380", "C658", " C651"):
            with self.subTest(second=second):
                tree = fixture()
                document = rows(item_row(tree), "PreviousDocument")[0]
                document["children"].append({"tag": "type", "text": second,
                                             "children": []})
                conditions = self.direct(tree)
                self.assertEqual(len(conditions), 4)
                self.assertTrue(all(row["source_pages"] == [] for row in conditions))
        tree = fixture(kind="N380")
        document = rows(item_row(tree), "PreviousDocument")[0]
        document["children"].append({"tag": "type", "text": "C651",
                                     "children": []})
        self.assertEqual([row["source_pages"] for row in self.direct(tree)],
                         [[], [], [], []])

    def test_repeated_goods_and_documents_keep_independent_paths(self):
        tree = fixture()
        first_item = item_row(tree)
        add_document(first_item, "C658", "ABCDEFGHIJ", "7")
        rows(tree, "GoodsShipment")[0]["children"].append(deepcopy(first_item))
        conditions = self.direct(tree)
        self.assertEqual(len(conditions), 16)
        self.assertEqual(len({row["path"] for row in conditions}), 8)
        self.assertIn(REFERENCE.replace("GoodsItem[1]", "GoodsItem[2]")
                      .replace("PreviousDocument[1]", "PreviousDocument[2]"),
                      {row["path"] for row in conditions})
        self.assertEqual({row["status"] for row in conditions}, {"pending"})

    def test_same_current_draft_reference_is_not_cross_declaration_proof(self):
        tree = fixture()
        first = rows(item_row(tree), "PreviousDocument")[0]
        item_row(tree)["children"].append(deepcopy(first))
        conditions = self.direct(tree)
        self.assertEqual(len(conditions), 8)
        self.assertFalse(any(row.get("message") for row in conditions))

    def test_prior_local_format_issue_and_unavailable_list_never_close_ais_gap(self):
        tree = fixture(reference="bad-ARC", ubr="000")
        prior = [{"path": REFERENCE, "rules": ["R1043LT"],
                  "message": "existing local format issue"}]
        conditions = self.direct(tree, existing_issues=prior,
                                 unavailable_lists=["444COM", "snapshot"])
        self.assertEqual(len(conditions), 4)
        self.assertEqual(prior, [{"path": REFERENCE, "rules": ["R1043LT"],
                                  "message": "existing local format issue"}])
        type_issue = [{"path": DOCUMENT + "/type[1]", "message": "invalid type"}]
        self.assertEqual([row["source_pages"] for row in self.direct(
            tree, existing_issues=type_issue)], [[], [], [], []])

    def test_duplicate_target_field_is_ambiguous_only_at_that_target(self):
        tree = fixture()
        document = rows(item_row(tree), "PreviousDocument")[0]
        document["children"].append(deepcopy(rows(document, "goodsItemIdentifier")[0]))
        conditions = self.direct(tree)
        self.assertEqual([row["source_pages"] for row in conditions],
                         [[142], [142], [], [], [], []])

    def test_rule_and_each_source_schema_drift_keep_candidate_pending(self):
        for change in ("r1040", "r1041", "record_type", "root_page",
                       "document_ancestor", "type_list", "reference_facet",
                       "identifier_rules", "type_duplicate_schema"):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                root = spec["tree"]
                document = schema_document(spec)
                kind = rows(document, "type")[0]
                reference = rows(document, "referenceNumber")[0]
                identifier = rows(document, "goodsItemIdentifier")[0]
                if change in ("r1040", "r1041"):
                    spec["rules"][getattr(ais, change.upper())] += " changed"
                elif change == "record_type": spec["record_type"] = "IM"
                elif change == "root_page": root["source_page"] = True
                elif change == "document_ancestor": document["max"] = 100
                elif change == "type_list": kind["codelist"] = "other"
                elif change == "reference_facet": reference["facets"]["maxLength"] = "71"
                elif change == "identifier_rules": identifier["rules"] = []
                else: document["children"].append(deepcopy(kind))
                conditions = self.direct(fixture(), spec)
                self.assertEqual(len(conditions), 4)
                self.assertEqual([row["source_pages"] for row in conditions],
                                 [[], [], [], []])

    def test_other_profile_has_no_ie515_ais_obligation(self):
        self.assertEqual(ais.validate_excise_external_context({"id": "other"}, {}),
                         ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
