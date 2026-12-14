"""Location-bound CMR country proposals, independent of exporter/origin country.

Only the caller's current byte-verified reviewed CMR is considered. Missing or
ambiguous evidence stays TODO. This adapter never saves a form or grants Apply.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import re,sqlite3,unicodedata
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import profile,inspect
from app.services.customs_code_validation import BASE

PATHS={'country_export':('GoodsShipment','countryOfExport'),
       'country_destination':('GoodsShipment','countryOfDestination')}
# Spelling aliases only; every code must also exist in the dated official list.
ALIASES={'LT':['Lietuva','Lithuania','Литва'],'UZ':['Uzbekistan','Uzbekistanas','Узбекистан']}
CYR=dict(zip('абвгдеёзийклмнопрстуфхыэ', ['a','b','v','g','d','e','yo','z','i','y','k','l','m','n','o','p','r','s','t','u','f','kh','y','e']))
CYR.update({'ж':'zh','ц':'ts','ч':'ch','ш':'sh','щ':'shch','ю':'yu','я':'ya','ь':'','ъ':''})

def fold(text):
    text=''.join(CYR.get(c,c) for c in text.casefold())
    return ''.join(c for c in unicodedata.normalize('NFKD',text) if not unicodedata.combining(c))

def reference():
    file=BASE/'imdas-20260925.sqlite'
    if not file.is_file():return None
    day=date.today().isoformat();aliases={}
    with sqlite3.connect(file.as_uri()+'?mode=ro',uri=True) as db:
        for code,label in db.execute("SELECT code,label FROM entries WHERE list_id='419COM' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",(day,day)):
            aliases.setdefault(code,set()).update([label,*ALIASES.get(code,[])])
    return {'on':day,'list_id':'419COM','sha256':sha256(file.read_bytes()).hexdigest(),'aliases':{k:sorted(v) for k,v in aliases.items()}}

def _countries(text,ref):
    text=fold(text);found=set()
    for code,names in ref['aliases'].items():
        if any(len(fold(name))>=4 and re.search(r'(?<!\w)'+re.escape(fold(name))+r'(?!\w)',text) for name in names):found.add(code)
    return found

def extract_locations(text,ref):
    # Original-text boundaries preserve the actual quote; folding is comparison only.
    lines=list(re.finditer(r'(?m)^.*$',text));starts={}
    for m in lines:
        line=fold(m.group())
        if re.match(r'\s*3\b',line) and any(w in line for w in ['iskrov','unload','delivery']):starts['unloading']=m.start()
        if re.match(r'\s*4\b',line) and any(w in line for w in ['pakrov','taking over','loading']):starts['loading']=m.start()
    if set(starts)!={'loading','unloading'} or starts['unloading']>=starts['loading']:return {},['country_location_sections_unreadable']
    unload=text[starts['unloading']:starts['loading']]
    rest=text[starts['loading']:]
    stop=re.search(r'(?im)^\s*(?:Pridedami\s+dokumentai|5\s|J\s+Documents|Documents\s+attached)',rest)
    load=rest[:stop.start()] if stop else rest[:700]
    fields={};todo=[]
    for key,block in [('country_export',load),('country_destination',unload)]:
        countries=_countries(block,ref);derivation='explicit_location_country';evidence=block
        if not countries and key=='country_destination':
            # A city/country pair must explicitly corroborate the unloading city.
            # Never use the recipient's country without this delivery-place link.
            city=None
            for line in unload.splitlines()[1:]:
                line=fold(line).strip()
                if not line or any(w in line for w in ['distribution','following','carrier','unloading','delivery','iskrov']):continue
                match=re.match(r'(?:(?:g|city|miestas)\s*[.:]\s*)?([a-z]{4,})\b',line)
                if match:city=match[1];break
            if city:
                prefix=text[:starts['unloading']]
                # Restrict corroboration to recipient block2, excluding sender block1.
                recipient=re.search(r'(?m)^\s*2\s',prefix)
                prefix=prefix[recipient.start():] if recipient else ''
                matching=[]
                for code,names in ref['aliases'].items():
                    for name in names:
                        for m in re.finditer(r'(?<!\w)'+re.escape(city)+r'\s*,\s*'+re.escape(fold(name))+r'(?!\w)',fold(prefix)):
                            countries.add(code);matching.append(prefix)
                if matching:derivation='explicit_city_country_pair_corroborates_unloading_city';evidence=unload+'\n'+prefix
        if len(countries)==1:
            fields[key]={'value':next(iter(countries)),'quote':evidence[:1500],'derivation':derivation}
        else:todo.append(key+('_conflicting_countries' if countries else '_source_country_missing'))
    return fields,todo

def candidates(road,ocr,ref):
    result={'status':'todo','fields':[],'todo':[],'ready_for_submission':False,'automatic_save':False}
    if road.get('status')!='proposed' or len(road.get('sources',[]))!=1:
        return {**result,'todo':['country_reviewed_transport_source_required']}
    citation=road['sources'][0];review=ocr.get(citation['document_id'])
    if not review or not review.get('complete') or not ref:return {**result,'todo':['country_current_source_or_reference_unavailable']}
    if citation['page_start']!=citation['page_end']:return {**result,'todo':['country_multi_page_CMR_requires_review']}
    pages=[p for p in review['pages'] if p['page']==citation['page_start'] and p.get('text_available')]
    if len(pages)!=1:return {**result,'todo':['country_page_evidence_missing']}
    page=pages[0];found,todo=extract_locations(review['text'][page['start']:page['end']],ref)
    fields=[{'field':key,'path':'Declaration/'+'/'.join(PATHS[key]),'value':v['value'],
             'source':{**deepcopy(citation),'page':page['page'],'quote':v['quote'],'derivation':v['derivation'],'reference_sha256':ref['sha256'],'reference_on':ref['on']}}
            for key,v in found.items()]
    return {**result,'status':'proposed' if fields else 'todo','fields':fields,'todo':todo,
            'notice':'Šalys iš CMR vietos laukų. Tai pasiūlymas esamai peržiūros grandinei; kilmė, vežėjo registracija ir muitinės priėmimas nenustatomi.'}

def apply_to_proposal(proposal,report):
    result=deepcopy(proposal);result['shipment_countries']=deepcopy(report)
    if report.get('status')!='proposed':return result
    tree=deepcopy(proposal['declaration']);spec=profile(proposal['profile_id'])
    for field in report['fields']:
        ship=[n for n in tree['children'] if n['tag']=='GoodsShipment']
        if len(ship)!=1:return {**result,'shipment_countries':{**report,'status':'todo','fields':[],'todo':['country_shipment_ambiguous']}}
        target=[n for n in ship[0]['children'] if n['tag']==PATHS[field['field']][-1]]
        item_values=[n for item in ship[0]['children'] if item['tag']=='GoodsItem' for n in item['children'] if n['tag']==PATHS[field['field']][-1] and n.get('text')]
        if len(target)>1 or item_values or target and target[0].get('text') not in ('',field['value']):
            result['shipment_countries'].update(status='todo',fields=[],todo=['country_existing_value_or_level_conflict']);return result
        _set_leaf(tree,spec['tree'],PATHS[field['field']],field['value'])
    check=inspect(proposal['profile_id'],tree)
    if any(c['status']=='prohibited' and any(re.sub(r'\[1\]','',c['path'])==f['path'] for f in report['fields']) for c in check.get('field_conditions',[])):
        result['shipment_countries'].update(status='todo',fields=[],todo=['country_prohibited_by_form_context']);return result
    result['declaration']=tree;result['inspection']=check
    return result
