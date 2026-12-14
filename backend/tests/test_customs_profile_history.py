"""Pinned provenance history is readable; current legal/Apply gates stay strict."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.services import customs_profile_history as history
from app.services.customs_forms import profile
from app.domain.document_register import shipment_context as context
from app.domain.declarations import attachment_packager as packages

ORIGIN = '821f156eadab0f6b555bddf2531eee517cced4769902b362b43cb6654ec13d17'


class ProfileHistoryTests(unittest.TestCase):
    def current(self):
        return deepcopy(profile('ex-ie515-3.10'))

    def test_pinned_history_is_not_current_rules(self):
        current = self.current()
        result = history.compatible_history(ORIGIN, current)
        self.assertEqual(result['origin_catalog_sha256'], ORIGIN)
        self.assertEqual(result['current_catalog_sha256'], packages._digest(current))
        self.assertNotEqual(result['origin_catalog_sha256'], result['current_catalog_sha256'])
        self.assertIs(result['schema_equal'], True)
        self.assertIs(result['rules_review_required'], True)
        self.assertNotIn('historical_rules', result)

    def test_unknown_or_invalid_sha_is_not_an_alias(self):
        for value in ['f' * 64, '../ex-ie515-3.10', '', None, True]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                history.compatible_history(value, self.current())

    def test_changed_tree_and_wrong_profile_stay_blocked(self):
        current = self.current()
        current['tree']['label'] = 'Different field catalog'
        with self.assertRaises(ValueError):
            history.compatible_history(ORIGIN, current)
        current = self.current()
        current['id'] = 'another-form'
        with self.assertRaises(ValueError):
            history.compatible_history(ORIGIN, current)

    def test_tampered_snapshot_is_not_trusted(self):
        original = (history._HISTORY / (ORIGIN + '.json')).read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            snapshot = json.loads(original)
            snapshot['label'] = 'Changed history'
            (directory / (ORIGIN + '.json')).write_text(json.dumps(snapshot))
            with patch.object(history, '_HISTORY', directory), self.assertRaises(ValueError):
                history.compatible_history(ORIGIN, self.current())

    def latest(self, allow=None):
        current = self.current()
        tree = {'tag': 'Declaration', 'text': '', 'children': []}
        data = {'metadata': {'customs_form_id': 'ex-ie515-3.10',
                            'preparation_source_v1': {'catalog_sha256': ORIGIN},
                            'declaration_template': tree}}
        raw = json.dumps(data, ensure_ascii=False, sort_keys=True)
        row = {'id': 19, 'version_no': 19, 'status': 'draft', 'dataset_json': raw,
               'dataset_sha256': hashlib.sha256(raw.encode()).hexdigest()}
        link = {'record_id': 1, 'latest_dataset_id': 19, 'latest_version_no': 19}
        db = SimpleNamespace(execute=lambda *args, **kw: SimpleNamespace(
            mappings=lambda: SimpleNamespace(first=lambda: row)))
        with patch.object(context.saved_forms, '_verified_row', return_value=link), \
                patch.object(context, 'profile', return_value=current), \
                patch.object(context, 'inspect') as current_inspect:
            kwargs = {} if allow is None else {'allow_compatible_history': allow}
            result = context._latest(db, {'record_id': 1}, 22, 1, **kwargs)
            current_inspect.assert_called_once_with('ex-ie515-3.10', tree)
            return result

    def test_latest_default_and_non_boolean_optin_stay_strict(self):
        for value in [None, False, 1, 'true']:
            with self.subTest(value=value), self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.latest(value)

    def test_explicit_read_optin_retains_both_catalog_digests(self):
        result = self.latest(True)
        self.assertEqual(result['catalog_sha256'], ORIGIN)
        self.assertEqual(result['origin_catalog_sha256'], ORIGIN)
        self.assertNotEqual(result['catalog_sha256'], result['current_catalog_sha256'])
        self.assertIs(result['rules_review_required'], True)
        self.assertEqual(result['latest_dataset_id'], 19)


if __name__ == '__main__':
    unittest.main()
