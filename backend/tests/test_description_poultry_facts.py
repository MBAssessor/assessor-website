"""Synthetic source grammar regressions; no packet edits or real inference."""
from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.domain.document_register import controlled_wording as wording
from app.domain.document_register.description_ai import LocalDescriptionAdapter, _evidence_rows


class PoultryDescriptionTests(unittest.TestCase):
    source = 'Frozen chicken broiler wings'

    def context(self, source=None, evidence=None):
        return {'target_id':'synthetic-wing-row', 'original_description':source or self.source,
                'max_length':280, 'policy_version':'goods_description_lt_v1', 'evidence':evidence or []}

    def adapter(self):
        return LocalDescriptionAdapter(port=12345, model_id='synthetic-14b', model_sha256='b'*64,
            runtime_version='synthetic', enabled=True, timeout_seconds=1, max_tokens=64, api_key='c'*64)

    def test_leading_and_trailing_state_have_identical_typed_facts(self):
        a = wording.build_facts(self.source, [])
        b = wording.build_facts('Chicken broiler wings frozen', [])
        self.assertTrue(a['ready']); self.assertEqual(a['facts'], b['facts'])
        self.assertEqual(a['facts']['product'], 'chicken')
        self.assertEqual(a['facts']['poultry_class'], 'broiler')
        self.assertEqual(a['facts']['cut'], 'wings')
        self.assertFalse({'whole','boneless','cut_status'} & a['facts'].keys())
        for template in wording.TEMPLATE_IDS:
            self.assertEqual(wording.render(a['facts'], template), 'Viščiukų broilerių sparneliai, sušaldyti.')

    def test_literal_poultry_species_and_plural_state_agreement(self):
        for source, expected in [('Chicken wings chilled','Vištų sparneliai, atšaldyti.'),
                                 ('Fresh turkey wings','Kalakutų sparneliai, švieži.')]:
            result = wording.build_facts(source, [])
            self.assertTrue(result['ready'])
            self.assertEqual(wording.render(result['facts'], 'compact_v1'), expected)
        for source in ['beef wings frozen','turkey broiler wings frozen','chicken MDM wings frozen',
                       'chicken broiler MDM frozen',
                       'chicken wings meat frozen','frozen chicken wings chilled','not frozen chicken wings',
                       'frozen chicken broiler wings boneless','frozen chicken broiler wings whole']:
            self.assertFalse(wording.build_facts(source, [])['ready'], source)

    def test_cut_does_not_weaken_abbreviation_binding_or_hide_contradictions(self):
        self.assertFalse(wording.build_facts('Chicken broiler wings fro',
                                            ['Chicken broiler wings frozen'])['ready'])
        self.assertFalse(wording.build_facts('Chicken broiler wings frozen',
                                            ['Chicken broiler wings chilled'])['ready'])
        facts = wording.build_facts(self.source, [])['facts']
        for key, value in [('cut','whole'), ('poultry_class','layer')]:
            changed = deepcopy(facts); changed[key] = value
            with self.assertRaises(ValueError):
                wording.render(changed, 'compact_v1')

    def test_not_classified_is_explicit_unresolved_qualifier_and_no_model_call(self):
        supplied = self.context(self.source + ', not classified')
        before = deepcopy(supplied)
        result = wording.build_facts(supplied['original_description'], [])
        self.assertFalse(result['ready'])
        self.assertEqual(result['issues'], ['unresolved_qualifier_not_classified'])
        adapter = self.adapter()
        with patch.object(adapter, '_complete') as complete:
            answer = adapter(supplied)
        complete.assert_not_called()
        self.assertFalse(answer['identity']['model_invoked'])
        self.assertIn('not classified', answer['uncertainties'][0])
        self.assertIn('TODO', answer['uncertainties'][0])
        self.assertEqual(answer['description_lt'], '')
        self.assertEqual(supplied, before)

    def test_exact_literal_row_span_excludes_unrelated_invoice_fields(self):
        text = 'Invoice header\n2221234-01 ' + self.source + '\nSeller and account text\n'
        supplied = self.context(evidence=[{'document_id':7,'page':2,'text':text,'source_sha256':'a'*64}])
        before = deepcopy(supplied)
        quotes, bindings = _evidence_rows(supplied)
        self.assertEqual(quotes, [self.source])
        self.assertEqual(text[bindings[0]['start']:bindings[0]['end']], self.source)
        self.assertEqual(bindings[0]['quote_sha256'], sha256(self.source.encode()).hexdigest())
        adapter = self.adapter()
        with patch.object(adapter, '_complete', side_effect=lambda body, validate: validate({'template_id':'compact_v1'})) as complete:
            answer = adapter(supplied)
        self.assertTrue(answer['identity']['model_invoked']); complete.assert_called_once()
        self.assertEqual(supplied, before)
        self.assertIn('sparneliai', answer['description_lt'])

    def test_unknown_row_suffix_never_silently_disappears(self):
        for suffix in [' organic', ' boneless', ' whole', ', not classified', ' 12345']:
            text = 'Header\n' + self.source + suffix + '\nOther fields'
            supplied = self.context(evidence=[{'document_id':7,'page':2,'text':text,'source_sha256':'a'*64}])
            quotes, _ = _evidence_rows(supplied)
            self.assertEqual(quotes, [self.source + suffix])
            adapter = self.adapter()
            with patch.object(adapter, '_complete') as complete:
                result = adapter(supplied)
            self.assertFalse(result['identity']['model_invoked']); complete.assert_not_called()


if __name__ == '__main__':
    unittest.main()
