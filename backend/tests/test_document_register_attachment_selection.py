"""Read-only selection proposals from synthetic staff plans, private PG-compatible."""
from copy import deepcopy
from datetime import timedelta
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_document_register_reviews as fixtures
from app.domain.document_register import attachment_selection as selection
from app.domain.document_register import preview
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft, DraftDocument
from app.models.document_ingest import DocumentIngest
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified


class AttachmentSelectionTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DocumentRegisterReviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.saved = self.helper.save(self.helper.payload())

    def plan(self):
        return {'declaration_version': 'Synthetic staff worksheet', 'references': [
            {'kind': 'transport', 'logical_type': 'CMR', 'code': 'N730', 'number': 'CMR-001', 'date': '2026-10-25',
                'files': [{'document_id': 1, 'pages': [1]}]},
            {'kind': 'supporting', 'logical_type': 'INV', 'code': 'N380', 'number': 'INV-002', 'date': '2026-10-24',
                'files': [{'document_id': 1, 'pages': [2]}]}], 'excluded': []}

    def save_plan(self, value=None):
        return packages.save_attachment_plan(1, 1, value or self.plan())

    def inspect(self):
        return selection.inspect_selection(1, 1)

    def test_matching_staff_plan_provenance_and_full_original_coverage_without_writes(self):
        saved = self.save_plan()
        before = self.helper.helper.snapshot()
        result = self.inspect()
        self.assertEqual([row['proposed'] for row in result['documents']], ['selected', 'selected'])
        self.assertEqual(result['policy']['plan_fingerprint'], saved['fingerprint'])
        self.assertEqual(result['policy']['basis'], 'existing_staff_attachment_plan')
        self.assertFalse(result['policy']['official_rules_verified'] or result['can_build'] or result['ready_for_submission'])
        self.assertEqual(result['coverage'][0]['page_count'], 6)
        self.assertEqual([page['proposed'] for page in result['coverage'][0]['pages']], ['selected', 'selected', 'unknown', 'unknown', 'unknown', 'unknown'])
        self.assertFalse(result['coverage'][0]['complete'])
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_missing_plan_and_foreign_actor(self):
        result = self.inspect()
        self.assertEqual(result['policy']['reason'], 'attachment_plan_missing')
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            selection.inspect_selection(1, 2)

    def test_stale_plan_keeps_all_rows_unknown(self):
        self.save_plan()
        with self.helper.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = {**draft.extracted_data, 'changed_business_field': True}
            db.commit()
        result = self.inspect()
        self.assertEqual(result['policy']['reason'], 'attachment_plan_stale')
        self.assertEqual(len(result['documents']), 2)
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))

    def test_partial_and_unreferenced_segments_not_implicitly_selected(self):
        value = self.plan()
        value['references'] = value['references'][:1]
        value['references'][0]['files'][0]['pages'] = [1, 2]
        self.save_plan(value)
        result = self.inspect()
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))
        self.assertTrue(all(row['reason'] == 'plan_reference_ambiguous_or_partial' for row in result['documents']))

    def test_unreferenced_same_file_segment_remains_unknown(self):
        value = self.plan()
        value['references'] = value['references'][:1]
        self.save_plan(value)
        result = self.inspect()
        self.assertEqual([row['proposed'] for row in result['documents']], ['selected', 'unknown'])
        self.assertEqual(result['documents'][1]['reason'], 'segment_not_referenced')

    def test_unconfirmed_and_stale_registry_never_propose_selection(self):
        payload = self.helper.payload(revision=1)
        payload['documents'][0]['confirmed'] = False
        self.helper.save(payload)
        self.save_plan()
        result = self.inspect()
        self.assertEqual(result['documents'][0]['proposed'], 'unknown')
        self.assertEqual(result['documents'][0]['reason'], 'document_not_confirmed')
        with self.helper.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.updated_at += timedelta(seconds=1)
            db.commit()
        result = self.inspect()
        self.assertFalse(result['source_current'])
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))

    def test_unknown_type_never_infers_type_from_customs_code(self):
        value = self.plan()
        value['references'][1]['logical_type'] = 'UNKNOWN OFFICIAL POLICY'
        self.save_plan(value)
        result = self.inspect()
        self.assertEqual(result['documents'][1]['proposed'], 'unknown')

    def test_invalid_plan_provenance_and_boolean_saved_actor_fail_closed(self):
        self.save_plan()
        with self.helper.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data['_attachment_plan']['saved_by'] = True
            draft.extracted_data = data
            flag_modified(draft, 'extracted_data')
            db.commit()
        result = self.inspect()
        self.assertFalse(result['policy']['current'])
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))

    def test_explicit_whole_file_exclusion_has_original_staff_reason(self):
        self.helper.fixture.add_document(2, fixtures.preview_fixtures.fixtures.pdf_bytes())
        self.helper.helper.seed_review(2, ['Quality Certificate\nCertificate No: QC-001'])
        payload = self.helper.payload(revision=1)
        payload['documents'].append({'logical_id': str(uuid4()), 'document_id': 2, 'page_start': 1, 'page_end': 1,
            'document_kind': 'quality_certificate', 'purpose': 'unknown', 'document_number': None,
            'issue_date': None, 'issuer': None, 'confirmed': True, 'field_provenance': {},
            'manual_reason': 'Synthetic quality document reviewed'})
        self.helper.save(payload)
        value = self.plan()
        value['excluded'] = [{'document_id': 2, 'reason': 'Staff intentionally excluded this original'}]
        self.save_plan(value)
        before = self.helper.helper.snapshot()
        result = self.inspect()
        row = next(row for row in result['documents'] if row['document_id'] == 2)
        self.assertEqual(row['proposed'], 'excluded')
        self.assertEqual(row['reason'], value['excluded'][0]['reason'])
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_foreign_job_owner_makes_source_unavailable_without_cross_client_read(self):
        self.save_plan()
        with self.helper.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.client_id = 2
            db.commit()
        with patch.object(preview, 'verified_bytes', side_effect=AssertionError('foreign source read')):
            result = self.inspect()
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))
        self.assertIsNone(result['coverage'][0]['page_count'])

    def test_source_changed_during_page_count_rejects_selected_proposals(self):
        self.save_plan()
        def count_and_change(data):
            with self.helper.fixture.sessions() as db:
                job = db.scalar(select(DocumentIngest))
                job.updated_at += timedelta(seconds=1)
                db.commit()
            return 6
        with patch.object(packages, '_page_count', side_effect=count_and_change):
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'document_register_source_changed'):
                self.inspect()

    def test_nullable_filename_fails_closed_with_unknown_page_coverage(self):
        with self.helper.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.filename = None
            db.commit()
        with patch.object(packages, '_page_count', side_effect=AssertionError('untyped filename count')):
            result = self.inspect()
        self.assertIsNone(result['coverage'][0]['page_count'])
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))

    def test_elapsed_page_work_budget_keeps_coverage_unknown(self):
        self.save_plan()
        with patch.object(selection, 'monotonic', side_effect=[0, 16]), patch.object(packages, '_page_count', side_effect=AssertionError('budget expired')):
            result = self.inspect()
        self.assertIsNone(result['coverage'][0]['page_count'])
        self.assertTrue(all(row['proposed'] == 'unknown' for row in result['documents']))


if __name__ == '__main__':
    unittest.main()
