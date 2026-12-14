"""A public transient marker never conflates malformed/native/config failures."""
import subprocess
from unittest import TestCase
from unittest.mock import patch
from app.domain.drafts import text_extract


class WorkerTimeoutCodeTests(TestCase):
    def test_only_actual_timeout_can_authorize_a_bounded_retry(self):
        for failure, expected in [(subprocess.TimeoutExpired('private command', 60), 'document_worker_timeout'),
                                  (OSError('private path'), None), (ValueError('private data'), None)]:
            with self.subTest(kind=type(failure).__name__), patch.object(text_extract.subprocess, 'run', side_effect=failure):
                result = text_extract.extract_clean_document(b'synthetic', 'source.pdf', 'application/pdf')
                self.assertEqual(result.get('failure_code'), expected)
                self.assertEqual(result['text'], '')
                self.assertNotIn('private', str(result))
