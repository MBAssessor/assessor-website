"""Pure bounded lexical proposals over a verified synthetic invoice row."""

from copy import deepcopy
import unittest

from app.domain.preparation.line_values import propose_line_values


def candidate():
    return {
        "document_id": 7,
        "filename": "synthetic.xlsx",
        "source": {"document_id": 7, "ingest_id": 9,
                   "original_sha256": "a" * 64, "artifact_sha256": "b" * 64},
        "location": {"kind": "xlsx", "sheet": "Invoice", "row": 2},
        "observations": [
            {"field": "description", "value": "Synthetic goods", "column": 1, "cell_kind": "literal", "coordinate": "A2"},
            {"field": "quantity", "value": "1,25", "column": 2, "cell_kind": "literal", "coordinate": "B2"},
            {"field": "unit", "value": "kg?", "column": 3, "cell_kind": "literal", "coordinate": "C2"},
            {"field": "unit_price", "value": "2.00", "column": 4, "cell_kind": "literal", "coordinate": "D2"},
            {"field": "line_amount", "value": "2", "column": 5, "cell_kind": "literal", "coordinate": "E2"},
            {"field": "currency", "value": "EUR?", "column": 6, "cell_kind": "literal", "coordinate": "F2"},
            {"field": "net_weight", "value": "0.250000", "column": 7, "cell_kind": "literal", "coordinate": "G2"},
            {"field": "gross_weight", "value": "1.234", "column": 8, "cell_kind": "literal", "coordinate": "H2"},
            {"field": "mass_unit", "value": "lb?", "column": 9, "cell_kind": "literal", "coordinate": "I2"},
        ],
        "issues": ["numeric_value_unparsed", "logical_document_boundaries_unverified"],
    }


def numeric(proposal, field):
    return next(item for item in proposal["numeric_observations"] if item["field"] == field)


