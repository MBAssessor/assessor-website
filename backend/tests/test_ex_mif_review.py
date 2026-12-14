import unittest
from app.schemas.paper_data import MifRow
from app.services.ex_mif import validate_mif

def row(amount='0.00',state=None,basis=None):
    result={'code':'01EK','amount':amount,'currency':'EUR','rate':'1'}
    if state is not None:result['review_state']=state
    if basis is not None:result['review_basis']=basis
    return result
class MifReviewTests(unittest.TestCase):
    def test_legacy_preserved_without_automatic_review(self):
        self.assertNotIn('review_state',MifRow.model_validate(row()).model_dump(exclude_unset=True))
    def test_explicit_zero_allowed(self):
        self.assertEqual(MifRow.model_validate(row(state='confirmed_zero',basis='Patvirtintas nulis')).review_state,'confirmed_zero')
    def test_known_amount_allowed(self):
        self.assertEqual(MifRow.model_validate(row('123.45','known','Sąskaita už transportą')).amount,'123.45')
    def test_zero_cannot_be_known_positive(self):
        with self.assertRaises(ValueError):MifRow.model_validate(row(state='known',basis='Tikras šaltinis'))
    def test_positive_cannot_be_confirmed_zero(self):
        with self.assertRaises(ValueError):MifRow.model_validate(row('1.00','confirmed_zero','Tikras šaltinis'))
    def test_review_requires_basis(self):
        with self.assertRaises(ValueError):MifRow.model_validate(row(state='confirmed_zero'))
    def test_control_characters_rejected(self):
        with self.assertRaises(ValueError):MifRow.model_validate(row(state='confirmed_zero',basis='Dokumentas\nkitur'))
    def test_no_mif_does_not_invent_zero(self):
        self.assertEqual(validate_mif('ex-ie515-3.10',{'tag':'Declaration','children':[]}),[])
if __name__=='__main__':unittest.main()
