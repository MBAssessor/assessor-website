"""Origin question proposals stay bounded, conditional and source/line bound."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from app.domain.document_register import origin_questions as subject
from app.domain.document_register.cross_document import reconcile_documents
from test_document_cross_document import document, line, reference


def source(count=1, kinds=None):
    docs, lines, registry = [], [], []
    for i in range(count):
        doc = document(f'inv{i}', physical=i+1)
        doc['references'] = [reference(doc, value={'number': f'INV-{i}', 'date': '2026-10-29', 'issuer': 'Example'})]
        docs.append(doc)
        lines.append(line(doc, identity=f'line{i}', item=f'SKU-{i}', fields={'description': f'Prekė {i}'}))
        registry.append({'logical_id': f'inv{i}', 'document_id': i+1, 'page_start': 1,
                         'page_end': 2, 'confirmed': True, 'document_number': f'INV-{i}'})
    result = reconcile_documents(scope_id='draft:22', source_fingerprint='a'*64,
                                 documents=docs, lines=lines, required_fields=['origin'])
    return result, registry


class OriginQuestionsTests(unittest.TestCase):
    def test_missing_origin_prepares_cited_invoice_item_question_without_writes(self):
        result, registry = source()
        before = deepcopy((result, registry))
        prepared = subject.prepare_origin_questions(result, registry, export_context='verified_export')
        question = prepared['questions'][0]
        self.assertEqual(question['invoice_number'], 'INV-0')
        self.assertEqual(question['invoice_line_id'], 'line0')
        self.assertEqual(question['logical_document_id'], 'inv0')
        self.assertEqual(question['document_id'], 1)
        self.assertEqual(question['page'], 1)
        self.assertEqual(question['task_id'], result['tasks'][0]['task_id'])
        self.assertIn('Prašome nurodyti šios prekės kilmės šalį', question['question'])
        self.assertIn('„Prekė 0“', question['question'])
        self.assertIn('kilmės nuskaityti nepavyko', question['question'])
        self.assertNotIn('eilutės ID', question['question'])
        self.assertNotIn('registro ID', question['question'])
        self.assertIsNone(question['origin'])
        self.assertFalse(question['requires_export_confirmation'])
        self.assertFalse(prepared['can_send'] or prepared['changed'] or question['can_send'])
        self.assertEqual((result, registry), before)

    def test_unconfirmed_export_stays_conditional_and_never_infers_from_country(self):
        result, registry = source()
        result['seller_country'] = 'LT'
        question = subject.prepare_origin_questions(result, registry)['questions'][0]
        self.assertTrue(question['requires_export_confirmation'])
        self.assertIn('eksporto kontekstą dar reikia patvirtinti', question['question'])
        self.assertIsNone(question['origin'])
        with self.assertRaises(ValueError):
            subject.prepare_origin_questions(result, registry, export_context='LT')

    def test_known_conflicting_and_unreadable_observed_origins_do_not_become_missing(self):
        for origin in [
            {'state': 'proposed', 'value': 'LT', 'observations': []},
            {'state': 'conflict', 'value': None, 'observations': []},
            {'state': 'not_found', 'value': None, 'observations': [{'value': None}]},
        ]:
            result, registry = source(); result['goods'][0]['fields']['origin'] = origin
            self.assertEqual(subject.prepare_origin_questions(result, registry)['questions'], [])

    def test_two_invoices_and_multiple_items_preserve_identity_and_do_not_deduplicate_by_text(self):
        result, registry = source(2)
        second = deepcopy(result['goods'][0]); second['invoice_line_id'] = 'second-item'
        result['goods'].append(second)
        original = deepcopy(result['original_lines'][0]); original['line_id'] = 'second-item'
        result['original_lines'].append(original)
        questions = subject.prepare_origin_questions(result, registry)['questions']
        self.assertEqual(len(questions), 3)
        self.assertEqual(len({item['question_id'] for item in questions}), 3)
        self.assertEqual({item['invoice_number'] for item in questions}, {'INV-0', 'INV-1'})

    def test_repeated_input_and_ordering_do_not_duplicate_or_change_question_ids(self):
        result, registry = source(2)
        first = subject.prepare_origin_questions(result, registry)
        result['goods'].append(deepcopy(result['goods'][0]))
        for key in ['goods', 'original_documents', 'original_lines', 'tasks']:
            result[key].reverse()
        self.assertEqual(subject.prepare_origin_questions(result, list(reversed(registry))), first)

    def test_changed_source_or_proposal_produces_a_new_question_context(self):
        result, registry = source()
        first = subject.prepare_origin_questions(result, registry)['questions'][0]['question_id']
        for key in ['source_fingerprint', 'proposal_fingerprint']:
            changed = deepcopy(result); changed[key] = 'c'*64
            self.assertNotEqual(subject.prepare_origin_questions(changed, registry)['questions'][0]['question_id'], first)

    def test_conflicting_invoice_numbers_are_not_arbitrarily_selected(self):
        result, registry = source(); registry[0]['document_number'] = 'OTHER-INV'
        question = subject.prepare_origin_questions(result, registry)['questions'][0]
        self.assertIsNone(question['invoice_number'])
        self.assertEqual(question['invoice_number_state'], 'ambiguous')
        self.assertIn('numeris nenustatytas', question['question'])

    def test_unknown_number_description_and_exact_page_are_not_invented(self):
        result, registry = source()
        registry[0]['document_number'] = None; result['original_documents'][0]['references'] = []
        result['goods'][0]['fields']['description'] = {'state': 'not_found', 'value': None, 'observations': []}
        result['original_lines'][0]['fields'] = {}
        question = subject.prepare_origin_questions(result, registry)['questions'][0]
        self.assertIsNone(question['invoice_number']); self.assertIsNone(question['description_quote'])
        self.assertIsNone(question['page']); self.assertEqual(question['page_start'], 1)

    def test_unconfirmed_or_mismatched_registry_original_line_and_hash_fail_closed(self):
        for field, value in [('confirmed', False), ('document_id', 9), ('page_end', 3)]:
            result, registry = source(); registry[0][field] = value
            with self.assertRaisesRegex(ValueError, 'context_invalid'):
                subject.prepare_origin_questions(result, registry)
        result, registry = source(); result['source_fingerprint'] = 'invalid'
        with self.assertRaises(ValueError): subject.prepare_origin_questions(result, registry)
        result, registry = source(); result['original_lines'][0]['logical_document_id'] = 'different'
        with self.assertRaises(ValueError): subject.prepare_origin_questions(result, registry)

    def test_ambiguous_duplicate_identity_is_rejected_instead_of_picking_a_row(self):
        result, registry = source()
        changed = deepcopy(result['goods'][0]); changed['logical_document_id'] = 'other'
        result['goods'].append(changed)
        with self.assertRaises(ValueError): subject.prepare_origin_questions(result, registry)

    def test_question_and_count_limits_never_silently_truncate(self):
        result, registry = source()
        with patch.object(subject, 'MAX_QUESTION_CHARS', 30):
            with self.assertRaisesRegex(ValueError, 'text_limit'):
                subject.prepare_origin_questions(result, registry)
        result, registry = source(120)
        self.assertEqual(len(subject.prepare_origin_questions(result, registry)['questions']), 120)
        result, registry = source(121)
        with self.assertRaisesRegex(ValueError, 'question_limit'):
            subject.prepare_origin_questions(result, registry)

    def test_no_goods_yields_no_questions_and_does_not_claim_missing_origin(self):
        result, registry = source(0)
        self.assertEqual(subject.prepare_origin_questions(result, registry)['questions'], [])

    def test_origin_certificate_changes_missing_question_to_source_review(self):
        result, registry = source()
        registry[0]['issue_date'] = '2026-10-27'
        registry.append({'logical_id': 'certificate', 'document_kind': 'origin_certificate',
                         'confirmed': True, 'document_date': '2026-10-09', 'document_date_role': 'loading'})
        before = deepcopy((result, registry))
        question = subject.prepare_origin_questions(result, registry)['questions'][0]
        self.assertEqual(question['question_kind'], 'origin_document_review')
        self.assertIn('2026-10-09', question['question'])
        self.assertIn('2026-10-27', question['question'])
        self.assertNotIn('kilmės nuskaityti nepavyko', question['question'])
        self.assertIsNone(question['origin'])
        self.assertEqual((result, registry), before)
        old_id = question['question_id']
        registry[-1]['document_date'] = '2026-10-10'
        self.assertNotEqual(subject.prepare_origin_questions(result, registry)['questions'][0]['question_id'], old_id)

    def test_unreviewed_certificate_is_not_used_to_assert_its_date(self):
        result, registry = source()
        registry.append({'logical_id': 'certificate', 'document_kind': 'origin_certificate',
                         'confirmed': False, 'document_date': '2026-10-09', 'document_date_role': 'loading'})
        question = subject.prepare_origin_questions(result, registry)['questions'][0]
        self.assertEqual(question['question_kind'], 'origin_document_review')
        self.assertNotIn('2026-10-09', question['question'])
        self.assertIsNone(question['origin'])


if __name__ == '__main__':
    unittest.main()
