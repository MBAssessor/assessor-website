import unittest
from pydantic import ValidationError
from app.schemas.bap_user_certificates import BapUserCertRequestCreate


class TestBapPostgresContract(unittest.TestCase):
    def payload(self, **changes):
        return dict(first_name="Jonas", last_name="Jonaitis", full_name="Jonas Jonaitis",
                    email="jonas@example.invalid", **changes)

    def test_draft_default_and_legacy_pending(self):
        self.assertEqual(BapUserCertRequestCreate(**self.payload()).status, "draft")
        self.assertEqual(BapUserCertRequestCreate(**self.payload(status="pending")).status, "draft")

    def test_user_cannot_create_completed_request(self):
        for status in ("crt_uploaded", "pfx_generated", "archived", "anything"):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                BapUserCertRequestCreate(**self.payload(status=status))

    def test_identity_email_and_mode_rejected_before_database(self):
        for changes in ({"full_name": "Someone Else"}, {"first_name": " "},
                        {"email": "missing-at"}, {"email": "name@"},
                        {"generator_mode": "invalid"}):
            data=self.payload();data.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                BapUserCertRequestCreate(**data)

    def test_trimmed_identity_stays_consistent(self):
        data=self.payload();data.update(first_name=" Jonas ",last_name=" Jonaitis ",full_name=" Jonas Jonaitis ")
        result=BapUserCertRequestCreate(**data)
        self.assertEqual(result.full_name, f"{result.first_name} {result.last_name}")
