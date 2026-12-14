"""Selected v3 review observations; PostgreSQL integration uses private fixtures."""

import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import event, text
from sqlalchemy.orm import sessionmaker

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_review_bundle as bundle
import test_preparation_description_context_reviews as review_fixtures


def request(**changes):
    value = {'expected_ledger_revision': 0, 'expected_dataset_id': 1,
             'expected_dataset_sha256': 'a' * 64,
             'expected_preflight_fingerprint': 'b' * 64,
             'target_goods_item_number': 1, 'expected_target_sha256': 'c' * 64,
             'receipt_sha256s': ['d' * 64]}
    value.update(changes)
    return value


class ReviewBundleDtoTests(unittest.TestCase):
    def test_strict_bounded_request(self):
        self.assertEqual(bundle.DescriptionReviewBundleIn.model_validate(request()).expected_ledger_revision, 0)
        bad = [request(expected_ledger_revision=True), request(expected_dataset_id=0),
               request(target_goods_item_number=True), request(receipt_sha256s=('d' * 64,)),
               request(receipt_sha256s=[]), request(receipt_sha256s=['d' * 64] * 2),
               request(receipt_sha256s=[f'{number:064x}' for number in range(21)]),
               request(receipt_sha256s=[True]), request(receipt_sha256s=[['d' * 64]]),
               request(receipt_sha256s=['D' * 64]), request(extra=True)]
        for payload in bad:
            with self.subTest(payload=repr(payload)[:90]), self.assertRaises(ValidationError):
                bundle.DescriptionReviewBundleIn.model_validate(payload)
        prevalidated = bundle.DescriptionReviewBundleIn.model_validate(request())
        prevalidated.receipt_sha256s[0] = 'bad'
        with self.assertRaises(ValidationError):
            bundle.DescriptionReviewBundleIn.model_validate(prevalidated)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ReviewBundlePgTests(unittest.TestCase):
    def setUp(self):
        self.helper = review_fixtures.RevisionReviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.sessions = sessionmaker(bind=self.helper.helper.base.app_engine)

    def reviews_for_one_target(self):
        first = self.helper.save()['entries'][0]
        second_payload = {**self.helper.payload, 'request_id': str(uuid4()), 'expected_revision': 1}
        second = self.helper.save(second_payload)['entries'][1]
        return first, second

    def payload_for(self, entries):
        preview = entries[0]['link_receipt']
        return request(expected_ledger_revision=len(entries),
                       expected_dataset_id=preview['dataset_id'],
                       expected_dataset_sha256=preview['dataset_sha256'],
                       expected_preflight_fingerprint=preview['preflight_fingerprint'],
                       target_goods_item_number=preview['target']['goods_item_number'],
                       expected_target_sha256=preview['target']['target_sha256'],
                       receipt_sha256s=[entry['receipt_sha256'] for entry in entries])

    def observe(self, db, payload, *, actor_id=1, record_id=None):
        return bundle.observe_description_review_bundle_in_session(
            db, schema=self.helper.helper.schema, draft_id=1, actor_id=actor_id,
            record_id=self.helper.record_id if record_id is None else record_id,
            payload=payload)

    def test_two_selected_receipts_deterministic_no_dml_and_nonexhaustive(self):
        first, second = self.reviews_for_one_target()
        data = self.payload_for([first, second])
        writes = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE')):
                writes.append(statement)
        event.listen(self.helper.helper.base.app_engine, 'before_cursor_execute', capture)
        try:
            with self.sessions() as db:
                before = db.execute(text('SELECT count(*) FROM audit_log')).scalar_one()
                result = self.observe(db, data)
                again = self.observe(db, {**data, 'receipt_sha256s': list(reversed(data['receipt_sha256s']))})
                after = db.execute(text('SELECT count(*) FROM audit_log')).scalar_one()
                one = self.observe(db, {**data, 'receipt_sha256s': [first['receipt_sha256']]})
            self.assertEqual(before, after)
            self.assertEqual(writes, [])
            self.assertEqual(result, again)
            self.assertEqual([entry['receipt_sha256'] for entry in result['selected_entries']],
                             [first['receipt_sha256'], second['receipt_sha256']])
            self.assertEqual(len(result['observations']), 2)
            self.assertTrue(all(item['dataset_history']['state'] ==
                                'unchanged_in_retained_versions' for item in result['observations']))
            self.assertEqual(result['ledger_revision'], 2)
            self.assertEqual(len(result['result_sha256']), 64)
            for key in ('source_change_history_verified', 'context_change_history_verified',
                        'protection_verified', 'semantic_fact_verified', 'source_evidence_verified',
                        'approved', 'changed', 'eligible_for_mapping', 'business_rules_checked',
                        'ready_for_submission', 'handoff_available', 'selection_exhaustive'):
                self.assertIs(result[key], False)
            self.assertIs(result['requires_reverification'], True)
            self.assertEqual(one['unselected_matching_receipt_sha256s'], [second['receipt_sha256']])
        finally:
            event.remove(self.helper.helper.base.app_engine, 'before_cursor_execute', capture)

    def test_auth_record_target_revision_receipt_and_session_guards(self):
        first, second = self.reviews_for_one_target()
        data = self.payload_for([first, second])
        with self.sessions() as db, patch.object(bundle.document_batch,
                '_observe_document_batch_in_session') as source:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.observe(db, data, actor_id=2)
            source.assert_not_called()
        cases = [({**data, 'expected_ledger_revision': 1}, None),
                 ({**data, 'target_goods_item_number': data['target_goods_item_number'] + 1}, None),
                 ({**data, 'receipt_sha256s': ['0' * 64]}, None),
                 (data, self.helper.record_id + 999)]
        for altered, record in cases:
            with self.sessions() as db, self.assertRaises((packages.DeclarationAttachmentConflictError,
                    packages.DeclarationAttachmentNotFoundError)):
                self.observe(db, altered, record_id=record)
            # A failed nested observation leaves a subsequent caller session usable.
        with self.sessions() as db:
            self.assertEqual(self.observe(db, data)['ledger_revision'], 2)
        with self.sessions() as db, patch.object(bundle.document_batch,
                '_observe_document_batch_in_session') as source:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.observe(db, data)
            source.assert_not_called()
        with self.sessions() as db:
            def broken_sql(*args, **kwargs):
                db.execute(text('SELECT * FROM description_bundle_missing_synthetic_table'))
            with patch.object(bundle.document_batch, '_observe_document_batch_in_session',
                    side_effect=broken_sql), self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.observe(db, data)
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
        with self.sessions() as db:
            db.info['unused'] = True
            # A dirty session is rejected before any source.
            from app.models import OrderDraft
            draft = db.get(OrderDraft, 1)
            draft.status = 'synthetic-dirty'
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.observe(db, data)
            db.rollback()

    def test_source_change_restore_and_second_pass_catches_earlier_change(self):
        first, second = self.reviews_for_one_target()
        data = self.payload_for([first, second])
        real = bundle.document_batch._content_pass
        calls = 0
        def alter_earlier_on_second_pass(*args, **kwargs):
            nonlocal calls
            calls += 1
            result = real(*args, **kwargs)
            if calls == 1:
                args[0].execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                                {'v': 'synthetic-mid-bundle', 'id': self.helper.ingest_id})
            return result
        with self.sessions() as db, patch.object(bundle.document_batch,
                '_content_pass', side_effect=alter_earlier_on_second_pass):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.observe(db, data)
            self.assertEqual(calls, 2)
            self.assertIsNone(db.execute(text('SELECT scanner_version FROM document_ingests WHERE id=:id'),
                                         {'id': self.helper.ingest_id}).scalar_one())
        with self.sessions() as db:
            self.assertEqual(self.observe(db, data)['ledger_revision'], 2)
        for value in ('synthetic-change', None):
            with self.helper.helper.base.app_engine.begin() as connection:
                connection.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                                   {'v': value, 'id': self.helper.ingest_id})
        with self.sessions() as db, self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.observe(db, data)

    def test_final_binding_after_last_history_and_old_receipt_terminates(self):
        first, second = self.reviews_for_one_target()
        data = self.payload_for([first, second])
        real_history = bundle._load_retained_history_in_session
        history_calls = 0
        def after_last_history(*args, **kwargs):
            nonlocal history_calls
            result = real_history(*args, **kwargs)
            history_calls += 1
            if history_calls == 4:
                args[0].execute(text("UPDATE record_datasets SET status='submitted' WHERE id=:id"),
                                {'id': data['expected_dataset_id']})
            return result
        with self.sessions() as db, patch.object(bundle, '_load_retained_history_in_session',
                side_effect=after_last_history):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.observe(db, data)
            self.assertEqual(db.execute(text('SELECT status FROM record_datasets WHERE id=:id'),
                                        {'id': data['expected_dataset_id']}).scalar_one(), 'draft')
        self.assertEqual(history_calls, 4)
        with self.sessions() as db:
            self.assertEqual(self.observe(db, data)['ledger_revision'], 2)

        # The final full-chain load may complete while an ingest revision
        # changes and returns to the same current column value. The live batch
        # metadata gate after that load must still notice the new revision.
        history_calls = 0
        def restore_ingest_after_last_history(*args, **kwargs):
            nonlocal history_calls
            result = real_history(*args, **kwargs)
            history_calls += 1
            if history_calls == 4:
                for value in ('synthetic-after-history', None):
                    args[0].execute(text(
                        'UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                        {'v': value, 'id': self.helper.ingest_id})
            return result
        with self.sessions() as db, patch.object(bundle, '_load_retained_history_in_session',
                side_effect=restore_ingest_after_last_history):
            event_query = text(
                'SELECT count(*), max(revision) FROM preparation_ingest_events WHERE ingest_id=:id')
            event_params = {'id': self.helper.ingest_id}
            events_before = tuple(db.execute(event_query, event_params).one())
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.observe(db, data)
            self.assertEqual(history_calls, 4)
            self.assertEqual(tuple(db.execute(event_query, event_params).one()), events_before)
            self.assertIsNone(db.execute(text(
                'SELECT scanner_version FROM document_ingests WHERE id=:id'),
                {'id': self.helper.ingest_id}).scalar_one())
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
        with self.sessions() as db:
            self.assertEqual(self.observe(db, data)['ledger_revision'], 2)


if __name__ == '__main__':
    unittest.main()
