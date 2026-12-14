"""Selected v3 review claims are policy input, never verified facts."""

import os
from copy import deepcopy
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_review_facts as adapter
from app.domain.preparation import description_context_binding as context_binding
from app.domain.preparation import description_revision_binding as revision_binding
from app.domain.preparation import description_sources as sources
from app.domain.preparation.description_facts import evaluate_description_fact_claims
from app.models.document_ingest import DocumentIngest
import test_preparation_description_review_bundle as bundle_fixtures


def synthetic_entry(number, prop, literal, *, role='invoice', document_id=3,
                    location=None, attribute=None):
    receipt = f'{number:064x}'
    location = location or {'kind': 'extraction_text', 'start': 0, 'end': len(literal)}
    return {
        'receipt_sha256': receipt, 'link_receipt_sha256': f'{number + 100:064x}',
        'actor_id': 1, 'recorded_at': '2026-10-20T12:00:00+00:00',
        'request': {'reviewed_correspondence': True, 'reviewed_source_role': True,
                    'reviewed_property': True, 'correspondence_reason': 'same item claim',
                    'source_role_reason': 'document role claim',
                    'property_reason': 'exact literal claim'},
        'link_receipt': {
            'property': prop, 'attribute': attribute, 'claimed_source_kind': role,
            'content': {'document_id': document_id, 'original_sha256': 'a' * 64,
                        'extraction_sha256': 'b' * 64, 'location': location,
                        'quote': 'quoted: ' + literal, 'literal': literal},
        },
    }


def synthetic_bundle(entries):
    return {'record_id': 8, 'dataset_id': 9, 'target': {'goods_item_number': 1},
            'selected_entries': entries, 'filename': 'do-not-infer-model-A123.pdf'}


