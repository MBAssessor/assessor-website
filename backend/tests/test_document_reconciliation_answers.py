"""Explicit source-bound answers/close; synthetic private PG13 only."""
from copy import deepcopy
from hashlib import sha256
from decimal import Decimal
import json
from pathlib import Path
import threading
from uuid import uuid4
import unittest
from unittest.mock import patch

from sqlalchemy import select

import test_document_register_reviews as fixtures
from app.domain.document_register import goods, reviews, preview, reconciliation, reconciliation_jobs as jobs
from app.domain.document_register import reconciliation_answers as answers
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft, User
from app.models.audit_log import AuditLog


class ReconciliationAnswersTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.DocumentRegisterReviewTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fixture
        self.seed()
        self.registry = self.base.save(self.base.payload())
        self.invoice = next(row for row in self.registry['documents'] if row['document_kind'] == 'invoice')
        self.line_id = str(uuid4())
        self.saved_goods = goods.save_goods(1, 1, self.goods_payload())
        self.refresh_tasks()
        current = answers.inspect_answers(1, 1)
        self.task = next(task for task in current['tasks'] if task['code'] == 'goods_fields_need_review')
        self.assertEqual(set(self.task['fields']), {'hs_code', 'origin'})
        self.originals = {str(path): sha256(path.read_bytes()).hexdigest() for path in self.fx.root.rglob('original')}

    def seed(self, *, second=False, packages=True):
        header = 'Description  Quantity  Unit  Amount  Currency  Net weight kg  Gross weight kg'
        row = 'Chicken  3  pcs  0.3  EUR  2.5  3'
        if packages:
            header += '  Package count  Package type'; row += '  1  CT'
        text = 'Commercial Invoice\nInvoice No: INV-002\nIssue date: 2026-10-24\n' + header + '\n' + row
        if second:text += '\n' + row.replace('Chicken', 'Fish')
        self.base.helper.seed_review(1, ['CMR\nDocument No: CMR-001\nIssue date: 2026-10-25', text])

    def goods_payload(self, **updates):
        body = {'request_id': str(uuid4()), 'expected_revision': 0,
            'expected_registry_revision': self.registry['revision'],
            'expected_source_fingerprint': self.registry['source_fingerprint'],
            'reviewed': True, 'reason': 'Synthetic staff-reviewed invoice worksheet', 'groups': [],
            'lines': [{'line_id': self.line_id, 'logical_document_id': self.invoice['logical_id'],
                'description': 'Description explicitly checked by staff', 'quantity': '3', 'unit': 'pcs',
                'unit_price': '0.1', 'line_amount': '0.3', 'currency': 'EUR', 'origin': 'LT',
                'hs_code': '02071410', 'net_weight': '2.5', 'gross_weight': '3', 'mass_unit': 'kg',
                'field_provenance': {}, 'manual_reason': 'Synthetic source/identity reviewed, not customs approval'}],
            'invoice_totals': [{'logical_document_id': self.invoice['logical_id'], 'currency': 'EUR',
                'goods_total': '0.3', 'manual_reason': 'Synthetic reviewed total'}]}
        body.update(updates); return body

    def refresh_tasks(self):
        response = reconciliation.inspect_reconciliation(1, 1)
        state = jobs.inspect_jobs(1, 1)
        return jobs.refresh_jobs(1, 1, {'request_id': str(uuid4()), 'enabled': True,
            'expected_revision': state['revision'], 'expected_registry_revision': response['registry_revision'],
            'expected_goods_revision': response['goods_revision'], 'expected_source_fingerprint': response['source_fingerprint'],
            'expected_proposal_fingerprint': response['reconciliation']['proposal_fingerprint']})

    def payload(self, **updates):
        state = answers.inspect_answers(1, 1)
        body = {'request_id': str(uuid4()), 'action': 'answer', 'task_id': self.task['task_id'],
            'line_id': self.line_id, 'fields': ['origin'], 'same_item_reviewed': True,
            'reason': 'Staff explicitly matched the same invoice item and checked saved value',
            **{'expected_' + key: state[key] for key in ('revision', 'automation_revision', 'registry_revision',
                'goods_revision', 'source_fingerprint', 'proposal_fingerprint')}}
        body.update(updates); return body

    def snapshot(self):
        return self.base.helper.snapshot()

    def ledger(self):
        with self.fx.sessions() as db:return answers._load(db.get(OrderDraft, 1), 1)

    def assert_preserved(self, before):
        after = self.snapshot()
        data = deepcopy(after[0]); data.pop(answers.KEY, None)
        original = deepcopy(before[0]); original.pop(answers.KEY, None)
        self.assertEqual(data, original); self.assertEqual(before[1:3], after[1:3])
        for path, digest in self.originals.items():self.assertEqual(sha256(Path(path).read_bytes()).hexdigest(), digest)

    def test_read_only_current_tasks_and_exact_saved_values_without_description_guess(self):
        before = self.snapshot(); state = answers.inspect_answers(1, 1)
        task = next(row for row in state['tasks'] if row['task_id'] == self.task['task_id'])
        self.assertTrue(task['answerable'] and task['can_answer'])
        self.assertEqual(task['line_choices'][0]['values'], {'hs_code': '02071410', 'origin': 'LT'})
        self.assertEqual(task['line_choices'][0]['description'], 'Description explicitly checked by staff')
        self.assertEqual(before, self.snapshot())
        self.assertFalse(state['can_apply'] or state['can_send'] or state['ready_for_submission'])

    def test_partial_answer_then_complete_coverage_requires_separate_explicit_close(self):
        before = self.snapshot()
        partial = answers.record_answer(1, 1, self.payload())
        task = next(task for task in partial['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertEqual(task['resolution_status'], 'partial'); self.assertFalse(task['closed_current'])
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'coverage_incomplete'):
            answers.record_answer(1, 1, self.payload(action='close', fields=[]))
        completed = answers.record_answer(1, 1, self.payload(fields=['hs_code']))
        task = next(task for task in completed['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertEqual(task['resolution_status'], 'answered'); self.assertTrue(task['resolutions'][0]['can_close'])
        self.assertFalse(task['closed_current'])
        closed = answers.record_answer(1, 1, self.payload(action='close', fields=[]))
        task = next(task for task in closed['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertEqual(task['resolution_status'], 'closed'); self.assertTrue(task['closed_current'])
        self.assertFalse(closed['can_apply'] or closed['can_send'] or closed['ready_for_submission'])
        self.assert_preserved(before)

    def test_server_captures_values_and_goods_receipt_in_immutable_chain(self):
        answers.record_answer(1, 1, self.payload(fields=['origin', 'hs_code']))
        entry = self.ledger()['entries'][0]
        self.assertEqual(entry['values']['origin']['value'], 'LT')
        self.assertEqual(entry['values']['origin']['value_sha256'], answers._hash('LT'))
        self.assertEqual(entry['binding']['goods_receipt_sha256'], self.saved_goods['operation_receipt']['receipt_sha256'])
        self.assertNotIn('values', entry['request'])

    def test_exact_uuid_replay_before_original_io_and_changed_intent_conflict(self):
        body = self.payload(); first = answers.record_answer(1, 1, body); before = self.snapshot()
        with patch.object(preview, 'verified_bytes', side_effect=AssertionError('replay must not read originals')):
            replay = answers.record_answer(1, 1, body)
            self.assertEqual(first['operation_receipt'], replay['operation_receipt'])
            self.assertTrue(replay['replayed']); self.assertFalse(replay['source_current'] or replay['tasks_current'])
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'request_reused'):
                answers.record_answer(1, 1, {**body, 'reason': 'A changed decision'})
        self.assertEqual(before, self.snapshot())

    def test_closed_task_new_uuid_is_canonical_noop_and_cannot_accept_more_answers(self):
        answers.record_answer(1, 1, self.payload(fields=['origin', 'hs_code']))
        first = answers.record_answer(1, 1, self.payload(action='close', fields=[])); before = self.snapshot()
        again = answers.record_answer(1, 1, self.payload(action='close', fields=[]))
        self.assertFalse(again['changed'] or again['request_consumed'])
        self.assertEqual(first['operation_receipt'], again['operation_receipt'])
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'task_closed'):
            answers.record_answer(1, 1, self.payload())
        self.assertEqual(before, self.snapshot())

    def test_missing_or_unsupported_values_cannot_be_fabricated_by_the_caller(self):
        before = self.snapshot(); body = self.payload()
        for extra in ({'values': {'origin': 'US'}}, {'same_item_reviewed': False}, {'same_item_reviewed': 1},
                      {'actor_id': 2}, {'fields': ['origin', 'origin']}, {'action': 'close', 'fields': ['origin']}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):answers.AnswerIn.model_validate({**body, **extra})
        for fields in (['package_count'], ['description']):
            with self.subTest(fields=fields), self.assertRaises(packages.DeclarationAttachmentConflictError):
                answers.record_answer(1, 1, {**body, 'fields': fields})
        self.assertEqual(before, self.snapshot())

    def test_foreign_actor_is_denied_before_source_io(self):
        body = self.payload(); before = self.snapshot()
        with patch.object(preview, 'verified_bytes', side_effect=AssertionError('foreign private I/O')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):answers.record_answer(1, 2, body)
            with self.assertRaises(packages.DeclarationAttachmentAccessError):answers.inspect_answers(1, 2)
        self.assertEqual(before, self.snapshot())

    def test_stale_revisions_and_fingerprint_are_rejected_without_erasure(self):
        body = self.payload(); before = self.snapshot()
        for name in ['expected_automation_revision', 'expected_registry_revision', 'expected_goods_revision',
                     'expected_source_fingerprint', 'expected_proposal_fingerprint']:
            changed = 0 if isinstance(body[name], int) else '0' * 64
            with self.subTest(name=name), self.assertRaises(packages.DeclarationAttachmentConflictError):
                answers.record_answer(1, 1, {**body, name: changed})
        self.assertEqual(before, self.snapshot())

    def test_goods_resave_invalidates_answers_even_if_field_values_stay_identical(self):
        answers.record_answer(1, 1, self.payload(fields=['origin', 'hs_code']))
        old = deepcopy(self.ledger())
        goods.save_goods(1, 1, self.goods_payload(expected_revision=1))
        self.refresh_tasks()
        state = answers.inspect_answers(1, 1)
        self.assertTrue(state['tasks_current']); self.assertFalse(any(row['current'] for row in state['history']))
        task = next(task for task in state['tasks'] if task['code'] == 'goods_fields_need_review')
        self.assertFalse(any(row['can_close'] for row in task['resolutions']))
        self.assertEqual(old, self.ledger())

    def test_worker_claim_revision_alone_does_not_make_snapshot_answers_stale(self):
        answers.record_answer(1, 1, self.payload(fields=['origin']))
        claim = jobs._claim(1)
        self.assertIsNotNone(claim)
        state = answers.inspect_answers(1, 1)
        self.assertTrue(state['history'][0]['current'])
        answers.record_answer(1, 1, self.payload(fields=['hs_code']))
        self.assertTrue(next(task for task in answers.inspect_answers(1, 1)['tasks']
                             if task['task_id'] == self.task['task_id'])['resolutions'][0]['can_close'])

    def test_answer_audit_failure_rolls_back_whole_new_namespace(self):
        body = self.payload(); before = self.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):answers.record_answer(1, 1, body)
        self.assertEqual(before, self.snapshot())

    def test_close_audit_failure_preserves_prior_answers_and_open_task(self):
        answers.record_answer(1, 1, self.payload(fields=['origin', 'hs_code']))
        body = self.payload(action='close', fields=[]); before = self.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=RuntimeError('synthetic close audit failure')):
            with self.assertRaises(RuntimeError):answers.record_answer(1, 1, body)
        self.assertEqual(before, self.snapshot())
        self.assertFalse(next(task for task in answers.inspect_answers(1, 1)['tasks'] if task['task_id'] == self.task['task_id'])['closed_current'])

    def test_corrupt_or_rehashed_invented_captured_value_is_rejected(self):
        answers.record_answer(1, 1, self.payload())
        with self.fx.sessions() as db:
            draft = db.get(OrderDraft, 1); data = deepcopy(draft.extracted_data)
            entry = data[answers.KEY]['entries'][0]
            entry['values']['origin']['value'] = 'US'; entry['values']['origin']['value_sha256'] = answers._hash('US')
            entry['receipt_sha256'] = answers._hash({key: value for key, value in entry.items() if key != 'receipt_sha256'})
            draft.extracted_data = data; db.commit()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'history_invalid'):
            answers.inspect_answers(1, 1)

    def test_answer_limits_keep_reserved_close_available(self):
        answers.record_answer(1, 1, self.payload(fields=['origin', 'hs_code']))
        boundary = answers._size(self.ledger())
        with patch.object(answers, 'MAX_ANSWERS', 1), patch.object(answers, 'MAX_ANSWER_BYTES', boundary):
            state = answers.inspect_answers(1, 1); task = next(task for task in state['tasks'] if task['task_id'] == self.task['task_id'])
            self.assertTrue(task['answerable']); self.assertFalse(task['can_answer'])
            self.assertTrue(task['resolutions'][0]['can_close'])
            closed = answers.record_answer(1, 1, self.payload(action='close', fields=[]))
            self.assertTrue(next(task for task in closed['tasks'] if task['task_id'] == self.task['task_id'])['closed_current'])

    def test_actual_source_change_preserves_answers_and_revokes_task_currency(self):
        answers.record_answer(1, 1, self.payload()); old = deepcopy(self.ledger())
        self.seed(second=True)
        state = answers.inspect_answers(1, 1)
        self.assertFalse(state['tasks_current']); self.assertFalse(any(item['current'] for item in state['history']))
        self.assertEqual(old, self.ledger())

    def test_current_proposal_change_between_initial_and_final_read_blocks_write(self):
        body = self.payload(); before = self.snapshot()
        original = answers._observe; calls = 0
        def changed(*args):
            nonlocal calls
            state = original(*args); calls += 1
            if calls == 2:state['context']['proposal_fingerprint'] = 'f' * 64
            return state
        with patch.object(answers, '_observe', side_effect=changed):
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'context_changed'):
                answers.record_answer(1, 1, body)
        self.assertEqual(before, self.snapshot())

    def resave_registry_and_goods(self, **goods_updates):
        self.registry = self.base.save(self.base.payload(revision=self.registry['revision']))
        self.invoice = next(row for row in self.registry['documents'] if row['document_kind'] == 'invoice')
        current = goods.inspect_goods(1, 1)
        self.saved_goods = goods.save_goods(1, 1, self.goods_payload(expected_revision=current['revision'], **goods_updates))
        self.refresh_tasks()
        self.task = next(task for task in answers.inspect_answers(1, 1)['tasks'] if task['code'] == 'goods_fields_need_review')

    def test_one_saved_line_cannot_answer_two_distinct_raw_invoice_lines(self):
        self.seed(second=True); self.resave_registry_and_goods()
        state = answers.inspect_answers(1, 1)
        tasks = [task for task in state['tasks'] if task['code'] == 'goods_fields_need_review']
        self.assertEqual(len(tasks), 2)
        self.task = tasks[0]
        answers.record_answer(1, 1, self.payload(fields=['origin']))
        before = self.snapshot()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'line_already_linked'):
            answers.record_answer(1, 1, self.payload(task_id=tasks[1]['task_id'], fields=['hs_code']))
        self.assertEqual(before, self.snapshot())
        second = next(task for task in answers.inspect_answers(1, 1)['tasks'] if task['task_id'] == tasks[1]['task_id'])
        self.assertEqual(second['line_choices'], [])

    def test_close_does_not_combine_partial_fields_from_two_saved_lines(self):
        payload = self.goods_payload(expected_revision=1)
        other = deepcopy(payload['lines'][0]); other['line_id'] = str(uuid4()); other['origin'] = 'US'
        payload['lines'].append(other); payload['invoice_totals'][0]['goods_total'] = '0.6'
        goods.save_goods(1, 1, payload); self.refresh_tasks()
        answers.record_answer(1, 1, self.payload(fields=['origin']))
        answers.record_answer(1, 1, self.payload(line_id=other['line_id'], fields=['hs_code']))
        before = self.snapshot()
        for line_id in [self.line_id, other['line_id']]:
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'coverage_incomplete'):
                answers.record_answer(1, 1, self.payload(action='close', line_id=line_id, fields=[]))
        self.assertEqual(before, self.snapshot())

    def test_package_count_and_type_remain_unsupported_even_after_known_fields_answered(self):
        self.seed(packages=False); self.resave_registry_and_goods()
        state = answers.inspect_answers(1, 1)
        task = next(task for task in state['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertEqual(set(task['unsupported_fields']), {'package_count', 'package_type'})
        answers.record_answer(1, 1, self.payload(fields=['origin', 'hs_code']))
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'coverage_incomplete'):
            answers.record_answer(1, 1, self.payload(action='close', fields=[]))
        task = next(task for task in answers.inspect_answers(1, 1)['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertFalse(task['closed_current'] or any(row['can_close'] for row in task['resolutions']))

    def test_relationship_task_cannot_be_closed_or_answered_as_a_missing_field(self):
        state = answers.inspect_answers(1, 1)
        unsupported = next(task for task in state['tasks'] if task['code'] != 'goods_fields_need_review')
        self.assertFalse(unsupported['answerable'])
        before = self.snapshot()
        for action, fields in [('answer', ['origin']), ('close', [])]:
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'task_unsupported'):
                answers.record_answer(1, 1, self.payload(task_id=unsupported['task_id'], action=action, fields=fields))
        self.assertEqual(before, self.snapshot())

    def test_empty_saved_field_is_not_an_answer(self):
        payload = self.goods_payload(expected_revision=1); payload['lines'][0]['origin'] = None
        goods.save_goods(1, 1, payload); self.refresh_tasks(); before = self.snapshot()
        with self.assertRaises(ValueError):answers.record_answer(1, 1, self.payload(fields=['origin']))
        self.assertEqual(before, self.snapshot())

    def test_actor_revoked_before_final_check_prevents_answer_commit(self):
        body = self.payload(); before = self.snapshot()
        original = answers._observe; calls = 0
        def revoke(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                with self.fx.sessions() as db:
                    db.get(User, 1).is_active = False; db.commit()
            return original(*args)
        with patch.object(answers, '_observe', side_effect=revoke):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):answers.record_answer(1, 1, body)
        self.assertEqual(before, self.snapshot())

    def many_saved_lines(self):
        payload = self.goods_payload(expected_revision=1)
        base = payload['lines'][0]
        payload['lines'] = [{**deepcopy(base), 'line_id': str(uuid4())} for _ in range(30)]
        payload['invoice_totals'][0]['goods_total'] = str(Decimal('0.3') * 30)
        goods.save_goods(1, 1, payload); self.refresh_tasks()
        return sorted(line['line_id'] for line in payload['lines'])

    def test_preview_caps_are_explicit_and_prior_full_answer_remains_first_for_close(self):
        identities = self.many_saved_lines()
        task = next(task for task in answers.inspect_answers(1, 1)['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertEqual(task['available_line_count'], 30); self.assertEqual(len(task['line_choices']), 20)
        self.assertTrue(task['line_choices_truncated'])
        selected = identities[-1]
        self.assertNotIn(selected, {row['line_id'] for row in task['line_choices']})
        answers.record_answer(1, 1, self.payload(line_id=selected, fields=['origin', 'hs_code']))
        task = next(task for task in answers.inspect_answers(1, 1)['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertEqual(task['line_choices'][0]['line_id'], selected)
        self.assertTrue(next(row for row in task['resolutions'] if row['line_id'] == selected)['can_close'])
        closed = answers.record_answer(1, 1, self.payload(action='close', line_id=selected, fields=[]))
        task = next(task for task in closed['tasks'] if task['task_id'] == self.task['task_id'])
        self.assertEqual(task['line_choices'][0]['line_id'], selected); self.assertTrue(task['closed_current'])
        self.assertEqual(len(task['resolutions']), 1)

    def test_global_choice_count_and_byte_caps_do_not_fabricate_completeness(self):
        self.many_saved_lines(); before = self.snapshot()
        with patch.object(answers, 'MAX_CHOICES_TOTAL', 1):
            task = next(task for task in answers.inspect_answers(1, 1)['tasks'] if task['task_id'] == self.task['task_id'])
            self.assertEqual(len(task['line_choices']), 1); self.assertTrue(task['line_choices_truncated'])
        with patch.object(answers, 'MAX_CHOICE_BYTES', 0):
            state = answers.inspect_answers(1, 1)
            task = next(task for task in state['tasks'] if task['task_id'] == self.task['task_id'])
            self.assertEqual(task['line_choices'], []); self.assertEqual(task['available_line_count'], 30)
            self.assertTrue(task['line_choices_truncated'] and task['answerable'])
            self.assertFalse(task['can_answer'] or task['closed_current'])
            self.assertEqual(task['unsupported_reason'], 'line_choice_limit')
            self.assertFalse(state['can_apply'] or state['can_send'] or state['ready_for_submission'])
        self.assertEqual(before, self.snapshot())

    def test_concurrent_same_uuid_has_one_receipt_and_one_audit(self):
        if self.fx.engine.dialect.name != 'postgresql':self.skipTest('private PG13 row-lock concurrency')
        body = self.payload(); barrier = threading.Barrier(2); results, errors = [], []
        before = self.snapshot()
        def submit():
            try:
                barrier.wait(timeout=5); results.append(answers.record_answer(1, 1, body))
            except BaseException as error:errors.append(error)
        threads = [threading.Thread(target=submit) for _ in range(2)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(timeout=20)
        self.assertFalse(errors, errors); self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(len(results), 2); self.assertEqual(results[0]['operation_receipt'], results[1]['operation_receipt'])
        self.assertEqual(len(self.ledger()['entries']), 1); self.assertEqual(self.snapshot()[3], before[3] + 1)


if __name__ == '__main__':unittest.main()
