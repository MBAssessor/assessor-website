"""Exact reviewed profile revision pins; equal schemas do not imply equal rules."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.domain.document_register import ex1_collection_catalog as catalog
from app.services.customs_forms import profile


class CollectionRevisionTests(unittest.TestCase):
    def spec(self):
        return deepcopy(profile(catalog.PROFILE))

    def test_current_revision_has_narrow_source_proof(self):
        result = catalog.build_catalog(self.spec())
        self.assertIs(result['source']['verified'], True)
        self.assertEqual(result['source']['manifest_version'], 2)
        self.assertEqual(result['source']['verification_scope'], 'schema_and_reviewed_source_pages')
        self.assertEqual((result['entry_count'], result['field_count']), (303, 235))
        self.assertTrue(all(result['source']['xsd_checks'].values()))
        self.assertIs(result['source']['all_rule_texts_verified'], False)
        self.assertIs(result['all_official_rules_implemented'], False)
        self.assertIs(result['ready_for_submission'], False)

    def test_same_tree_unknown_rule_text_is_not_compatible(self):
        changed = self.spec()
        original_tree = deepcopy(changed['tree'])
        changed['rules']['R580LT'] += '\nUnreviewed rule text'
        self.assertEqual(original_tree, changed['tree'])
        self.assertIs(catalog.build_catalog(changed)['source']['verified'], False)

    def test_same_tree_metadata_drift_is_not_auto_approved(self):
        changed = self.spec()
        changed['deferred_rules'].append('R972LT')
        self.assertEqual(changed['tree'], self.spec()['tree'])
        self.assertIs(catalog.build_catalog(changed)['source']['verified'], False)

    def test_changed_tree_and_source_files_stay_unverified(self):
        changed = self.spec()
        changed['tree']['label'] += ' unreviewed'
        self.assertIs(catalog.build_catalog(changed)['source']['verified'], False)
        changed = self.spec()
        changed['source_files']['IE515.xsd'] = '0' * 64
        self.assertIs(catalog.build_catalog(changed)['source']['verified'], False)

    def test_blindly_repinning_same_tree_cannot_accept_other_rule_change(self):
        changed = self.spec()
        changed['rules']['R580LT'] += '\nUnreviewed change'
        manifest = json.loads(catalog.MANIFEST.read_text())
        manifest['profile_content_sha256'] = catalog.digest(changed)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'manifest.json'
            path.write_text(json.dumps(manifest))
            with patch.object(catalog, 'MANIFEST', path):
                self.assertIs(catalog.build_catalog(changed)['source']['verified'], False)

    def test_original_revision_is_history_not_current_collection_source(self):
        manifest = json.loads(catalog.MANIFEST.read_text())
        previous = json.loads((catalog.BASE / manifest['previous_revision']['snapshot_path']).read_text())
        self.assertEqual(catalog.digest(previous), manifest['previous_revision']['profile_content_sha256'])
        self.assertEqual(previous['tree'], self.spec()['tree'])
        self.assertIs(catalog.build_catalog(previous)['source']['verified'], False)

    def test_xsd_byte_drift_is_detected(self):
        original = Path.read_bytes
        def read(path):
            value = original(path)
            return value + b'changed' if path.name == 'IE515.xsd' else value
        with patch.object(Path, 'read_bytes', read):
            self.assertIs(catalog.build_catalog(self.spec())['source']['verified'], False)

    def test_history_byte_drift_is_detected(self):
        original = Path.read_bytes
        def read(path):
            value = original(path)
            if path.parent.name == 'history':
                value = value + b' '
            return value
        with patch.object(Path, 'read_bytes', read):
            self.assertIs(catalog.build_catalog(self.spec())['source']['verified'], False)


if __name__ == '__main__':
    unittest.main()
