"""Dated code lookup: ambiguous, expired or absent evidence never defaults."""
import json,sqlite3,tempfile,unittest
from pathlib import Path
from app.domain.document_register.delivery_location import lookup_country,unique_country

class DeliveryLocationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.path=Path(self.tmp.name)/'reference.sqlite'
  with sqlite3.connect(self.path) as db:
   db.execute('CREATE TABLE entries (list_id TEXT,code TEXT,valid_from TEXT,valid_to TEXT,attributes TEXT)')
   db.execute('INSERT INTO entries VALUES (?,?,?,?,?)',('505COM','LT','','','{}'))
 def place(self,code,name,start='',end=''):
  with sqlite3.connect(self.path) as db:
   db.execute('INSERT INTO entries VALUES (?,?,?,?,?)',('484COM',code,start,end,json.dumps({'details':[{'code':'Name','value':name}]})))
 def lookup(self,value='Vilnius'):
  return lookup_country(value,snapshot=self.path,day='2026-11-03')
 def test_unique_dated_reference_preserves_evidence(self):
  self.place('LTVNO','Vilnius','2026-08-24');self.place('LTVNO','Vilnius','','2026-08-23')
  out=self.lookup();self.assertEqual(out['country'],'LT');self.assertEqual(out['unlocodes'],['LTVNO'])
  self.assertEqual(len(out['snapshot_sha256']),64)
 def test_no_fuzzy_or_country_default(self):
  self.place('LTVNO','Vilnius')
  for value in ('Vilni','Vilnius terminal','Unknown',' Vilnius',None):self.assertIsNone(self.lookup(value))
 def test_ambiguous_country_is_not_resolved(self):
  self.place('LTVNO','Vilnius');self.place('USABC','Vilnius');self.assertIsNone(self.lookup())
 def test_expired_future_missing_and_missing_country_are_not_resolved(self):
  self.place('LTVNO','Vilnius','','2026-11-02');self.place('LTVNO','Vilnius','2026-11-04')
  self.assertIsNone(self.lookup());self.place('LVABC','Vilnius');self.assertIsNone(self.lookup())
 def test_malformed_codes_do_not_authorize_country(self):
  for rows in ([],['ltvno'],[None],['11111'],['LTVNO','bad']):self.assertIsNone(unique_country(rows))

if __name__=='__main__':unittest.main()
