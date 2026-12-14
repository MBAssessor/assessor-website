"""Optional display reads must never weaken strict proof/authentication gates."""
import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from sqlalchemy import text
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import review_artifact as review
import test_attachment_packages as fixtures


class OptionalReviewReadTests(unittest.TestCase):
    def test_real_missing_read_is_empty_only_when_requested_and_never_writes(self):
        helper=fixtures.AttachmentPackageTests();helper.setUp();self.addCleanup(helper.doCleanups)
        def counts():
            with helper.sessions() as db:
                return [db.execute(text('SELECT count(*) FROM '+t)).scalar_one()
                        for t in ('order_drafts','audit_log')]
        before=counts()
        self.assertIsNone(review.get_review_artifact(1,1,missing_ok=True))
        with self.assertRaises(packages.DeclarationAttachmentConflictError) as error:
            review.get_review_artifact(1,1)
        self.assertEqual(str(error.exception),'declaration_review_artifact_missing')
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            review.get_review_artifact(1,2,missing_ok=True)
        with self.assertRaises(packages.DeclarationAttachmentNotFoundError):
            review.get_review_artifact(999,1,missing_ok=True)
        self.assertEqual(before,counts())

    def test_optional_read_never_hides_stale_tampered_or_unexpected_failures(self):
        class Session:
            def __enter__(self):return self
            def __exit__(self,*args):return False
        with patch.object(packages,'SessionLocal',return_value=Session()):
            for exc in (packages.DeclarationAttachmentConflictError('declaration_review_artifact_stale'),
                        packages.DeclarationAttachmentConflictError('attachment_package_approval_required'),
                        packages.DeclarationAttachmentValidationError(['review_artifact_digest_mismatch']),
                        RuntimeError('unexpected')):
                with self.subTest(error=type(exc).__name__), patch.object(review,'_read',side_effect=exc):
                    with self.assertRaises(type(exc)):review.get_review_artifact(1,1,missing_ok=True)
            artifact={'state':'prepared_for_review','ready_for_submission':False,'xml_text':'existing unchanged'}
            with patch.object(review,'_read',return_value=artifact):
                self.assertIs(review.get_review_artifact(1,1,missing_ok=True),artifact)


class StockDateNormalizationTests(unittest.TestCase):
    def test_aware_and_offset_text_use_same_UTC_instant_for_overdue(self):
        from app.api.v1.endpoints.records import _as_datetime
        aware=datetime(2026,1,2,1,30,tzinfo=timezone(timedelta(hours=3)))
        expected=datetime(2026,1,1,22,30)
        self.assertEqual(_as_datetime(aware),expected)
        self.assertEqual(_as_datetime('2026-01-02T01:30:00+03:00'),expected)
        self.assertEqual(_as_datetime('2026-01-01T22:30:00Z'),expected)
        self.assertEqual((datetime(2026,4,12)-_as_datetime(aware)).days,100)

    def test_naive_UTC_is_preserved_and_unknown_dates_stay_unknown(self):
        from app.api.v1.endpoints.records import _as_datetime
        naive=datetime(2026,1,1)
        self.assertIs(_as_datetime(naive),naive)
        for value in (None,'','not-a-date',{}):self.assertIsNone(_as_datetime(value))


if __name__=='__main__':unittest.main()
