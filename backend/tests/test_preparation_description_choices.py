"""Audited editorial choices store references; only fresh recomposition shows wording."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event, local
from time import monotonic, sleep
from uuid import uuid4
from datetime import datetime, timezone
from types import SimpleNamespace
import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_choices as choices
from app.domain.preparation import description_review_composition as composition
from app.domain.preparation import description_sources as sources
from app.models import OrderDraft
import test_preparation_description_review_composition as fixtures


def dto(**changes):
    value = {'contract_version': 1, 'request_id': str(uuid4()),
             'expected_revision': 0, 'expected_composition_sha256': 'a' * 64,
             'composition': fixtures.dto(),
             'reason': 'Explicit synthetic editorial choice'}
    value.update(changes)
    return value


class ChoiceStaticTests(unittest.TestCase):
    def test_strict_choice_input_and_mutated_prevalidated_object(self):
        valid = choices.ChoiceIn.model_validate(dto())
        self.assertEqual(valid.contract_version, 1)
        bad = (dto(contract_version=True), dto(contract_version=2),
               dto(request_id='not-uuid'), dto(expected_revision=True),
               dto(expected_revision=21), dto(expected_composition_sha256='A' * 64),
               dto(reason='ab'), dto(reason='   '), dto(reason='x' * 1001),
               dto(composition={**fixtures.dto(), 'selections': ()}), dto(extra=True))
        for payload in bad:
            with self.subTest(payload=repr(payload)[:80]), self.assertRaises(ValidationError):
                choices.ChoiceIn.model_validate(payload)
        valid.composition.review_selection.receipt_sha256s[0] = 'bad'
        with self.assertRaises(ValidationError):
            choices.ChoiceIn.model_validate(valid)

    def test_compact_observation_binds_full_hash_and_false_flags(self):
        preview = {'contract_version': 1, 'scope': composition.SCOPE,
                   'state': 'editorial_candidate_requires_review', 'blockers': [],
                   'proposed_wording': 'Synthetic wording', 'approved_final_text': None,
                   'requires_reverification': True,
                   'review_policy_preview': {
                       'result_sha256': 'a' * 64,
                       'policy_report': {'contract_version': 1, 'policy_version': 2,
                                         'scope': 'unverified_description_fact_claims',
                                         'result_fingerprint': 'b' * 64},
                       'review_bundle': {
                           'dataset_id': 1, 'dataset_sha256': 'c' * 64,
                           'preflight_fingerprint': 'd' * 64,
                           'target': {'goods_item_number': 1, 'target_sha256': 'e' * 64},
                           'ledger_revision': 1, 'ledger_sha256': 'f' * 64,
                           'selected_entries': [{'receipt_sha256': '1' * 64}],
                           'result_sha256': '2' * 64}},
                   'claim_composition': {'contract_version': 1, 'composition_version': 2,
                                         'scope': 'acknowledged_claim_alternatives_only',
                                         'formatting_only': {'formatter_version': 1}}}
        for flag in choices._FALSE_PREVIEW_FLAGS:
            preview[flag] = False
        preview['result_sha256'] = sources.artifact_digest(preview)
        compact = choices._compact_observation(preview)
        self.assertNotIn('Synthetic wording', str(compact))
        self.assertEqual(compact['composition_result_sha256'], preview['result_sha256'])
        self.assertEqual(compact['selected_review_receipt_sha256s'], ['1' * 64])
        bad = deepcopy(preview)
        bad['approved'] = True
        bad['result_sha256'] = sources.artifact_digest({
            key: value for key, value in bad.items() if key != 'result_sha256'})
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            choices._compact_observation(bad)
        bad = deepcopy(preview)
        bad['result_sha256'] = '0' * 64
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            choices._compact_observation(bad)
        # Stored v1 references remain readable if a later runtime changes its
        # preview contract; only a live current-result comparison can go stale.
        selection = fixtures.dto()['review_selection']
        compact.update(dataset_sha256=selection['expected_dataset_sha256'],
                       preflight_fingerprint=selection['expected_preflight_fingerprint'],
                       target_sha256=selection['expected_target_sha256'],
                       selected_review_receipt_sha256s=selection['receipt_sha256s'],
                       review_policy_result_sha256='e' * 64,
                       policy_result_fingerprint='f' * 64)
        review_ledger = {'version': 3, 'revision': 1, 'entries': [{
            'record_id': 4, 'receipt_sha256': 'd' * 64,
            'request': {'link': {
                'expected_dataset_id': 1,
                'expected_dataset_sha256': selection['expected_dataset_sha256'],
                'expected_preflight_fingerprint': selection['expected_preflight_fingerprint'],
                'target_goods_item_number': 1,
                'expected_target_sha256': selection['expected_target_sha256']}}}]}
        compact['review_ledger_sha256'] = sources.artifact_digest(review_ledger)
        request = choices.ChoiceIn.model_validate(dto(
            expected_composition_sha256=compact['composition_result_sha256']))
        with patch.object(composition, 'CONTRACT_VERSION', 9), patch.object(
                composition, 'SCOPE', 'future_preview_contract'):
            self.assertTrue(choices._valid_observation(compact, request, review_ledger, 4))
        mismatched_request = deepcopy(dto(
            expected_composition_sha256=compact['composition_result_sha256']))
        mismatched_request['composition']['review_selection']['expected_dataset_sha256'] = '9' * 64
        mismatched_request = choices.ChoiceIn.model_validate(mismatched_request)
        changed = deepcopy(compact)
        changed['dataset_sha256'] = '9' * 64
        # Even a fully rehashed choice request+observation cannot relabel the
        # real selected v3 receipt's original dataset binding.
        self.assertFalse(choices._valid_observation(
            changed, mismatched_request, review_ledger, 4))
        normalized = mismatched_request.model_dump(mode='json')
        historical = {
            'scope': choices.SCOPE, 'schema': 'synthetic', 'revision': 1,
            'request': normalized, 'record_id': 4, 'draft_id': 1,
            'client_id': 1, 'actor_id': 1,
            'recorded_at': datetime.now(timezone.utc).isoformat(),
            'intent_sha256': choices._entry_intent('synthetic', 1, 1, 1, 4, normalized),
            'observation': changed, 'observation_sha256': sources.artifact_digest(changed),
        }
        historical['receipt_sha256'] = sources.artifact_digest(historical)
        fake_draft = SimpleNamespace(id=1, extracted_data={choices.KEY: {
            'version': 1, 'revision': 1, 'entries': [historical]}})
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            choices._ledger(fake_draft, 1, 'synthetic', review_ledger)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ChoicePgTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ReviewCompositionPgTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.sessions = self.fixture.sessions
        self.schema = self.fixture.fixture.schema
        self.record_id = self.fixture.fixture.record_id
        self.ingest_id = self.fixture.fixture.fixture.helper.ingest_id
        self.engine = self.fixture.fixture.fixture.helper.helper.base.app_engine
        entries = self.fixture.fixture.four_reviews()
        with self.sessions() as db:
            self.composition_request = self.fixture.request_for(db, entries)
            self.preview = self.fixture.preview(db, self.composition_request)
        self.payload = dto(expected_composition_sha256=self.preview['result_sha256'],
                           composition=self.composition_request)

    def record(self, payload=None, *, actor_id=1, record_id=None):
        with patch.object(packages, 'SessionLocal', self.sessions):
            return choices.record_description_choice(
                self.schema, 1, actor_id,
                self.record_id if record_id is None else record_id,
                self.payload if payload is None else payload)

    def inspect(self):
        with patch.object(packages, 'SessionLocal', self.sessions):
            return choices.inspect_description_choices(self.schema, 1, 1)

    def freshness(self, receipt):
        with patch.object(packages, 'SessionLocal', self.sessions):
            return choices.inspect_description_choice_freshness(self.schema, 1, 1, receipt)

    def _stored(self):
        with self.sessions() as db:
            draft_data = deepcopy(db.get(OrderDraft, 1).extracted_data)
            dataset_id = self.composition_request['review_selection']['expected_dataset_id']
            dataset = tuple(db.execute(text(
                'SELECT dataset_json,dataset_sha256,status FROM record_datasets WHERE id=:id'),
                {'id': dataset_id}).one())
            audits = db.execute(text(
                "SELECT count(*) FROM audit_log WHERE event_type='preparation_description_choice_recorded'"
            )).scalar_one()
        return draft_data, dataset, audits

    def test_append_retry_preserves_case_and_freshness_is_read_only(self):
        before_data, before_dataset, before_audits = self._stored()
        first = self.record()
        entry = first['entries'][0]
        self.assertEqual(first['revision'], 1)
        self.assertIs(first['changed'], True)
        self.assertEqual(entry['observation']['composition_result_sha256'],
                         self.preview['result_sha256'])
        self.assertNotIn(self.preview['proposed_wording'], str(entry))
        self.assertIsNone(first['proposed_wording'])
        with patch.object(sources, 'verified_bytes') as read:
            retry = self.record()
            read.assert_not_called()
        self.assertIs(retry['replayed'], True)
        self.assertEqual(retry['entries'], first['entries'])
        after_data, after_dataset, after_audits = self._stored()
        for key, value in before_data.items():
            self.assertEqual(after_data[key], value)
        self.assertEqual(after_dataset, before_dataset)
        self.assertEqual(after_audits, before_audits + 1)
        self.assertEqual(self.inspect()['state'], 'historical_untrusted')
        self.assertIsNone(self.inspect()['proposed_wording'])
        writes = []
        def capture(_c, _cur, statement, _params, _ctx, _many):
            if statement.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE')):
                writes.append(statement)
        event.listen(self.engine, 'before_cursor_execute', capture)
        try:
            fresh = self.freshness(entry['receipt_sha256'])
        finally:
            event.remove(self.engine, 'before_cursor_execute', capture)
        self.assertEqual(writes, [])
        self.assertEqual(fresh['state'], 'current_editorial_candidate_requires_review')
        self.assertEqual(fresh['proposed_wording'], self.preview['proposed_wording'])
        self.assertIsNone(fresh['approved_final_text'])
        for flag in choices._FALSE_PREVIEW_FLAGS:
            self.assertIs(fresh[flag], False)
        real_preview = composition.preview_review_composition_in_session
        def alter_choice_ledger_after_preview(db, **kwargs):
            result = real_preview(db, **kwargs)
            db.execute(text(
                "UPDATE order_drafts SET declaration_data=jsonb_set(declaration_data::jsonb, "
                "'{_preparation_description_choices_v1,revision}', '2'::jsonb)::json WHERE id=1"))
            return result
        with patch.object(choices.composition, 'preview_review_composition_in_session',
                          side_effect=alter_choice_ledger_after_preview):
            changed_during_read = self.freshness(entry['receipt_sha256'])
        self.assertEqual(changed_during_read['state'], 'stale_or_unavailable')
        self.assertIsNone(changed_during_read['proposed_wording'])
        self.assertEqual(self.inspect()['revision'], 1)
        dataset_id = self.composition_request['review_selection']['expected_dataset_id']
        with self.engine.begin() as connection:
            connection.execute(text(
                "UPDATE record_datasets SET status='submitted' WHERE id=:id"),
                {'id': dataset_id})
        unavailable = self.freshness(entry['receipt_sha256'])
        self.assertEqual(unavailable['state'], 'stale_or_unavailable')
        self.assertIsNone(unavailable['proposed_wording'])
        with self.engine.begin() as connection:
            connection.execute(text(
                "UPDATE record_datasets SET status='draft' WHERE id=:id"),
                {'id': dataset_id})
        for value in ('synthetic-choice-change', None):
            with self.engine.begin() as connection:
                connection.execute(text(
                    'UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                    {'v': value, 'id': self.ingest_id})
        stale = self.freshness(entry['receipt_sha256'])
        self.assertEqual(stale['state'], 'stale_or_unavailable')
        self.assertIsNone(stale['proposed_wording'])
        with patch.object(sources, 'verified_bytes') as read:
            self.assertIs(self.record()['replayed'], True)
            read.assert_not_called()

    def test_auth_revision_reuse_and_strict_rehashed_ledger(self):
        with patch.object(sources, 'verified_bytes') as read:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.record({'invalid': True}, actor_id=2)
            read.assert_not_called()
            with self.assertRaises((packages.DeclarationAttachmentConflictError,
                                    packages.DeclarationAttachmentNotFoundError,
                                    packages.DeclarationAttachmentValidationError)):
                self.record({'invalid': True}, record_id=self.record_id + 999)
            read.assert_not_called()
        for changed in ({'expected_revision': 1},
                        {'expected_composition_sha256': '0' * 64},
                        {'composition': {**self.composition_request, 'selections': []}}):
            with self.subTest(changed=changed), self.assertRaises(
                    packages.DeclarationAttachmentConflictError):
                self.record({**self.payload, **changed})
        blocked_request = {**self.composition_request, 'selections': []}
        with self.sessions() as db:
            blocked_preview = self.fixture.preview(db, blocked_request)
        self.assertIsNone(blocked_preview['proposed_wording'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.record({**self.payload, 'composition': blocked_request,
                         'expected_composition_sha256': blocked_preview['result_sha256']})
        first = self.record()
        with self.sessions() as db:
            draft = db.get(OrderDraft, 1)
            stored_entry = deepcopy(draft.extracted_data[choices.KEY]['entries'][0])
            review_ledger = choices.reviews._ledger(
                draft, stored_entry['client_id'], self.schema)
        for mutation in ('bool_contract', 'bool_actor', 'wrong_schema',
                         'naive_time', 'prefix_sha', 'selected_order',
                         'dataset_relabel'):
            altered = deepcopy(stored_entry)
            if mutation == 'bool_contract':
                altered['observation']['contract_version'] = True
            elif mutation == 'bool_actor':
                altered['actor_id'] = True
            elif mutation == 'wrong_schema':
                altered['schema'] = 'different_schema'
            elif mutation == 'naive_time':
                altered['recorded_at'] = datetime.now(timezone.utc).replace(
                    tzinfo=None).isoformat()
            elif mutation == 'prefix_sha':
                altered['observation']['review_ledger_sha256'] = '0' * 64
            elif mutation == 'selected_order':
                altered['observation']['selected_review_receipt_sha256s'].reverse()
                altered['request']['composition']['review_selection'][
                    'receipt_sha256s'].reverse()
            elif mutation == 'dataset_relabel':
                altered['observation']['dataset_sha256'] = '9' * 64
                altered['request']['composition']['review_selection'][
                    'expected_dataset_sha256'] = '9' * 64
            altered['intent_sha256'] = choices._entry_intent(
                altered['schema'], altered['draft_id'], altered['client_id'],
                altered['actor_id'], altered['record_id'], altered['request'])
            altered['observation_sha256'] = sources.artifact_digest(
                altered['observation'])
            altered['receipt_sha256'] = sources.artifact_digest({
                key: value for key, value in altered.items() if key != 'receipt_sha256'})
            fake = SimpleNamespace(id=1, extracted_data={choices.KEY: {
                'version': 1, 'revision': 1, 'entries': [altered]}})
            with self.subTest(mutation=mutation), self.assertRaises(
                    packages.DeclarationAttachmentConflictError):
                choices._ledger(fake, stored_entry['client_id'], self.schema, review_ledger)
        with patch.object(sources, 'verified_bytes') as read:
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.record({**self.payload, 'reason': 'Different synthetic reason'})
            read.assert_not_called()
        with self.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data[choices.KEY]['entries'][0]['observation']['approved'] = True
            item = data[choices.KEY]['entries'][0]
            item['observation_sha256'] = sources.artifact_digest(item['observation'])
            item['receipt_sha256'] = sources.artifact_digest({
                key: value for key, value in item.items() if key != 'receipt_sha256'})
            draft.extracted_data = data
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.inspect()
        self.assertEqual(first['revision'], 1)

    def test_final_source_change_and_failed_audit_roll_back(self):
        before_data, _, before_audits = self._stored()
        real = composition.preview_review_composition_in_session
        calls = 0
        def change_after_first(db, **kwargs):
            nonlocal calls
            result = real(db, **kwargs)
            calls += 1
            if calls == 1:
                db.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                           {'v': 'synthetic-mid-choice', 'id': self.ingest_id})
            return result
        with patch.object(choices.composition, 'preview_review_composition_in_session',
                          side_effect=change_after_first):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.record()
        self.assertGreaterEqual(calls, 1)
        self.assertIsNone(self._stored()[0].get(choices.KEY))
        with self.sessions() as db:
            self.assertIsNone(db.execute(text(
                'SELECT scanner_version FROM document_ingests WHERE id=:id'),
                {'id': self.ingest_id}).scalar_one())
        real_audit = packages.log_event_system
        observed_statements = []
        def flushed_audit(db, *args, **kwargs):
            db.flush()  # Prove the pending choice UPDATE precedes audit INSERT.
            return real_audit(db, *args, **kwargs)
        def fail_audit_insert(_conn, _cursor, statement, _params, _context, _many):
            upper = statement.lstrip().upper()
            if upper.startswith('UPDATE ORDER_DRAFTS'):
                observed_statements.append('choice_update')
            if upper.startswith('INSERT INTO AUDIT_LOG'):
                observed_statements.append('audit_insert')
                raise SQLAlchemyError('synthetic audit insert failure')
        event.listen(self.engine, 'before_cursor_execute', fail_audit_insert)
        try:
            with patch.object(packages, 'log_event_system', side_effect=flushed_audit):
                with self.assertRaises(SQLAlchemyError):
                    self.record()
        finally:
            event.remove(self.engine, 'before_cursor_execute', fail_audit_insert)
        self.assertEqual(observed_statements, ['choice_update', 'audit_insert'])
        after_data, _, after_audits = self._stored()
        self.assertEqual(after_data, before_data)
        self.assertEqual(after_audits, before_audits)

    def test_concurrent_same_uuid_one_append_and_context_history_stale(self):
        roles = local()
        first_locked, second_started, release_first = Event(), Event(), Event()
        pids = {}
        original_context = choices.links._context
        def held_context(db, *args, **kwargs):
            role = roles.name
            pid = db.execute(text('SELECT pg_backend_pid()')).scalar_one()
            if role == 'B':
                db.execute(text("SET LOCAL lock_timeout = '20000ms'"))
                db.execute(text("SET LOCAL statement_timeout = '30000ms'"))
                pids['B'] = pid
                second_started.set()
            result = original_context(db, *args, **kwargs)
            if role == 'A' and 'A' not in pids:
                pids['A'] = pid
                first_locked.set()
                if not release_first.wait(30):
                    raise AssertionError('first choice writer was not released')
            return result
        def writer(role):
            roles.name = role
            return choices.record_description_choice(
                self.schema, 1, 1, self.record_id, self.payload)
        with patch.object(packages, 'SessionLocal', self.sessions), patch.object(
                choices.links, '_context', side_effect=held_context):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first_future = pool.submit(writer, 'A')
                try:
                    self.assertTrue(first_locked.wait(30))
                    second_future = pool.submit(writer, 'B')
                    self.assertTrue(second_started.wait(30))
                    deadline = monotonic() + 10
                    blockers = []
                    with self.engine.connect() as observer:
                        while monotonic() < deadline:
                            blockers = observer.execute(text('SELECT pg_blocking_pids(:pid)'),
                                                        {'pid': pids['B']}).scalar_one()
                            if pids['A'] in blockers or second_future.done():
                                break
                            sleep(0.05)
                    self.assertIn(pids['A'], blockers)
                    self.assertFalse(second_future.done())
                finally:
                    release_first.set()
                results = [first_future.result(timeout=180), second_future.result(timeout=180)]
        self.assertEqual(sum(bool(item['changed']) for item in results), 1)
        self.assertEqual(sum(bool(item['replayed']) for item in results), 1)
        self.assertEqual(results[0]['entries'], results[1]['entries'])
        self.assertEqual(self._stored()[2], 1)
        receipt = results[0]['entries'][0]['receipt_sha256']
        with self.sessions() as db:
            original = db.execute(text(
                'SELECT filename_original FROM order_documents WHERE id=1')).scalar_one()
        for value in ('synthetic-choice-context-change', original):
            with self.engine.begin() as connection:
                connection.execute(text(
                    'UPDATE order_documents SET filename_original=:v WHERE id=1'),
                    {'v': value})
        stale = self.freshness(receipt)
        self.assertEqual(stale['state'], 'stale_or_unavailable')
        self.assertIsNone(stale['proposed_wording'])


if __name__ == '__main__':
    unittest.main()
