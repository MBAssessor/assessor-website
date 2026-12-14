"""Synthetic tests: no client packet identifiers or source documents."""
import copy
import json
import unittest

from app.domain.document_register.controlled_wording import build_facts, render


class ControlledWordingTests(unittest.TestCase):
    source = "700500 Chicken MDM fat 18.40% 1x12kg frozen"

    def test_literal_numbers_and_mdm_preserved(self):
        result = build_facts(self.source, [])
        self.assertTrue(result["ready"])
        self.assertEqual(result["facts"]["fat_percent"], "18.40")
        self.assertEqual(result["facts"]["packaging"], {"count": "1", "amount": "12", "unit": "kg"})
        self.assertEqual(render(result["facts"], "compact_v1"), "Mechaniškai atskirta vištienos mėsa, sušaldyta; riebalų kiekis 18,40 %; pakuotė 1 x 12 kg.")
        self.assertEqual(result["terms_version"], "goods_terms_v6")
        self.assertEqual(result["renderer_version"], "lt_wording_v5")
        json.dumps(result)

    def test_both_templates_and_feminine_agreement(self):
        for species, expected in (("chicken", "Vištienos mėsa"), ("turkey", "Kalakutienos mėsa"), ("pork", "Kiauliena"), ("beef", "Jautiena"), ("fish", "Žuvies mėsa"), ("lamb", "Ėriena"), ("sheep", "Aviena")):
            facts = build_facts(species + " meat chilled", [])["facts"]
            for template in ("compact_v1", "clauses_v1"):
                self.assertEqual(render(facts, template), expected + ", atšaldyta.")

    def test_original_and_evidence_unchanged(self):
        original = self.source
        evidence = [self.source]
        saved = copy.deepcopy(evidence)
        result = build_facts(original, evidence)
        render(result["facts"], "clauses_v1")
        self.assertEqual(original, self.source)
        self.assertEqual(evidence, saved)

    def test_unknown_negation_and_untyped_numbers_block(self):
        for text in ("chicken organic frozen", "chicken not frozen", "chicken no fat 18%", "chicken 18% frozen", "chicken meat 123 frozen", "chicken HS 0207", "chicken origin LT", "chicken fat -18%", "chicken fat 1e2%", "chicken fat 18+2%", "chicken 1x(6+6)kg", "chicken frozen chilled", "chicken MDM meat", "700500 horse frozen"):
            with self.subTest(text=text):
                result = build_facts(text, [])
                self.assertFalse(result["ready"])
                self.assertEqual(result["facts"], {})
                self.assertTrue(result["issues"])

    def test_fro_requires_exact_sku_and_product(self):
        source = self.source.replace("frozen", "fro")
        for evidence in ([], [self.source.replace("700500", "700501")], [self.source.replace("Chicken", "Turkey")], ["700500 Chicken MDM fat 18.40% 1x12kg fresh"]):
            self.assertFalse(build_facts(source, evidence)["ready"])
        result = build_facts(source, [self.source])
        self.assertTrue(result["ready"])
        self.assertEqual(result["facts"]["state"], "frozen")
        self.assertEqual(result["fact_sources"]["state"], {"source": "evidence", "evidence_index": 0})

    def test_matching_evidence_contradictions_block(self):
        for replacement in (self.source.replace("Chicken", "Turkey"), self.source.replace("18.40", "19.40"), self.source.replace("1x12", "2x12"), self.source.replace("12kg", "13kg"), self.source.replace("frozen", "fresh"), self.source.replace("MDM", "meat"), self.source.replace("Chicken", "horse"), self.source + " organic"):
            with self.subTest(evidence=replacement):
                self.assertFalse(build_facts(self.source, [replacement])["ready"])

    def test_partial_same_sku_and_mixed_quotes_cannot_resolve_fro(self):
        source = self.source.replace("frozen", "fro")
        for quote in ("700500 Chicken frozen", "700500 Chicken MDM frozen", "700500 Chicken MDM fat 18.40% frozen", "700500 Chicken MDM 1x12kg frozen", self.source + "; 700501 Turkey frozen"):
            with self.subTest(quote=quote):
                self.assertFalse(build_facts(source, [quote])["ready"])
        result = build_facts(source, ["700500 Chicken MDM frozen", self.source.replace("700500", "700501")])
        self.assertFalse(result["ready"])
        self.assertEqual(result["facts"], {})

    def test_other_sku_does_not_contaminate_resolved_original(self):
        result = build_facts(self.source, [self.source.replace("700500", "700501").replace("18.40", "19.40")])
        self.assertTrue(result["ready"])

    def test_no_sku_requires_identity_and_numbers(self):
        source = "Chicken MDM fat 18.40% 1x12kg fro"
        for quote in ("Chicken frozen", "Chicken MDM frozen", "Chicken meat fat 18.40% 1x12kg frozen", "Chicken MDM fat 19.40% 1x12kg frozen", "Chicken MDM fat 18.40% 2x12kg frozen"):
            self.assertFalse(build_facts(source, [quote])["ready"])
        self.assertTrue(build_facts(source, [self.source])["ready"])
        self.assertFalse(build_facts("Chicken MDM fro", ["Chicken MDM frozen"])["ready"])

    def test_no_invented_facts_and_no_calculation(self):
        facts = build_facts("Chicken meat 2x0.500kg fresh", [])["facts"]
        rendered = render(facts, "compact_v1")
        self.assertEqual(rendered, "Vištienos mėsa, šviežia; pakuotė 2 x 0,500 kg.")
        self.assertIsNone(facts["fat_percent"])
        self.assertNotIn("origin", facts)
        self.assertNotIn("hs_code", facts)
        self.assertEqual(render(build_facts("fish", [])["facts"], "compact_v1"), "Žuvis.")

    def test_reject_uncontrolled_templates_and_fact_values(self):
        facts = build_facts(self.source, [])["facts"]
        with self.assertRaises(ValueError):
            render(facts, "write anything")
        for field, value in (("origin", "LT"), ("fat_percent", "18+2"), ("state", "fro"), ("product", "horse"), ("kind", "mechanically separated meat")):
            changed = copy.deepcopy(facts)
            changed[field] = value
            with self.assertRaises(ValueError):
                render(changed, "compact_v1")

    def test_no_fit_never_truncates_numbers(self):
        result = build_facts("Chicken fat " + "1" * 290 + "%", [])
        self.assertTrue(result["ready"])
        with self.assertRaisesRegex(ValueError, "no_fit"):
            render(result["facts"], "compact_v1")


if __name__ == "__main__":
    unittest.main()
