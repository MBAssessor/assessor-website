from copy import deepcopy
import unittest

from pydantic import ValidationError

from app.domain.preparation.description_composition import FactSelection, compose_description_claims
from app.domain.preparation.description_facts import (
    DescriptionFactsIn, evaluate_description_fact_claims,
)


def fact(prop, literal, kind="invoice", attribute=None, **source_changes):
    source = {
        "kind": kind, "source_key": kind + "-1", "version": "v1",
        "original_sha256": "a" * 64, "extraction_sha256": "b" * 64,
        "location": {"kind": "page_text", "locator": "line 1", "page": 1},
        "quote": "claim: " + literal, "claimed_current": True,
        "model": "A123", "article": "ART-1", "same_item_review_claimed": True,
    }
    source.update(source_changes)
    return {"property": prop, "attribute": attribute, "literal": literal, "source": source}


def payload(facts):
    return {"item": {"item_key": "goods-1", "model": "A123", "article": "ART-1"},
            "facts": facts}


def run(data, selected=()):
    policy = evaluate_description_fact_claims(data)
    by_literal = {candidate["literal"]: candidate["fact_id"] for candidate in policy["candidates"]}
    return compose_description_claims(
        data, expected_policy_result_fingerprint=policy["result_fingerprint"],
        selections=[{"fact_id": by_literal[literal], "reason": reason}
                    for literal, reason in selected])


