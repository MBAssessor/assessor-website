"""Review acknowledgements require an actual JSON boolean true."""
import json
import unittest

from pydantic import ValidationError

from app.domain.preparation.contracts import (
    DeclarationProposalIn,
    DraftReviewIn,
    GoodsProjectionIn,
    GoodsProjectionRefreshIn,
    PreparationFormSourceIn,
    ReviewArtifactIn,
)


SHA = "a" * 64


CASES = (
    (ReviewArtifactIn, "reviewed_binding", {
        "record_id": 1, "dataset_id": 2, "sender_role": "declarant",
        "expected_source_fingerprint": SHA,
    }),
    (DeclarationProposalIn, "reviewed_scope", {
        "fields": ["currency"], "expected_evidence_fingerprint": SHA,
    }),
    (PreparationFormSourceIn, "reviewed_scope", {
        "draft_id": 1, "fields": ["currency"],
        "expected_evidence_fingerprint": SHA, "expected_proposal_fingerprint": SHA,
    }),
    (GoodsProjectionIn, "reviewed_projection", {
        "expected_dataset_id": 1, "expected_dataset_sha256": SHA,
        "expected_preflight_fingerprint": SHA, "reason": "Reviewed projection",
    }),
    (GoodsProjectionRefreshIn, "reviewed_projection", {
        "expected_dataset_id": 1, "expected_dataset_sha256": SHA,
        "expected_preflight_fingerprint": SHA, "reason": "Reviewed refresh",
        "reviewed_correspondence": True,
    }),
    (GoodsProjectionRefreshIn, "reviewed_correspondence", {
        "expected_dataset_id": 1, "expected_dataset_sha256": SHA,
        "expected_preflight_fingerprint": SHA, "reason": "Reviewed refresh",
        "reviewed_projection": True,
    }),
    (DraftReviewIn, "reviewed_snapshot", {
        "request_id": "6d40d0f7-9328-4c81-b450-38fb60b986ae",
        "expected_dataset_id": 1, "expected_dataset_sha256": SHA,
        "expected_preflight_fingerprint": SHA, "reason": "Reviewed snapshot",
    }),
)


class PreparationReviewContractsTests(unittest.TestCase):
    def test_only_explicit_true_is_accepted_from_python_and_json(self):
        invalid_values = (1, 1.0, False, 0, "true", "1", None)
        for model, field, base in CASES:
            with self.subTest(model=model.__name__, field=field, value=True):
                payload = {**base, field: True}
                self.assertIs(model.model_validate(payload).__dict__[field], True)
                self.assertIs(model.model_validate_json(json.dumps(payload)).__dict__[field], True)
            for value in invalid_values:
                with self.subTest(model=model.__name__, field=field, value=value):
                    payload = {**base, field: value}
                    with self.assertRaises(ValidationError):
                        model.model_validate(payload)
                    with self.assertRaises(ValidationError):
                        model.model_validate_json(json.dumps(payload))
            with self.subTest(model=model.__name__, field=field, value="omitted"):
                with self.assertRaises(ValidationError):
                    model.model_validate(base)
                with self.assertRaises(ValidationError):
                    model.model_validate_json(json.dumps(base))

    def test_schema_retains_required_const_true(self):
        for model, field, _ in CASES:
            with self.subTest(model=model.__name__, field=field):
                schema = model.model_json_schema()
                self.assertIn(field, schema["required"])
                self.assertIs(schema["properties"][field]["const"], True)


if __name__ == "__main__":
    unittest.main()
