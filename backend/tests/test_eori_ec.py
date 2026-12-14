import unittest,base64
from unittest.mock import patch
from app.services import eori_ec as s
def xml(eoris=('LTSYNTHETIC1',),code='987',description='SYNTHETIC RESPONSE',details='',error=''):
 return (f'<s:Envelope xmlns:s="{s.SOAP}"><s:Body><m:validateEORIResponse xmlns:m="{s.NS}"><return><requestDate>2026-10-31</requestDate>{error}'+''.join(f'<result><eori>{e}</eori><status>{code}</status><statusDescr>{description}</statusDescr>{details}</result>' for e in eoris)+'</return></m:validateEORIResponse></s:Body></s:Envelope>').encode()

class AdapterTests(unittest.TestCase):
 def test_ten_allowed_eleven_rejected(self):
  self.assertEqual(len(s.numbers(['LTTEST'+str(i) for i in range(10)])),10)
  with self.assertRaises(ValueError):s.envelope(['LTTEST'+str(i) for i in range(11)])
 def test_duplicates_sent_once(self):self.assertEqual(s.numbers(['LTSYNTHETIC1']*10),['LTSYNTHETIC1'])
 def test_invalid_inputs_not_repaired(self):
  for v in ['', 'ltTEST',' LTTEST','LTTEST ','LTTEST\n','LT999999999999999','LT'+'A'*16]:
   with self.subTest(v=v),self.assertRaises(ValueError):s.numbers([v])
 def test_XML_escaped_and_official_namespace(self):
  b=s.envelope(['LT<&']);self.assertIn(b'&lt;&amp;',b);self.assertIn(s.NS.encode(),b)
 def test_raw_code_not_guessed_validity(self):
  r=s.parse_response(xml(),['LTSYNTHETIC1']);self.assertEqual(r['results'][0]['provider_status_code'],987);self.assertFalse(r['automatic_registry_status']);self.assertFalse(r['ready_for_submission'])
 def test_valid_response_need_not_publish_details(self):self.assertEqual(s.parse_response(xml(),['LTSYNTHETIC1'])['results'][0]['published_details']['name'],'')
 def test_receipt_preserves_exact_bytes(self):
  raw=xml();self.assertEqual(base64.b64decode(s.parse_response(raw,['LTSYNTHETIC1'])['response_base64']),raw)
 def test_wrong_EORI_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(xml(('LTOTHER',)),['LTSYNTHETIC1'])
 def test_duplicate_results_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(xml(('LTSYNTHETIC1','LTSYNTHETIC1')),['LTSYNTHETIC1'])
 def test_partial_batch_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(xml(),['LTSYNTHETIC1','LTOTHER'])
 def test_upstream_error_not_invalid_EORI(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(xml(error='<errorDescription>UNAVAILABLE</errorDescription>'),['LTSYNTHETIC1'])
 def test_item_error_not_invalid_EORI(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(xml(details='<errorReason>UNAVAILABLE</errorReason>'),['LTSYNTHETIC1'])
 def test_malformed_XML_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(b'<html>oops', ['LTSYNTHETIC1'])
 def test_DTD_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(b'<!DOCTYPE x [<!ENTITY y "oops">]>'+xml(),['LTSYNTHETIC1'])
 def test_utf16_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(xml().decode().encode('utf-16'),['LTSYNTHETIC1'])
 def test_oversize_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(b' '* (s.MAX_RESPONSE+1),['LTSYNTHETIC1'])
 def test_SOAP_fault_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(f'<s:Envelope xmlns:s="{s.SOAP}"><s:Body><s:Fault/></s:Body></s:Envelope>'.encode(),['LTSYNTHETIC1'])
 def test_duplicate_status_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.parse_response(xml(details='<status>0</status>'),['LTSYNTHETIC1'])
 def test_redirect_rejected(self):
  with self.assertRaises(s.EoriUnavailable):s.NoRedirect().redirect_request(None,None,None,None,None,None)
 def test_timeout_bounded_and_TLS_fixed_url(self):
  with patch('urllib.request.build_opener') as op:
   response=op.return_value.open.return_value.__enter__.return_value;response.status=200;response.read.return_value=xml()
   s.transport(b'test');call=op.return_value.open.call_args
   self.assertEqual(call.kwargs['timeout'],10);self.assertEqual(call.args[0].full_url,s.ENDPOINT)

