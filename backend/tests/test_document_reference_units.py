"""Private SQLite reference fixtures only; never production PostgreSQL."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.domain.document_register import reference_units


class ReferenceUnitTests(unittest.TestCase):
    def setUp(self):
        temp_root = Path(__file__).resolve().parents[2] / '.local'
        temp_root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='wa-unit-reference-', dir=temp_root)
        self.path = Path(self.temp.name) / 'reference.sqlite'
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript('CREATE TABLE lists(id TEXT PRIMARY KEY,kind TEXT,count INTEGER);'
                             'CREATE TABLE entries(list_id TEXT,code TEXT,valid_from TEXT,valid_to TEXT,attributes TEXT);')
            db.execute('INSERT INTO lists VALUES(?,?,?)', ('46LT', 'Correlation', 1))
            db.execute('INSERT INTO lists VALUES(?,?,?)', ('24CMP', 'SimpleItem', 2))
            self.insert(db, '46LT', '0101210000/NAR', {'code1': '0101210000', 'code2': 'NAR', 'code6': '1'})
            self.insert(db, '24CMP', 'NAR', {'code': 'NAR'})
            self.insert(db, '24CMP', 'KGM', {'code': 'KGM'})
            db.commit()
        self.patcher = patch.object(reference_units, 'SNAPSHOT', self.path)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    @staticmethod
    def insert(db, name, code, attributes, start='2026-01-01', end='2026-12-31'):
        db.execute('INSERT INTO entries VALUES(?,?,?,?,?)',
                    (name, code, start, end, json.dumps(attributes)))

    def lookup(self, code='01012100', **kwargs):
        return reference_units.lookup_requirements([{'line_id': 'line-1', 'hs_code': code}],
                                                    on=kwargs.pop('on', '2026-10-28'), **kwargs)['line-1']

    def change(self, sql, args=()):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(sql, args); db.commit()

    def test_dated_association_not_requiredness_and_no_file_writes(self):
        before = self.path.read_bytes()
        result = self.lookup()
        self.assertEqual(result, {'state': 'optional', 'code': '0101210000', 'date': '2026-10-28',
                                   'unit': 'NAR', 'source': hashlib.sha256(before).hexdigest()})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.lookup(code='02071410')['state'], 'prohibited')
        self.assertEqual(self.lookup(code='01012100', on='2026-01-01')['unit'], 'NAR')
        self.assertEqual(self.lookup(code='01012100', on='2026-12-31')['unit'], 'NAR')
        self.assertEqual(self.lookup(code='01012100', on='2027-01-01')['state'], 'unknown')

    def test_conditional_country_never_guessed(self):
        attrs = {'code1': '0101210000', 'code2': 'NAR', 'code6': '1', 'code4': 'UZ'}
        self.change('UPDATE entries SET attributes=? WHERE list_id=?', (json.dumps(attrs), '46LT'))
        self.assertEqual(self.lookup()['state'], 'unknown')
        self.assertEqual(self.lookup(destination='UZ')['unit'], 'NAR')
        self.assertEqual(self.lookup(destination='LT')['state'], 'prohibited')

    def test_multiple_units_or_unknown_unit_is_not_resolved_arbitrarily(self):
        with closing(sqlite3.connect(self.path)) as db:
            self.insert(db, '46LT', '0101210000/KGM', {'code1': '0101210000', 'code2': 'KGM', 'code6': '1'})
            db.execute("UPDATE lists SET count=2 WHERE id='46LT'"); db.commit()
        self.assertEqual(self.lookup()['state'], 'unknown')
        self.change("DELETE FROM entries WHERE list_id='24CMP' AND code='KGM'")
        self.change("UPDATE lists SET count=1 WHERE id='24CMP'")
        self.assertEqual(self.lookup()['state'], 'unknown')

    def test_missing_corrupt_or_incomplete_data_stays_unknown(self):
        for sql, args in [
            ("UPDATE lists SET count=2 WHERE id='46LT'", ()),
            ("UPDATE entries SET attributes=? WHERE list_id='46LT'", ('not-json',)),
            ("UPDATE entries SET attributes=? WHERE list_id='46LT'", ('{}',)),
            ("UPDATE entries SET valid_from='2026-13-01' WHERE list_id='46LT'", ()),
            ("UPDATE lists SET kind='Wrong' WHERE id='24CMP'", ())]:
            saved = self.path.read_bytes()
            self.change(sql, args)
            with self.subTest(sql=sql):
                self.assertEqual(self.lookup()['state'], 'unknown')
            self.path.write_bytes(saved)
        with patch.object(reference_units, 'SNAPSHOT', self.path.with_name('missing.sqlite')):
            result = self.lookup()
            self.assertEqual(result['state'], 'unknown')
            self.assertEqual(result['source'], 'unavailable')
            self.assertFalse(self.path.with_name('missing.sqlite').exists())

    def test_import_only_does_not_authorize_export_quantity(self):
        self.change("UPDATE entries SET attributes=? WHERE list_id='46LT'",
                    (json.dumps({'code1': '0101210000', 'code2': 'NAR', 'code6': '0'}),))
        # No active export table evidence, so no prohibited/optional claim.
        self.assertEqual(self.lookup()['state'], 'unknown')

    def test_same_code_on_different_invoice_lines_and_missing_code(self):
        result = reference_units.lookup_requirements([
            {'line_id': 'a', 'hs_code': '01012100', 'logical_document_id': 'invoice-a'},
            {'line_id': 'b', 'hs_code': '01012100', 'logical_document_id': 'invoice-b'},
            {'line_id': 'c', 'hs_code': None}, {'line_id': 'd', 'hs_code': '010121'}], on='2026-10-28')
        self.assertEqual(set(result), {'a', 'b'})
        self.assertEqual(result['a'], result['b'])

    def test_invalid_date_destination_and_duplicate_line_rejected(self):
        for kwargs in ({'on': '2026-02-30'}, {'on': '20261028'}, {'destination': True},
                       {'destination': 'unknown'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.lookup(**kwargs)
        with self.assertRaises(ValueError):
            reference_units.lookup_requirements([{'line_id': 'a'}, {'line_id': 'a'}], on='2026-10-28')


if __name__ == '__main__':
    unittest.main()
