"""Authenticated in-session composition remains a read-only editorial preview."""

import os
from unittest import TestCase, skipUnless
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import event, text
from sqlalchemy.orm import sessionmaker

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_review_composition as adapter
from app.domain.preparation import description_sources as sources
import test_preparation_description_review_facts as fixtures


def dto(**changes):
    data = {'review_selection': {'expected_ledger_revision': 1,
             'expected_dataset_id': 1, 'expected_dataset_sha256': 'a' * 64,
             'expected_preflight_fingerprint': 'b' * 64,
             'target_goods_item_number': 1, 'expected_target_sha256': 'c' * 64,
             'receipt_sha256s': ['d' * 64]},
            'expected_review_policy_sha256': 'e' * 64,
            'expected_policy_result_fingerprint': 'f' * 64,
            'selections': [], 'conflict_resolutions': []}
    data.update(changes)
    return data


class ReviewCompositionDtoTests(TestCase):
    def test_strict_request_lists_and_digests(self):
        request = adapter.DescriptionReviewCompositionIn.model_validate(dto())
        self.assertEqual(request.review_selection.expected_ledger_revision, 1)
        for payload in (dto(selections=()), dto(conflict_resolutions=()),
                        dto(expected_review_policy_sha256='E' * 64),
                        dto(expected_policy_result_fingerprint=True),
                        dto(review_selection={**dto()['review_selection'], 'receipt_sha256s': ()}),
                        dto(extra='untrusted')):
            with self.subTest(payload=repr(payload)[:90]), self.assertRaises(ValidationError):
                adapter.DescriptionReviewCompositionIn.model_validate(payload)
        request.review_selection.receipt_sha256s[0] = 'bad'
        with self.assertRaises(ValidationError):
            adapter.DescriptionReviewCompositionIn.model_validate(request)


@skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ReviewCompositionPgTests(TestCase):
    def setUp(self):
        self.fixture = fixtures.ReviewFactPgTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.sessions = sessionmaker(bind=self.fixture.fixture.helper.helper.base.app_engine)

    def five_reviews(self):
        entries = self.fixture.four_reviews()
        entries.append(self.fixture.add_review('material', 'invoice',
                                               'authenticated', 'authenticated', 10, 4))
        return entries

    def request_for(self, db, entries, *, chosen_properties=('name', 'model', 'material'),
                    resolve_material=False, ledger_revision=None):
        review_selection = self.fixture.bundle_payload(entries)
        if ledger_revision is not None:
            review_selection['expected_ledger_revision'] = ledger_revision
        report = self.fixture.preview(db, review_selection)
        candidates = report['policy_report']['candidates']
        chosen = []
        for prop in chosen_properties:
            options = [candidate for candidate in candidates
                       if candidate['property'] == prop and
                       candidate['policy_state'] == 'candidate_requires_review']
            if prop == 'material':
                options = [candidate for candidate in options
                           if candidate['source']['kind'] == 'manufacturer_spec']
            elif prop == 'model':
                options = [candidate for candidate in options
                           if candidate['source']['kind'] == 'invoice']
            chosen.append({'fact_id': options[0]['fact_id'],
                           'reason': 'explicit synthetic editorial selection'})
        resolutions = []
        if resolve_material:
            material = next(item for item in chosen
                            if next(c for c in candidates if c['fact_id'] == item['fact_id'])['property'] == 'material')
            rejected = [c for c in candidates if c['property'] == 'material'
                        and c['policy_state'] == 'candidate_requires_review'
                        and c['fact_id'] != material['fact_id']]
            resolutions = [{'property': 'material', 'attribute': None,
                            'selected_fact_id': material['fact_id'],
                            'reason': 'all available material claims compared',
                            'rejected': [{'fact_id': c['fact_id'],
                                          'reason': 'alternative omitted from proposed wording'}
                                         for c in rejected]}]
        return dto(review_selection=review_selection,
                   expected_review_policy_sha256=report['result_sha256'],
                   expected_policy_result_fingerprint=report['policy_report']['result_fingerprint'],
                   selections=chosen, conflict_resolutions=resolutions)

    def preview(self, db, request, *, actor_id=1):
        return adapter.preview_review_composition_in_session(
            db, schema=self.fixture.schema, draft_id=1, actor_id=actor_id,
            record_id=self.fixture.record_id, payload=request)

    def test_real_conflict_resolution_and_missing_resolution_are_read_only(self):
        entries = self.five_reviews()
        writes = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE')):
                writes.append(statement)
        event.listen(self.fixture.fixture.helper.helper.base.app_engine,
                     'before_cursor_execute', capture)
        try:
            with self.sessions() as db:
                request = self.request_for(db, entries, resolve_material=True)
                result = self.preview(db, request)
                self.assertEqual(result, self.preview(db, request))
                self.assertEqual(result['state'], 'editorial_candidate_requires_review')
                self.assertEqual(result['proposed_wording'],
                                 'original; Model: original; Material: original')
                self.assertEqual(len(result['review_policy_preview']['policy_input']['facts']), 5)
                self.assertEqual(len(result['claim_composition']['conflict_resolutions']), 1)
                self.assertEqual(result['display_contract'], 'top_level_proposed_wording_only')
                self.assertIsNone(result['approved_final_text'])
                self.assertIs(result['requires_reverification'], True)
                for key in ('protection_verified', 'source_change_history_verified',
                            'context_change_history_verified', 'same_item_verified',
                            'source_role_verified', 'semantic_fact_verified',
                            'source_evidence_verified', 'description_sufficiency_assessed',
                            'complete', 'approved', 'changed', 'eligible_for_mapping',
                            'business_rules_checked', 'ready_for_submission', 'handoff_available'):
                    self.assertIs(result[key], False)
                missing = self.preview(db, {**request, 'conflict_resolutions': []})
                self.assertEqual(missing['state'], 'blocked')
                self.assertIsNone(missing['proposed_wording'])
                self.assertIn('differing_literals:material', missing['blockers'])
        finally:
            event.remove(self.fixture.fixture.helper.helper.base.app_engine,
                         'before_cursor_execute', capture)
        self.assertEqual(writes, [])

    def test_omission_stale_auth_and_after_composition_source_mutation(self):
        entries = self.fixture.four_reviews()
        with self.sessions() as db:
            full = self.request_for(db, entries)
            full_result = self.preview(db, full)
            self.assertEqual(full_result['state'], 'editorial_candidate_requires_review')
            omitted_entries = [entries[0], entries[3]]
            subset = self.request_for(db, omitted_entries, chosen_properties=('name',),
                                      ledger_revision=4)
            # Preserve the actual current ledger revision despite only two
            # selected receipts; the request is deliberately nonexhaustive.
            blocked = self.preview(db, subset)
            self.assertIsNone(blocked['proposed_wording'])
            self.assertIn('review_selection_incomplete', blocked['blockers'])
            self.assertTrue(blocked['review_policy_preview']['review_bundle']
                            ['unselected_matching_receipt_sha256s'])
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview(db, {**full, 'expected_review_policy_sha256': '0' * 64})
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview(db, {**full, 'expected_policy_result_fingerprint': '0' * 64})
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
        with self.sessions() as db, patch.object(sources, 'verified_bytes') as original:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.preview(db, full, actor_id=2)
            original.assert_not_called()
        real = adapter.compose_conflict_description_claims
        ingest_id = self.fixture.fixture.helper.ingest_id
        with self.sessions() as db:
            def mutate_after_composition(*args, **kwargs):
                result = real(*args, **kwargs)
                db.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                           {'v': 'synthetic-after-composition', 'id': ingest_id})
                return result
            with patch.object(adapter, 'compose_conflict_description_claims',
                              side_effect=mutate_after_composition):
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    self.preview(db, full)
            self.assertIsNone(db.execute(text('SELECT scanner_version FROM document_ingests WHERE id=:id'),
                                         {'id': ingest_id}).scalar_one())
            self.assertEqual(self.preview(db, full)['state'], 'editorial_candidate_requires_review')


if __name__ == '__main__':
    import unittest
    unittest.main()