class ReviewFactProjectionTests(unittest.TestCase):
    def test_explicit_identity_only_within_same_document_and_role(self):
        entries = [synthetic_entry(1, 'name', 'Pump A123', document_id=3),
                   synthetic_entry(2, 'model', 'A123', document_id=4),
                   synthetic_entry(3, 'material', 'steel', role='manufacturer_spec', document_id=3)]
        normalized, proof, observations, conflicts = adapter._facts_and_provenance(synthetic_bundle(entries))
        self.assertEqual(normalized['item']['model'], 'A123')
        self.assertEqual(normalized['item']['item_key'], 'record:8:dataset:9:goods:1')
        by_literal = {fact['literal']: fact for fact in normalized['facts']}
        self.assertIsNone(by_literal['Pump A123']['source']['model'])
        self.assertIsNone(by_literal['steel']['source']['model'])
        self.assertEqual(by_literal['A123']['source']['model'], 'A123')
        self.assertEqual(len(observations), 1)
        self.assertEqual(conflicts, [])
        report = evaluate_description_fact_claims(normalized)
        steel = next(candidate for candidate in report['candidates'] if candidate['literal'] == 'steel')
        self.assertIn('exact_nonempty_model_required', steel['policy_reasons'])
        self.assertEqual(len(proof), 3)

    def test_conflicts_and_mismatch_remain_explicit_even_when_policy_excludes(self):
        entries = [synthetic_entry(1, 'model', 'A123'),
                   synthetic_entry(2, 'model', 'OTHER', document_id=4),
                   synthetic_entry(3, 'model', 'WRONG', role='manufacturer_spec', document_id=5),
                   synthetic_entry(4, 'material', 'steel', role='manufacturer_spec', document_id=5)]
        normalized, _, observations, conflicts = adapter._facts_and_provenance(synthetic_bundle(entries))
        self.assertIsNone(normalized['item']['model'])
        self.assertEqual(len(observations), 3)
        self.assertIn('target_invoice_identity', {item['scope'] for item in conflicts})
        policy = evaluate_description_fact_claims(normalized)
        steel = next(candidate for candidate in policy['candidates'] if candidate['literal'] == 'steel')
        self.assertIn('exact_nonempty_model_required', steel['policy_reasons'])
        entries[1]['link_receipt']['content']['literal'] = 'A123'
        entries[1]['link_receipt']['content']['quote'] = 'quoted: A123'
        normalized, _, _, conflicts = adapter._facts_and_provenance(synthetic_bundle(entries))
        self.assertEqual(normalized['item']['model'], 'A123')
        self.assertIn('manufacturer_model_mismatch', {item['scope'] for item in conflicts})
        policy = evaluate_description_fact_claims(normalized)
        steel = next(candidate for candidate in policy['candidates'] if candidate['literal'] == 'steel')
        self.assertIn('model_mismatch', steel['policy_reasons'])

    def test_exact_locations_repeated_reviews_and_receipt_order(self):
        cell = {'kind': 'cell', 'source': {'kind': 'xlsx', 'sheet': 'Long Sheet'},
                'column': 2, 'coordinate': 'B9'}
        entries = [synthetic_entry(1, 'name', ' Pump ', location={'kind': 'extraction_text', 'start': 7, 'end': 13}),
                   synthetic_entry(2, 'name', ' Pump ', location=cell)]
        first, proof, _, _ = adapter._facts_and_provenance(synthetic_bundle(entries))
        self.assertEqual(len(first['facts']), 2)
        self.assertEqual(first['facts'][0]['literal'], ' Pump ')
        self.assertEqual(first['facts'][0]['source']['location'],
                         {'kind': 'extraction_text', 'locator': 'unicode:7:13', 'page': None})
        self.assertEqual(first['facts'][1]['source']['location']['kind'], 'cell')
        self.assertTrue(first['facts'][1]['source']['location']['locator'].startswith('cell-sha256:'))
        self.assertEqual(proof[first['facts'][1]['source']['source_key']]
                         ['verified_content_location_observation'], cell)
        self.assertEqual(len({item['source']['source_key'] for item in first['facts']}), 2)
        reordered, _, _, _ = adapter._facts_and_provenance(synthetic_bundle(list(reversed(entries))))
        self.assertEqual(evaluate_description_fact_claims(first)['input_fingerprint'],
                         evaluate_description_fact_claims(reordered)['input_fingerprint'])


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ReviewFactPgTests(unittest.TestCase):
    def setUp(self):
        self.fixture = bundle_fixtures.ReviewBundlePgTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.sessions = sessionmaker(bind=self.fixture.helper.helper.base.app_engine)
        self.schema = self.fixture.helper.helper.schema
        self.record_id = self.fixture.helper.record_id
        self.artifact = {'method': 'utf8_text',
                         'text': 'Synthetic authenticated context original', 'warnings': []}
        with self.fixture.helper.fixture.sessions() as db:
            job = db.get(DocumentIngest, self.fixture.helper.ingest_id)
            job.extraction = deepcopy(self.artifact)
            db.commit()

    def add_review(self, prop, role, quote, literal, start, revision):
        link = deepcopy(self.fixture.helper.helper.payload)
        evidence = deepcopy(link['evidence']['request'])
        evidence.update(expected_extraction_sha256=sources.artifact_digest(self.artifact),
                        start=start, end=start + len(quote), quote=quote, literal=literal)
        link.update(property=prop, claimed_source_kind=role,
                    evidence={'kind': 'text', 'request': evidence})
        with self.sessions() as db:
            revision_receipt = revision_binding.bind_description_revision_in_session(
                db, schema=self.schema, draft_id=1, actor_user_id=1, payload=evidence)
            context_receipt = context_binding.bind_description_context_in_session(
                db, schema=self.schema, draft_id=1, actor_user_id=1,
                payload=evidence, kind='text')
        link['expected_content_receipt_sha256'] = revision_receipt['receipt']['content']['receipt_sha256']
        link['expected_revision_receipt_sha256'] = revision_receipt['receipt_sha256']
        link['expected_context_receipt_sha256'] = context_receipt['receipt_sha256']
        preview = self.fixture.helper.helper.preview(link)
        review = {**self.fixture.helper.payload, 'request_id': str(uuid4()),
                  'expected_revision': revision, 'expected_link_fingerprint': preview['fingerprint'],
                  'link': link}
        return self.fixture.helper.save(review)['entries'][-1]

    def four_reviews(self):
        # All four are explicit role claims against one fresh synthetic doc3.
        # This is not a two-document source-role verification.
        return [self.add_review('name', 'invoice', 'original', 'original', 32, 0),
                self.add_review('model', 'invoice', 'original', 'original', 32, 1),
                self.add_review('model', 'manufacturer_spec', 'original', 'original', 32, 2),
                self.add_review('material', 'manufacturer_spec', 'original', 'original', 32, 3)]

    def bundle_payload(self, entries):
        preview = entries[0]['link_receipt']
        return {'expected_ledger_revision': len(entries),
                'expected_dataset_id': preview['dataset_id'],
                'expected_dataset_sha256': preview['dataset_sha256'],
                'expected_preflight_fingerprint': preview['preflight_fingerprint'],
                'target_goods_item_number': preview['target']['goods_item_number'],
                'expected_target_sha256': preview['target']['target_sha256'],
                'receipt_sha256s': [entry['receipt_sha256'] for entry in entries]}

    def preview(self, db, payload, *, actor_id=1):
        return adapter.preview_review_fact_policy_in_session(
            db, schema=self.schema, draft_id=1, actor_id=actor_id,
            record_id=self.record_id, payload=payload)

    def test_actual_review_claims_policy_and_auth_before_source(self):
        entries = self.four_reviews()
        payload = self.bundle_payload(entries)
        with self.sessions() as db:
            result = self.preview(db, payload)
            self.assertEqual(result, self.preview(db, payload))
            self.assertEqual(result['policy_input']['item']['model'], 'original')
            self.assertEqual(len(result['policy_input']['facts']), 4)
            material = next(c for c in result['policy_report']['candidates']
                            if c['property'] == 'material')
            self.assertEqual(material['policy_state'], 'candidate_requires_review')
            self.assertEqual(len(result['fact_provenance']), 4)
            self.assertEqual(result['identity_conflicts'], [])
            self.assertIsNone(result['proposed_wording'])
            for key in ('source_change_history_verified', 'context_change_history_verified',
                        'protection_verified', 'same_item_verified', 'source_role_verified',
                        'semantic_fact_verified', 'source_evidence_verified',
                        'description_sufficiency_assessed', 'complete', 'approved', 'changed',
                        'eligible_for_mapping', 'business_rules_checked',
                        'ready_for_submission', 'handoff_available'):
                self.assertIs(result[key], False)
            subset = self.preview(db, {**payload, 'receipt_sha256s': [
                entries[0]['receipt_sha256'], entries[3]['receipt_sha256']]})
            self.assertIsNone(subset['policy_input']['item']['model'])
            limited_material = next(c for c in subset['policy_report']['candidates']
                                    if c['property'] == 'material')
            self.assertIn('exact_nonempty_model_required', limited_material['policy_reasons'])
            self.assertEqual(subset['review_bundle']['unselected_matching_receipt_sha256s'],
                             [entries[1]['receipt_sha256'], entries[2]['receipt_sha256']])
        with self.sessions() as db, patch.object(sources, 'verified_bytes') as original:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.preview(db, payload, actor_id=2)
            original.assert_not_called()

    def test_after_policy_actual_source_mutation_rolls_back(self):
        entries = self.four_reviews()
        payload = self.bundle_payload(entries)
        ingest_id = self.fixture.helper.ingest_id
        real = adapter.evaluate_description_fact_claims
        with self.sessions() as db:
            def mutate_after_policy(claims):
                result = real(claims)
                db.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                           {'v': 'synthetic-after-policy', 'id': ingest_id})
                return result
            with patch.object(adapter, 'evaluate_description_fact_claims', side_effect=mutate_after_policy):
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    self.preview(db, payload)
            self.assertIsNone(db.execute(text('SELECT scanner_version FROM document_ingests WHERE id=:id'),
                                         {'id': ingest_id}).scalar_one())
            self.assertEqual(self.preview(db, payload)['policy_input']['item']['model'], 'original')


if __name__ == '__main__':
    unittest.main()
