"""Only the actual same-client source relation may link a new saved form."""
import unittest
from sqlalchemy import create_engine,text
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.api.v1.endpoints.record_templates import _preparation_order_id

class PreparationOrderLinkTests(unittest.TestCase):
 def setUp(self):
  self.engine=create_engine('sqlite://')
  self.db=Session(self.engine)
  for sql in ['CREATE TABLE orders(id INTEGER PRIMARY KEY,client_id INTEGER)',
              'CREATE TABLE order_drafts(id INTEGER PRIMARY KEY,order_id INTEGER)',
              'INSERT INTO orders VALUES(2,1),(3,9)',
              'INSERT INTO order_drafts VALUES(2,2),(3,3),(4,NULL),(5,99)']:
   self.db.execute(text(sql))
 def tearDown(self):self.db.close();self.engine.dispose()
 def test_same_client_actual_order(self):
  self.assertEqual(_preparation_order_id(self.db,1,{'draft_id':2}),2)
 def test_manual_form_does_not_infer_order(self):
  self.assertIsNone(_preparation_order_id(self.db,1,None))
 def test_draft_without_order_stays_unlinked(self):
  self.assertIsNone(_preparation_order_id(self.db,1,{'draft_id':4}))
 def test_changed_missing_or_cross_client_source_is_conflict(self):
  for did in [3,5,99]:
   with self.subTest(did=did),self.assertRaises(HTTPException) as caught:
    _preparation_order_id(self.db,1,{'draft_id':did})
   self.assertEqual(caught.exception.status_code,409)
  self.assertEqual(self.db.execute(text('SELECT count(*) FROM order_drafts')).scalar_one(),4)
