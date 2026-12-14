"""Laptop-only old BAP upload path; excluded from the active Linux release suite."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.domain.bap import one_xml
from tests.test_exporter_archive_gate_paths import assert_blocked


class LocalLegacyBapGate(unittest.TestCase):
    def test_old_confirmation_reservation_and_new_signing_are_blocked(self):
        target = object.__new__(one_xml.ManualIntent)
        target.bap = MagicMock(return_value=SimpleNamespace(generation_meta_json={
            'test_login_challenge': {'submission_id': 1, 'purpose': 'one_xml_submit'}}))
        target.locked = MagicMock(side_effect=AssertionError('must not reach claim/write'))
        with patch.object(one_xml, 'enabled'):
            assert_blocked(self, lambda: target.prepare_submit(None, b'not-read'))
            assert_blocked(self, lambda: target.claim_confirmation(b'not-read', 'challenge', 'hash'))
            assert_blocked(self, lambda: target._checkpoint('reserve_before_submit', {}, b'not-read'))
        target.purpose = 'one_xml_read'
        target.read_only = MagicMock(return_value={'historical': True})
        self.assertEqual(target._consume(None, None, None, None), {'historical': True})
        target.locked.assert_not_called()


if __name__ == '__main__':
    unittest.main()
