"""Preserve server-owned case links across summary writers, synthetic only."""
import os
import threading
import unittest
from unittest.mock import patch
from sqlalchemy import event
from app.models import OrderDraft
from app.domain.drafts.service import _apply_summary_patch, _build_draft_summary
from app.domain.preparation import saved_forms
import test_preparation_form_save as fixtures


class SavedFormWriterTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.PreparationFormSaveTests()
        self.helper.setUp();self.addCleanup(self.helper.doCleanups)
        self.fixture=self.helper.fixture

    def assert_refresh_preserves_link(self,writer):
        with self.fixture.sessions() as stale:
            cached=stale.get(OrderDraft,1)
            self.assertNotIn(saved_forms.LEDGER_KEY,cached.extracted_data)
            with self.fixture.sessions() as db:result=self.helper.save(db)
            self.assertNotIn(saved_forms.LEDGER_KEY,cached.extracted_data)
            writer(stale)
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(OrderDraft,1).extracted_data[saved_forms.LEDGER_KEY]["items"][0]["record_id"],result["id"])

    def test_patch_refreshes_stale_identity_before_replacing_json(self):
        self.assert_refresh_preserves_link(lambda db:_apply_summary_patch(db,draft_id=1,summary_patch={"instructions":{"temperature":"+4 C"}},actor_user_id=1))

    def test_summary_build_refreshes_stale_identity_before_replacing_json(self):
        self.assert_refresh_preserves_link(lambda db:_build_draft_summary(db,draft_id=1,actor_user_id=1))

    @unittest.skipUnless(os.environ.get("DOCUMENT_PIPELINE_TEST_PG_DSN"),"private PostgreSQL concurrency test")
    def test_postgresql_summary_waits_for_save_lock_and_keeps_committed_link(self):
        loaded=threading.Event();linked=threading.Event();writing=threading.Event();release=threading.Event();writer_done=threading.Event()
        failures=[]
        original=saved_forms.link_saved_form
        def paused_link(*args):
            result=original(*args);linked.set()
            if not release.wait(5):raise AssertionError("synthetic lock release timed out")
            return result
        def writer():
            try:
                with self.fixture.sessions() as db:
                    db.get(OrderDraft,1);loaded.set()
                    if not linked.wait(5):raise AssertionError("save not linked")
                    writing.set()
                    _apply_summary_patch(db,draft_id=1,summary_patch={"instructions":{"temperature":"+4 C"}},actor_user_id=1)
            except BaseException as exc:failures.append(exc)
            finally:writer_done.set()
        def saver():
            try:
                if not loaded.wait(5):raise AssertionError("writer not loaded")
                with self.fixture.sessions() as db:self.helper.save(db)
            except BaseException as exc:failures.append(exc);linked.set()
        with patch.object(saved_forms,"link_saved_form",side_effect=paused_link):
            threads=[threading.Thread(target=writer),threading.Thread(target=saver)]
            for thread in threads:thread.start()
            try:
                self.assertTrue(linked.wait(5));self.assertTrue(writing.wait(5))
                self.assertFalse(writer_done.wait(.15),"summary write bypassed held draft row lock")
            finally:
                release.set()
                for thread in threads:thread.join(7)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        if failures:raise failures[0]
        with self.fixture.sessions() as db:
            data=db.get(OrderDraft,1).extracted_data
            self.assertEqual(len(data[saved_forms.LEDGER_KEY]["items"]),1)
            self.assertEqual(data["summary"]["instructions"]["temperature"],"+4 C")


if __name__=="__main__":unittest.main()