class LineValueTests(unittest.TestCase):
    def test_exact_options_with_human_notation_review_and_raw_context(self):
        source = candidate()
        before = deepcopy(source)
        result = propose_line_values(source)
        self.assertEqual(source, before)
        self.assertEqual(result, propose_line_values(source))
        self.assertEqual(len(result["raw_observations"]), 8)
        self.assertEqual(result["source_issues"], source["issues"])
        self.assertEqual(result["context"], {"unit": "kg?", "currency": "EUR?", "mass_unit": "lb?"})
        self.assertEqual(numeric(result, "quantity")["options"],
                         [{"notation": "decimal_comma", "decimal_value": "1.25"}])
        self.assertEqual(numeric(result, "quantity")["status"], "notation_review_required")
        self.assertNotIn('unit_price',[item['field'] for item in result['numeric_observations']])
        self.assertNotIn('unit_price',[item['field'] for item in result['raw_observations']])
        self.assertEqual(numeric(result, "line_amount")["options"],
                         [{"notation": "integer_exact", "decimal_value": "2"}])
        self.assertEqual(numeric(result, "net_weight")["options"],
                         [{"notation": "decimal_dot", "decimal_value": "0.250000"}])
        self.assertEqual(numeric(result, "gross_weight")["options"],
                         [{"notation": "decimal_dot", "decimal_value": "1.234"}])
        self.assertTrue(result["requires_review"])
        self.assertFalse(result["eligible_for_mapping"] or result["ready"] or result["ready_for_submission"])
        self.assertNotIn("selected", result)
        self.assertEqual(numeric(result, "quantity")["source"]["artifact_sha256"], "b" * 64)
        self.assertEqual(numeric(result, "quantity")["coordinate"], "B2")

    def test_strict_whole_literal_and_preview_bounds(self):
        rejected = [" 1.2", "1.2 ", "+1.2", "-1.2", "1 000", "1,000.25", "1.000,25",
                    "€2", "2EUR", "1e3", ".5", "5.", "１.2", "1\u00a0234", "1/2", "01_2"]
        source = candidate()
        for value in rejected:
            with self.subTest(value=value):
                source["observations"][1]["value"] = value
                item = numeric(propose_line_values(source), "quantity")
                self.assertEqual(item["options"], [])
                self.assertEqual(item["diagnostics"], ["numeric_literal_invalid"])
        for value in ("12345678901234567", "1.1234567", "12345678901234567,1"):
            with self.subTest(value=value):
                source["observations"][1]["value"] = value
                item = numeric(propose_line_values(source), "quantity")
                self.assertEqual(item["options"], [])
                self.assertEqual(item["diagnostics"], ["numeric_literal_out_of_bounds"])
        source["observations"][1]["value"] = "1234567890123456,123456"
        item = numeric(propose_line_values(source), "quantity")
        self.assertEqual(item["options"][0]["decimal_value"], "1234567890123456.123456")

    def test_formula_cache_and_missing_are_diagnostic_only(self):
        source = candidate()
        source["observations"][1].update(value=None, cell_kind="formula_unresolved")
        source["observations"][3]["value"] = None
        result = propose_line_values(source)
        self.assertEqual(numeric(result, "quantity")["diagnostics"], ["formula_value_unresolved"])
        self.assertNotIn('unit_price',[item['field'] for item in result['numeric_observations']])
        self.assertEqual(numeric(result, "quantity")["options"], [])
        source["location"] = {"kind": "xls", "sheet": "Invoice", "row": 2}
        for cell in source["observations"]:
            cell.pop("coordinate")
            cell["cell_kind"] = "cached_or_literal"
        result = propose_line_values(source)
        self.assertEqual(numeric(result, "line_amount")["diagnostics"], ["legacy_cached_value"])
        self.assertEqual(numeric(result, "line_amount")["options"], [])

    def test_duplicate_or_unbounded_input_fails_closed(self):
        source = candidate()
        source["observations"].append(deepcopy(source["observations"][1]))
        result = propose_line_values(source)
        self.assertEqual(result["diagnostics"], ["observation_limit_or_type"])
        self.assertEqual(result["numeric_observations"], [])
        source = candidate()
        source["observations"][2]["field"] = "quantity"
        result = propose_line_values(source)
        self.assertEqual(result["diagnostics"], ["observation_duplicate"])
        self.assertEqual(result["numeric_observations"], [])
        source = candidate()
        source["observations"][1]["value"] = 1.25
        self.assertEqual(propose_line_values(source)["diagnostics"], ["observation_invalid"])
        for malformed in ([], {}, True):
            source = candidate()
            source["observations"][1]["field"] = malformed
            self.assertEqual(propose_line_values(source)["diagnostics"], ["observation_invalid"])
        source = candidate()
        source["source"]["artifact_sha256"] = "bad"
        self.assertEqual(propose_line_values(source)["diagnostics"], ["source_provenance_invalid"])
        source = candidate()
        source["source"]["document_id"] = True
        self.assertEqual(propose_line_values(source)["diagnostics"], ["source_provenance_invalid"])

    def test_fingerprints_follow_exact_text_and_source_without_mutation(self):
        source = candidate()
        first = propose_line_values(source)
        changed = deepcopy(source)
        changed["observations"][1]["value"] = "1.25"
        second = propose_line_values(changed)
        self.assertNotEqual(numeric(first, "quantity")["id"], numeric(second, "quantity")["id"])
        changed = deepcopy(source)
        changed["source"]["artifact_sha256"] = "c" * 64
        third = propose_line_values(changed)
        self.assertNotEqual(numeric(first, "quantity")["id"], numeric(third, "quantity")["id"])
        changed = deepcopy(source)
        changed["location"]["row"] = 3
        for cell in changed["observations"]:
            cell["coordinate"] = cell["coordinate"][:-1] + "3"
        fourth = propose_line_values(changed)
        self.assertNotEqual(numeric(first, "quantity")["id"], numeric(fourth, "quantity")["id"])
        first["raw_observations"][1]["value"] = "mutated result"
        self.assertEqual(source["observations"][1]["value"], "1,25")


if __name__ == "__main__":
    unittest.main()
