"""Synthetic scoped journal, actual SQL audit rollback; no declaration writes."""
from copy import deepcopy
from uuid import uuid4
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from sqlalchemy import select, text, event
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_reviews as reviews
from app.models import OrderDraft
from app.models.document_ingest import DocumentIngest
from app.models.audit_log import AuditLog
import test_preparation_description_links as fixtures


class DescriptionReviewTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DescriptionLinkTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.record_id = self.helper.record_id
        self.payload = {'request_id': str(uuid4()), 'expected_revision': 0,
            'expected_link_fingerprint': self.helper.preview()['fingerprint'], 'link': deepcopy(self.helper.payload),
            'reviewed_correspondence': True, 'correspondence_reason': 'Exact shipment item checked against source',
            'reviewed_source_role': True, 'source_role_reason': 'Document authorship reviewed by synthetic staff',
            'reviewed_property': True, 'property_reason': 'The quoted literal describes this property'}

    def save(self, payload=None, actor=1):
        return reviews.record_description_review(1, actor, self.record_id, self.payload if payload is None else payload)

    def inspect(self):
        return reviews.inspect_description_reviews(1, 1)

    def test_append_and_exact_retry_leave_dataset_and_sources_unchanged(self):
        with self.fixture.sessions() as db:
            before = list(db.execute(text('SELECT dataset_json,dataset_sha256 FROM record_datasets ORDER BY id')))
        first = self.save()
        second = self.save()
        self.assertTrue(first['changed'])
        self.assertTrue(second['replayed'])
        self.assertFalse(second['changed'])
        self.assertEqual(first['entries'], second['entries'])
        self.assertEqual(self.helper.preview()['fingerprint'], self.payload['expected_link_fingerprint'])
        entry = first['entries'][0]
        self.assertEqual(entry['actor_id'], 1)
        self.assertIn('+00:00', entry['recorded_at'])
        with self.fixture.sessions() as db:
            self.assertEqual(before, list(db.execute(text('SELECT dataset_json,dataset_sha256 FROM record_datasets ORDER BY id'))))
            self.assertEqual(len(list(db.scalars(select(AuditLog).where(AuditLog.event_type == 'preparation_description_review_recorded')))), 1)
        for flag in ('approved', 'eligible_for_mapping', 'business_rules_checked', 'ready_for_submission', 'handoff_available'):
            self.assertIs(first[flag], False)
        self.assertTrue(first['requires_freshness_check'])

    def test_distinct_uuid_or_actor_intent_cannot_reuse_revision(self):
        self.save()
        for changed in ({'request_id': str(uuid4())}, {'property_reason': 'A different reason'}):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.save(dict(self.payload, **changed))
        self.assertEqual(self.inspect()['revision'], 1)

    def test_all_three_separate_reviews_and_reasons_required(self):
        for key in ('reviewed_correspondence', 'reviewed_source_role', 'reviewed_property'):
            with self.assertRaises(ValidationError):
                self.save(dict(self.payload, **{key: False}))
        for key in ('correspondence_reason', 'source_role_reason', 'property_reason'):
            with self.assertRaises(ValidationError):
                self.save(dict(self.payload, **{key: ' '}))
        dto = reviews.ReviewIn.model_validate(self.payload)
        dto.link.evidence.request.literal = 'plastic'
        with self.assertRaises(ValidationError):
            self.save(dto)
        self.assertEqual(self.inspect()['revision'], 0)

    def test_stale_link_fingerprint_never_appends(self):
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.save(dict(self.payload, expected_link_fingerprint='a' * 64))
        self.assertEqual(self.inspect()['revision'], 0)

    def test_cross_tenant_rejected_before_preview(self):
        with patch.object(reviews.links, 'preview_description_link_in_session') as read:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.save(actor=2)
            read.assert_not_called()

    def test_real_audit_insert_failure_rolls_back_append(self):
        def fail(_c, _cur, sql, _p, _ctx, _many):
            if sql.lstrip().upper().startswith('INSERT INTO AUDIT_LOG'):
                raise RuntimeError('synthetic SQL audit failure')
        event.listen(self.fixture.engine, 'before_cursor_execute', fail)
        try:
            with self.assertRaises(RuntimeError):
                self.save()
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', fail)
        self.assertEqual(self.inspect()['revision'], 0)
        self.assertTrue(self.save()['changed'])

    def test_historical_retry_after_source_change_never_claims_current(self):
        first = self.save()
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.extraction = dict(job.extraction, text='changed')
            db.commit()
        replay = self.save()
        self.assertEqual(replay['entries'], first['entries'])
        self.assertTrue(replay['requires_freshness_check'])
        self.assertFalse(replay['approved'])
        self.assertNotIn('current', replay)

    def test_corrupted_journal_rejected_not_replaced(self):
        self.save()
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data[reviews.KEY]['entries'][0]['request']['property_reason'] = 'tampered reason'
            draft.extracted_data = data
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.inspect()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.save()

    def test_next_revision_preserves_previous_review_receipt(self):
        first = self.save()
        payload = deepcopy(self.payload)
        payload.update(request_id=str(uuid4()), expected_revision=1, property_reason='Second explicit scoped review')
        second = self.save(payload)
        self.assertEqual(second['revision'], 2)
        self.assertEqual(second['entries'][0], first['entries'][0])

    def test_outer_identifiers_must_be_strict_positive_integers(self):
        for value in ('1', True, 0, -1, 2**63):
            for args in ((value, 1, self.record_id), (1, value, self.record_id), (1, 1, value)):
                with self.assertRaises(packages.DeclarationAttachmentValidationError):
                    reviews.record_description_review(*args, self.payload)
        self.assertEqual(self.inspect()['revision'], 0)

    def test_single_review_current_then_stale_without_changing_history(self):
        result = self.save()
        receipt = result['entries'][0]['receipt_sha256']
        snapshot = reviews.inspect_description_review_freshness(1, 1, receipt)
        self.assertEqual(snapshot['state'], 'snapshot_matches_requires_history_review')
        self.assertFalse(snapshot['source_change_history_verified'])
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.extraction = dict(job.extraction, text='changed source')
            db.commit()
        fresh = reviews.inspect_description_review_freshness(1, 1, receipt)
        self.assertEqual(fresh['state'], 'stale_or_unavailable')
        self.assertFalse(fresh['approved'])
        self.assertEqual(self.inspect()['entries'], result['entries'])
