"""Read-only preflight of a linked EX form on a synthetic database."""
import hashlib
import json
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.form_preflight import inspect_saved_form_preflight
from app.models import OrderDraft
import test_preparation_form_save as fixtures


class PreparationFormPreflightTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormSaveTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        with self.fixture.sessions() as db:
            self.record_id = self.helper.save(db)["id"]

    def inspect(self, actor=1, record_id=None):
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            return inspect_saved_form_preflight(1, actor, record_id or self.record_id)

    def modify_latest(self, change, version=None):
        with self.fixture.sessions() as db:
            row = db.execute(text("SELECT dataset_json,version_no FROM record_datasets "
                                  "WHERE record_id=:id ORDER BY version_no DESC LIMIT 1"),
                             {"id": self.record_id}).mappings().first()
            data = json.loads(row["dataset_json"])
            change(data)
            encoded = json.dumps(data, ensure_ascii=False, sort_keys=True)
            sha = hashlib.sha256(encoded.encode()).hexdigest()
            if version is None:
                db.execute(text("UPDATE record_datasets SET dataset_json=:data,dataset_sha256=:sha "
                                "WHERE record_id=:id AND version_no=:version"),
                           {"data": encoded, "sha": sha, "id": self.record_id,
                            "version": row["version_no"]})
            else:
                db.execute(text("INSERT INTO record_datasets(record_id,version_no,dataset_json,"
                                "dataset_sha256,status) VALUES(:id,:version,:data,:sha,'draft')"),
                           {"id": self.record_id, "version": version, "data": encoded, "sha": sha})
            db.commit()

    def test_linked_form_preflight_is_read_only_and_retains_existing_review_errors(self):
        with self.fixture.sessions() as db:
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
        first = self.inspect()
        second = self.inspect()
        self.assertEqual(first, second)
        self.assertEqual(first["record_id"], self.record_id)
        self.assertEqual(first["version_no"], 1)
        self.assertEqual(first["goods_comparison"]["canonical_count"], 1)
        self.assertEqual(first["goods_comparison"]["dataset_count"], 0)
        self.assertFalse(first["goods_comparison"]["matches"])
        self.assertFalse(first["dataset_validation"]["ok"])
        self.assertTrue(any(e["path"] == "metadata.template_review_required"
                            for e in first["dataset_validation"]["errors"]))
        for key in ("changed", "business_rules_checked", "ready_for_submission", "handoff_available"):
            self.assertFalse(first[key])
        with self.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
        self.assertEqual(before, after)

    def test_latest_version_and_fingerprint_change_without_origin_change(self):
        first = self.inspect()
        self.modify_latest(lambda data: data["metadata"].update(source_name="new version"), version=2)
        latest = self.inspect()
        self.assertEqual(latest["version_no"], 2)
        self.assertNotEqual(latest["dataset_id"], first["dataset_id"])
        self.assertNotEqual(latest["dataset_sha256"], first["dataset_sha256"])
        self.assertNotEqual(latest["fingerprint"], first["fingerprint"])

    def test_goods_projection_uses_exact_number_description_and_hs6_kn2_only(self):
        def change(data):
            goods = next(child for child in data["metadata"]["declaration_template"]["children"]
                         if child["tag"] == "GoodsShipment")
            item = next(child for child in goods["children"] if child["tag"] == "GoodsItem")
            next(child for child in item["children"] if child["tag"] == "goodsItemNumber")["text"] = "1"
            next(child for child in item["children"] if child["tag"] == "descriptionOfGoods")["text"] = "Original goods"
            code = next(child for child in item["children"] if child["tag"] == "CommodityCode")
            next(child for child in code["children"] if child["tag"] == "harmonisedSystemSubheadingCode")["text"] = "123456"
            next(child for child in code["children"] if child["tag"] == "combinedNomenclatureCode")["text"] = "78"
            data["goods_items"] = [{"line_no": 1, "commodity_code": "12345678",
                                    "description": "Original goods", "gross_mass": 999}]
            data["metadata"]["template_review_required"] = False
        self.modify_latest(change, version=2)
        result = self.inspect()
        self.assertEqual(result["projected_goods"], [{"line_no": 1,
                          "commodity_code": "12345678", "description": "Original goods"}])
        self.assertTrue(result["goods_comparison"]["matches"])
        self.assertEqual(result["goods_comparison"]["items"][0]["issues"], [])
        self.assertTrue(result["dataset_validation"]["ok"])
        self.assertIn("business_rule_coverage_incomplete", result["blockers"])
        self.assertFalse(result["ready_for_submission"])

    def test_invalid_codes_and_number_are_not_guessed(self):
        def change(data):
            goods = next(child for child in data["metadata"]["declaration_template"]["children"]
                         if child["tag"] == "GoodsShipment")
            item = next(child for child in goods["children"] if child["tag"] == "GoodsItem")
            next(child for child in item["children"] if child["tag"] == "goodsItemNumber")["text"] = "01"
            code = next(child for child in item["children"] if child["tag"] == "CommodityCode")
            next(child for child in code["children"] if child["tag"] == "harmonisedSystemSubheadingCode")["text"] = "12345"
            next(child for child in code["children"] if child["tag"] == "combinedNomenclatureCode")["text"] = "7"
        self.modify_latest(change, version=2)
        row = self.inspect()["goods_comparison"]["items"][0]
        self.assertEqual(row["goods_item_number"], "01")
        self.assertIsNone(row["line_no"])
        self.assertEqual(row["commodity_code"], "")
        self.assertIn("hs6_invalid", row["issues"])
        self.assertIn("kn2_invalid", row["issues"])

    def test_long_number_stays_original_but_cannot_become_unbounded_integer(self):
        long_number = "9" * 500
        def change(data):
            goods = next(child for child in data["metadata"]["declaration_template"]["children"]
                         if child["tag"] == "GoodsShipment")
            item = next(child for child in goods["children"] if child["tag"] == "GoodsItem")
            next(child for child in item["children"] if child["tag"] == "goodsItemNumber")["text"] = long_number
        self.modify_latest(change, version=2)
        row = self.inspect()["goods_comparison"]["items"][0]
        self.assertEqual(row["goods_item_number"], long_number)
        self.assertIsNone(row["line_no"])
        self.assertIn("goods_item_number_invalid", row["issues"])

    def test_generic_records_writer_latest_version_can_be_inspected_without_writes(self):
        from app.api.v1.endpoints import records as records_api
        from app.models import User

        with self.fixture.sessions() as db:
            origin = db.execute(text("SELECT dataset_json,dataset_sha256 FROM record_datasets "
                                     "WHERE record_id=:id AND version_no=1"),
                                {"id": self.record_id}).mappings().one()
            origin = dict(origin)
            data = json.loads(origin["dataset_json"])
            data["metadata"]["source_name"] = "Synthetic generic Records continuation"
            result = records_api.create_record_dataset(
                self.record_id, records_api.RecordDatasetCreateIn(dataset_json=data),
                fixtures.request(), db, db.get(User, 1))
            latest = dict(db.execute(text("SELECT dataset_json,dataset_sha256,status FROM record_datasets "
                                          "WHERE id=:id"), {"id": result.id}).mappings().one())
            self.assertNotEqual(hashlib.sha256(latest["dataset_json"].encode()).hexdigest(),
                                latest["dataset_sha256"])
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
        report = self.inspect()
        self.assertEqual((report["dataset_id"], report["version_no"], report["dataset_status"]),
                         (result.id, 2, "draft"))
        self.assertFalse(report["ready_for_submission"])
        with self.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
            self.assertEqual(before, after)
            self.assertEqual(origin, dict(db.execute(text("SELECT dataset_json,dataset_sha256 "
                "FROM record_datasets WHERE record_id=:id AND version_no=1"),
                {"id": self.record_id}).mappings().one()))
            self.assertEqual(latest, dict(db.execute(text("SELECT dataset_json,dataset_sha256,status "
                "FROM record_datasets WHERE id=:id"), {"id": result.id}).mappings().one()))

    def test_latest_profile_mismatch_fails_closed(self):
        self.modify_latest(lambda data: data["metadata"].update(customs_form_id="im-wrong"), version=2)
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as error:
            self.inspect()
        self.assertEqual(error.exception.errors, ["preflight_dataset_profile_mismatch"])

    def test_malformed_latest_json_fails_before_sha_or_form_inspection(self):
        self.modify_latest(lambda data: data["metadata"].update(source_name="new version"), version=2)
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE record_datasets SET dataset_json=:bad WHERE record_id=:id "
                            "AND version_no=2"), {"id": self.record_id, "bad": "{bad"})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as error:
            self.inspect()
        self.assertEqual(error.exception.errors, ["preflight_dataset_invalid_json"])

    def test_unlinked_foreign_or_corrupt_origin_reveal_no_record_content(self):
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.inspect(record_id=self.record_id + 100)
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET client_id=2,lrn='FOREIGN-SECRET' WHERE id=:id"),
                       {"id": self.record_id})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as error:
            self.inspect()
        self.assertNotIn("FOREIGN-SECRET", repr(error.exception.errors))

    def test_latest_sha_tamper_fails_closed(self):
        self.modify_latest(lambda data: data["metadata"].update(source_name="new version"), version=2)
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE record_datasets SET dataset_sha256=:sha "
                            "WHERE record_id=:id AND version_no=2"),
                       {"id": self.record_id, "sha": "0" * 64})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as error:
            self.inspect()
        self.assertEqual(error.exception.errors, ["preflight_dataset_sha_mismatch"])

    def test_draft_access_is_checked_before_link_or_dataset(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.inspect(actor=2)


if __name__ == "__main__":
    unittest.main()
