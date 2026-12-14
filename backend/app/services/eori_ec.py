"""EC DDS2 EORI SOAP adapter. No declaration mutation or inferred EORI/MPR status."""
import base64,hashlib,re
from datetime import datetime,timezone
import urllib.request
import xml.etree.ElementTree as ET

ENDPOINT='https://ec.europa.eu/taxation_customs/dds2/eos/validation/services/validation'
WSDL=ENDPOINT+'?wsdl'
WEB='https://ec.europa.eu/taxation_customs/dds2/eos/eori_validation.jsp?Lang=lt'
NS='http://eori.ws.eos.dds.s/'
SOAP='http://schemas.xmlsoap.org/soap/envelope/'
MAX_RESPONSE=131072
class EoriUnavailable(Exception):pass

def numbers(values):
 if not isinstance(values,list) or not 1<=len(values)<=10:raise ValueError('Vienoje užklausoje leidžiama nuo 1 iki 10 numerių.')
 if any(not isinstance(v,str) or not re.fullmatch(r'[A-Z]{2}[!-~]{1,15}',v) or v=='LT999999999999999' for v in values):
  raise ValueError('Reikia tikslaus EORI numerio. Fizinio asmens pakaitinis žymuo netikrinamas kaip EORI.')
 return list(dict.fromkeys(values))

def envelope(values):
 values=numbers(values);root=ET.Element('{'+SOAP+'}Envelope');body=ET.SubElement(root,'{'+SOAP+'}Body');call=ET.SubElement(body,'{'+NS+'}validateEORI')
 for v in values:ET.SubElement(call,'{'+NS+'}eori').text=v
 return ET.tostring(root,encoding='utf-8',xml_declaration=True)

class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):raise EoriUnavailable('redirect_rejected')

def transport(payload):
 # Fixed HTTPS destination, default certificate validation, bounded bytes and timeout.
 request=urllib.request.Request(ENDPOINT,data=payload,method='POST',headers={'Content-Type':'text/xml; charset=utf-8','SOAPAction':'""','User-Agent':'Web-Assessor-EORI/1.0'})
 try:
  with urllib.request.build_opener(NoRedirect()).open(request,timeout=10) as response:
   if response.status!=200:raise EoriUnavailable('http_status')
   raw=response.read(MAX_RESPONSE+1)
  if len(raw)>MAX_RESPONSE:raise EoriUnavailable('response_too_large')
  return raw
 except (OSError,ValueError) as exc:raise EoriUnavailable('transport_unavailable') from exc

def parse_response(raw,expected):
 expected=numbers(expected)
 try:
  if not isinstance(raw,bytes) or len(raw)>MAX_RESPONSE:raise ValueError('response_size')
  source=raw.decode('utf-8')
  if '\x00' in source or re.search(r'<!\s*(DOCTYPE|ENTITY)',source,re.I):raise ValueError('unsafe_xml')
  root=ET.fromstring(source)
  if root.tag!='{'+SOAP+'}Envelope':raise ValueError('envelope')
  bodies=root.findall('{'+SOAP+'}Body')
  if len(bodies)!=1 or len(bodies[0])!=1 or bodies[0][0].tag!='{'+NS+'}validateEORIResponse':raise ValueError('response_operation')
  response=bodies[0][0]
  def one(parent,tag,required=True):
   found=parent.findall(tag)
   if len(found)>1 or required and len(found)!=1 or found and len(found[0]):raise ValueError('ambiguous_field')
   v=found[0].text or '' if found else ''
   if required and not v.strip():raise ValueError('empty_field')
   return v
  returns=response.findall('return')
  if len(returns)!=1:raise ValueError('return')
  result=returns[0];day=one(result,'requestDate')
  if one(result,'errorDescription',False).strip():raise ValueError('upstream_error')
  items=[]
  for r in result.findall('result'):
   eori=one(r,'eori');code=one(r,'status');description=one(r,'statusDescr')
   if eori not in expected or not re.fullmatch(r'-?[0-9]+',code) or one(r,'errorReason',False).strip():raise ValueError('unbound_or_error_result')
   # WSDL defines status as int without a normative enum. Preserve the official
   # code/text; do not invent numeric validity mapping or promote R645/MPR.
   items.append({'eori':eori,'provider_status_code':int(code),'provider_status_description':description,
                 'published_details':{k:one(r,k,False) for k in ('name','address','street','postalCode','city','country')}})
  if len(items)!=len(expected) or len({r['eori'] for r in items})!=len(expected):raise ValueError('partial_or_duplicate_response')
  return {'state':'official_response_received','provider_request_date':day,'results':sorted(items,key=lambda r:expected.index(r['eori'])),'source_url':ENDPOINT,'retrieved_at':datetime.now(timezone.utc).isoformat(),'response_sha256':hashlib.sha256(raw).hexdigest(),'response_base64':base64.b64encode(raw).decode(),'automatic_registry_status':False,'ready_for_submission':False}
 except (ValueError,ET.ParseError,UnicodeError) as exc:raise EoriUnavailable('unusable_response') from exc

def check(values):
 values=numbers(values)
 return parse_response(transport(envelope(values)),values)