class DescriptionCompositionTests(unittest.TestCase):
    def test_explicit_selection_order_provenance_and_separation(self):
        voltage = fact("specification", "230 V", "manufacturer_spec", "voltage")
        frequency = fact("specification", "50 Hz", "manufacturer_spec", "frequency")
        data = payload([voltage, fact("packaging", "2 boxes", "packing"),
                        fact("name", "Pump A123"), fact("material", "steel", "manufacturer_spec"),
                        frequency])
        choices = [("50 Hz", "read frequency"), ("steel", "read material"),
                   ("Pump A123", "read name"), ("2 boxes", "read packing"),
                   ("230 V", "read voltage")]
        before = deepcopy(data)
        result = run(data, choices)
        self.assertEqual(data, before)
        self.assertEqual(result["proposed_wording"],
                         "Pump A123; Material: steel; Specification (frequency): 50 Hz; "
                         "Specification (voltage): 230 V; Packaging: 2 boxes")
        self.assertEqual([x["property"] for x in result["proposed_property_provenance"]],
                         ["name", "material", "specification", "specification", "packaging"])
        self.assertEqual(result["proposed_property_provenance"][0]["selection_reason"], "read name")
        self.assertEqual(result["original_name_claims"][0]["literal"], "Pump A123")
        self.assertIn("fact_id", result["original_name_claims"][0])
        self.assertIn("source", result["original_name_claims"][0])
        for key in ("source_evidence_verified", "description_sufficiency_assessed", "complete",
                    "approved", "changed", "eligible_for_mapping", "business_rules_checked",
                    "ready_for_submission", "handoff_available"):
            self.assertIs(result[key], False)
        self.assertIsNone(result["approved_final_text"])
        data["facts"].reverse()
        reordered = run(data, list(reversed(choices)))
        self.assertEqual(result["proposed_wording"], reordered["proposed_wording"])
        self.assertEqual(result["proposed_property_provenance"], reordered["proposed_property_provenance"])
        self.assertEqual(result["composition_fingerprint"], reordered["composition_fingerprint"])

    def test_no_auto_selection_or_missing_property_completion(self):
        data = payload([fact("name", "Pump A123"), fact("material", "steel", "manufacturer_spec")])
        empty = run(data)
        self.assertIsNone(empty["proposed_wording"])
        self.assertIn("explicit_name_selection_required", empty["blockers"])
        named = run(data, [("Pump A123", "chosen source claim")])
        self.assertEqual(named["proposed_wording"], "Pump A123")
        self.assertEqual(len(named["proposed_property_provenance"]), 1)
        self.assertIs(named["description_sufficiency_assessed"], False)

    def test_all_available_conflicts_block_even_unselected_and_preserve_exact_literals(self):
        for other in (" steel ", "steél", "steel\u0301"):
            data = payload([fact("name", "Pump"), fact("material", "steel"),
                            fact("material", other, source_key="other")])
            result = run(data, [("Pump", "name")])
            self.assertIsNone(result["proposed_wording"])
            self.assertIn("differing_literals:material", result["blockers"])
            self.assertEqual(len(result["policy_report"]["properties"]), 7)
        data = payload([fact("name", "Pump"), fact("material", "steel")])
        result = run(data, [("Pump", "name"), ("steel", "literal")])
        self.assertIn("Material: steel", result["proposed_wording"])

    def test_exclusions_visible_and_cannot_be_selected(self):
        data = payload([fact("name", "Pump"),
                        fact("material", "plastic", "manufacturer_spec", model="WRONG"),
                        fact("purpose", "moving water", claimed_current=False)])
        report = run(data, [("Pump", "name")])
        self.assertEqual(report["proposed_wording"], "Pump")
        excluded = {x["literal"]: x for x in report["policy_report"]["candidates"]}
        self.assertIn("model_mismatch", excluded["plastic"]["policy_reasons"])
        self.assertIn("source_claimed_stale", excluded["moving water"]["policy_reasons"])
        policy = evaluate_description_fact_claims(data)
        with self.assertRaisesRegex(ValueError, "excluded_fact_selection"):
            compose_description_claims(data,
                expected_policy_result_fingerprint=policy["result_fingerprint"],
                selections=[{"fact_id": excluded["plastic"]["fact_id"], "reason": "choose"}])

    def test_selection_rejection_and_fingerprint_binding(self):
        data = payload([fact("name", "Pump"), fact("material", "steel"),
                        fact("material", "steel", source_key="other")])
        policy = evaluate_description_fact_claims(data)
        ids = {c["source"]["source_key"]: c["fact_id"] for c in policy["candidates"]}
        base = {"expected_policy_result_fingerprint": policy["result_fingerprint"]}
        for selections, error in (
            ([{"fact_id": "0" * 64, "reason": "x"}], "unknown_fact_selection"),
            ([{"fact_id": ids["invoice-1"], "reason": "x"}] * 2, "duplicate_fact_selection"),
            ([{"fact_id": ids["invoice-1"], "reason": "x"},
              {"fact_id": ids["other"], "reason": "y"}], "duplicate_property_selection"),
        ):
            # The two material IDs are obtained by their literal below to avoid
            # the shared invoice source key of the name claim.
            if error == "duplicate_property_selection":
                materials = [c["fact_id"] for c in policy["candidates"] if c["property"] == "material"]
                selections[0]["fact_id"], selections[1]["fact_id"] = materials
            with self.assertRaisesRegex(ValueError, error):
                compose_description_claims(data, **base, selections=selections)
        changed = deepcopy(data)
        changed["facts"][0]["source"]["version"] = "v2"
        with self.assertRaisesRegex(ValueError, "stale_policy_result_fingerprint"):
            compose_description_claims(changed, **base, selections=[])
        first = run(data, [("Pump", "reason one")])
        second = run(data, [("Pump", "reason two")])
        self.assertNotEqual(first["composition_fingerprint"], second["composition_fingerprint"])
        with self.assertRaises(ValidationError):
            compose_description_claims(data, **base,
                selections=[{"fact_id": first["selections"][0]["fact_id"], "reason": "ok", "approved": True}])
        for invalid in ("bad\nreason", "x" * 257, "\u202Eright-to-left"):
            with self.assertRaises((ValueError, ValidationError)):
                compose_description_claims(data, **base,
                    selections=[{"fact_id": first["selections"][0]["fact_id"], "reason": invalid}])

    def test_length_limit_without_truncation_and_mutated_prevalidated_input(self):
        name = "N" * 512
        data = payload([fact("name", name), fact("material", "steel")])
        named = run(data, [(name, "name")])
        self.assertEqual(named["proposed_wording"], name)
        too_long = run(data, [(name, "name"), ("steel", "material")])
        self.assertIsNone(too_long["proposed_wording"])
        self.assertIn("proposed_wording_too_long", too_long["blockers"])
        prevalidated = DescriptionFactsIn.model_validate(payload([fact("name", "Pump")]))
        fingerprint = evaluate_description_fact_claims(prevalidated)["result_fingerprint"]
        prevalidated.facts[0].source.claimed_current = "true"
        with self.assertRaises(ValidationError):
            compose_description_claims(prevalidated,
                expected_policy_result_fingerprint=fingerprint, selections=[])

    def test_strict_selection_types_and_mutated_prevalidated_selection(self):
        data = payload([fact("name", "Pump")])
        policy = evaluate_description_fact_claims(data)
        base = {"expected_policy_result_fingerprint": policy["result_fingerprint"]}
        chosen = policy["candidates"][0]["fact_id"]
        for selections in (({"fact_id": chosen, "reason": "why"},),
                           [{"fact_id": True, "reason": "why"}],
                           [{"fact_id": chosen, "reason": True}],
                           [{"fact_id": chosen, "reason": "why"}] * 201):
            with self.assertRaises((ValueError, ValidationError)):
                compose_description_claims(data, **base, selections=selections)
        selection = FactSelection(fact_id=chosen, reason="why")
        selection.reason = True
        with self.assertRaises(ValidationError):
            compose_description_claims(data, **base, selections=[selection])

    def test_exact_unicode_text_and_policy_exclusion_fingerprint(self):
        spaced = "  Pump  "
        self.assertEqual(run(payload([fact("name", spaced)]), [(spaced, "why")])["proposed_wording"], spaced)
        astral = "\U0001f600" * 512
        self.assertEqual(run(payload([fact("name", astral)]), [(astral, "why")])["proposed_wording"], astral)
        for unsafe in ("Pump\u202E", "Pump\u2028", "Pump\u200B"):
            data = payload([fact("name", unsafe)])
            with self.assertRaises(ValueError):
                run(data, [(unsafe, "why")])
        data = payload([fact("name", "Pump"), fact("material", "steel")])
        first = run(data, [("Pump", "why")])
        changed = deepcopy(data)
        changed["facts"][1]["source"]["claimed_current"] = False
        second = run(changed, [("Pump", "why")])
        self.assertNotEqual(first["policy_result_fingerprint"], second["policy_result_fingerprint"])
        self.assertNotEqual(first["composition_fingerprint"], second["composition_fingerprint"])
        stale = next(c for c in second["policy_report"]["candidates"] if c["literal"] == "steel")
        self.assertIn("source_claimed_stale", stale["policy_reasons"])


if __name__ == "__main__":
    unittest.main()
