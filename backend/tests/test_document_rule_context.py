"""Rules reach both model roles; proposals stay sourced and cannot approve."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from app.domain.document_register import candidates, rule_context
from app.domain.document_register.ex1_source_plans import PLANS


def analyze(*bodies):
    text = '\n'.join(bodies)
    pages, offset = [], 0
    for number, body in enumerate(bodies, 1):
        pages.append({'page': number, 'start': offset, 'end': offset + len(body),
                      'method': 'tesseract_local', 'uncertain': True, 'text_available': bool(body.strip())})
        offset += len(body) + 1
    return candidates.analyze_review(text, pages)


class DocumentRuleContextTests(unittest.TestCase):
    def test_catalog_uses_existing_plans_without_changing_authority(self):
        catalog = rule_context.catalog()
        self.assertEqual(catalog['source_plans'], PLANS)
        self.assertFalse(catalog['all_official_rules_implemented'])
        catalog['source_plans'].clear()
        self.assertTrue(rule_context.catalog()['source_plans'])
        for role in rule_context.ROLE_PLANS:
            context = rule_context.for_role(role)
            self.assertEqual(context['catalog_sha256'], rule_context.catalog()['sha256'])
            self.assertLess(len(rule_context.system_rules(role).encode()), 16000)
            self.assertEqual(set(context['source_plans']), set(rule_context.ROLE_PLANS[role]))
        with self.assertRaises(ValueError):
            rule_context.for_role('untrusted_role')
        prompt = rule_context.system_rules('document_assessment', document_types=['packing_list'])
        payload = json.loads(prompt.split('\n')[-1])
        self.assertEqual(set(payload['source_plans']), {'document_reference', 'document_validity'})
        self.assertEqual(set(payload['document_rules']), set(rule_context.DOCUMENT_RULES))
        self.assertLess(len(prompt.encode()), 3300)

    def test_changed_rule_changes_binding_and_analysis_without_mutating_sources(self):
        before = rule_context.binding('document_assessment')
        replacement = {**rule_context.DOCUMENT_RULES['date_role'], 'rule': 'Synthetic changed rule'}
        with patch.dict(rule_context.DOCUMENT_RULES, date_role=replacement):
            after = rule_context.binding('document_assessment')
            self.assertNotEqual(before, after)
            self.assertEqual(analyze('INVOICE No. A-7')['rules_context'], after)
        self.assertEqual(before, rule_context.binding('document_assessment'))

    def test_cyrillic_packing_number_date_and_continuation(self):
        first = 'Упаковочный лист Но. 2747\nСтр.1 из2\nДата выдачи документа: 04.11.2026'
        second = 'Стр.2 из2\nПалеты 14–23\nДата выдачи документа: 04.11.2026'
        result = analyze(first, second)
        self.assertEqual(result['unassigned_pages'], [])
        self.assertEqual(len(result['documents']), 1)
        doc = result['documents'][0]
        self.assertEqual((doc['page_start'], doc['page_end']), (1, 2))
        self.assertIn('2747', [f['normalized_value'] for f in doc['field_candidates'] if f['field_name'] == 'document_number'])
        self.assertEqual({f['normalized_value'] for f in doc['field_candidates'] if f['field_name'] == 'issue_date'}, {'2026-11-04'})
        text = first + '\n' + second
        for field in doc['field_candidates']:
            self.assertEqual(text[field['start']:field['end']], field['raw_value'])
        self.assertEqual(doc['status'], 'proposed')
        self.assertNotIn('confirmed', doc)

    def test_conflicting_continuation_dates_both_remain_visible(self):
        result = analyze('Упаковочный лист Но. 2747\nСтр.1 из2\nДата выдачи документа: 04.11.2026',
                         'Стр.2 из2\nДата выдачи документа: 05.11.2026')
        doc = result['documents'][0]
        self.assertEqual(doc['page_end'], 2)
        dates = [f for f in doc['field_candidates'] if f['field_name'] == 'issue_date']
        self.assertEqual({f['normalized_value'] for f in dates}, {'2026-11-04', '2026-11-05'})
        self.assertTrue(all('multiple_labeled_values' in f['uncertainties'] for f in dates))

    def test_ocr_damaged_packing_counter_needs_matching_total_and_date(self):
        first = 'Упаковочный лист Но. 2747\nСтр.1 из2\nДата выдачи документа: 04.11.2026'
        second = 'Стр. 2 03 2\nПалеты 14–23\nДата выдачи документа: 04.11.2026'
        doc = analyze(first, second)['documents'][0]
        self.assertEqual(doc['page_end'], 2)
        self.assertIn('ocr_page_counter_requires_review', doc['uncertainties'])
        damaged_first = 'Стр. 1132\n' + first.replace('Стр.1 из2\n', '')
        self.assertEqual(analyze(damaged_first, second)['documents'][0]['page_end'], 2)
        self.assertEqual(analyze(damaged_first.replace('1132', '1133'), second)['documents'][0]['page_end'], 1)
        for changed in (second.replace('03 2', '03 3'), second.replace('04.11', '05.11')):
            result = analyze(first, changed)
            self.assertEqual(result['documents'][0]['page_end'], 1)
            self.assertEqual(result['unassigned_pages'][0]['page'], 2)

    def test_loading_date_not_issue_or_validity_and_missing_number_not_proof(self):
        doc = analyze('СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ\nДата загрузки: 04.11.2026\nReference veterinary LT0414014/EXP26050735')['documents'][0]
        self.assertFalse(any(f['field_name'] in {'issue_date', 'document_number'} for f in doc['field_candidates']))
        dates = [f for f in doc['field_candidates'] if f['field_name'] == 'document_date']
        self.assertEqual([(f['normalized_value'], f['date_role']) for f in dates], [('2026-11-04', 'loading')])
        self.assertNotIn('number_absence_confirmed', doc)
        self.assertFalse(any(f['normalized_value'] == 'B/N' for f in doc['field_candidates']))
        english = analyze('CERTIFICATE OF ORIGIN\nLoading date: 04/11/2026')['documents'][0]
        date = next(f for f in english['field_candidates'] if f['field_name'] == 'document_date')
        self.assertIsNone(date['normalized_value'])

    def test_description_model_receives_same_catalog_but_own_role(self):
        import test_description_ai as fixture
        result, completed = fixture.DescriptionAITests().output()
        body = completed.call_args.args[0]
        self.assertIn(rule_context.for_role('goods_description')['sha256'], body['messages'][0]['content'])
        self.assertEqual(result['identity']['rules_context'], rule_context.binding('goods_description'))
        self.assertNotIn('confirmed', result)

    def test_inference_deadline_stays_bounded_and_default_unchanged(self):
        from app.domain.document_register.local_ai import LocalLlamaAdapter, LocalAIError
        options = dict(port=12345, model_id='test', model_sha256='a'*64, runtime_version='test')
        self.assertEqual(LocalLlamaAdapter(**options).timeout_seconds, 15)
        self.assertEqual(LocalLlamaAdapter(**options, timeout_seconds=60).timeout_seconds, 60)
        self.assertEqual(LocalLlamaAdapter(**options, timeout_seconds=120).timeout_seconds, 120)
        for timeout in (121, float('inf'), float('nan'), True):
            with self.assertRaises(LocalAIError):
                LocalLlamaAdapter(**options, timeout_seconds=timeout)


class DocumentRuleBindingIntegrationTests(unittest.TestCase):
    def test_rule_change_revokes_stale_apply_preserves_decisions_and_history(self):
        import test_document_register_reviews as fixture
        from app.domain.document_register import reviews
        from app.domain.declarations import attachment_packager as packages
        helper = fixture.DocumentRegisterReviewTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        saved = helper.save(helper.payload())
        original = deepcopy(saved['documents'])
        before = helper.helper.snapshot()
        replacement = {**rule_context.DOCUMENT_RULES['date_role'], 'rule': 'Synthetic new rule revision'}
        with patch.dict(rule_context.DOCUMENT_RULES, date_role=replacement):
            current = reviews.inspect_reviews(1, 1)
            self.assertFalse(current['source_current'])
            self.assertEqual(current['documents'], original)
            self.assertEqual(len(current['history']), 1)
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                reviews.apply_review(1, 1, helper.apply_payload(saved))
        self.assertEqual(before, helper.helper.snapshot())


if __name__ == '__main__':
    unittest.main()
