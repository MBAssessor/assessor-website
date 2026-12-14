"""Source-bound 34b candidate from current confirmed veterinary production sites.

This deliberately supports only an explicit Vilnius district production address.
Exporter/issuer addresses, cities without a district, and old case decisions are
not production evidence. Proposals do not establish customs acceptance or origin.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import re,sqlite3
from app.domain.document_register.layout_tables import validate_layout
from app.services.customs_code_validation import BASE

VERSION='veterinary_production_district_v1'
MIN_CONFIDENCE=85
ROLE=re.compile(r'(?i)\b(slaughterhouse|cutting\s+plant)\b')
DISTRICT=re.compile(r'(?i)\bVilniaus\s+r\s*\.\s*sav\s*\.?')

def reference():
    file=BASE/'imdas-20260925.sqlite';day=date.today().isoformat()
    if not file.is_file():return None
    try:
        with sqlite3.connect(file.as_uri()+'?mode=ro',uri=True) as db:
            labels={r[0] for r in db.execute("SELECT label FROM entries WHERE list_id='7LT' AND code='V' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",(day,day))}
    except (OSError,sqlite3.Error):return None
    if len(labels)!=1 or not re.fullmatch(r'Vilniaus\s+apskritis',next(iter(labels)),re.I):return None
    return {'list_id':'7LT','code':'V','label':next(iter(labels)),'on':day,'sha256':sha256(file.read_bytes()).hexdigest()}

def _observations(review,parsed,row,source):
    found=[];text=review['text']
    for page in review['pages']:
        if not row['page_start']<=page['page']<=row['page_end']:continue
        body=text[page['start']:page['end']]
        # Section 3.1 is production establishments; sender/issuer text is outside.
        start=re.search(r'(?m)^\s*3\.1\.',body)
        if not start:continue
        end=re.search(r'(?m)^\s*(?:3\.2\.|4\.)',body[start.end():])
        stop=start.end()+end.start() if end else len(body)
        section=body[start.start():stop]
        roles=list(ROLE.finditer(section))
        for index,role in enumerate(roles):
            next_role=roles[index+1].start() if index+1<len(roles) else len(section)
            block=section[role.end():next_role][:500]
            # Last production block stops at the distinct cold-store role.
            block=re.split(r'(?i)\bcold\s+store\b',block)[0]
            district=DISTRICT.search(block)
            if not district or not re.search(r'(?i)\b(?:Lietuva|Lithuania)\b',block):
                return [],'production_district_missing_or_conflicting'
            a=page['start']+start.start()+role.end()+district.start();b=a+len(district.group())
            header_a=page['start']+start.start()+role.start();header_b=header_a+len(role.group())
            words=parsed['words_by_page'].get(page['page'],[])
            dw=[w for w in words if w['start']<b and w['end']>a]
            hw=[w for w in words if w['start']<header_b and w['end']>header_a]
            if not dw or not hw or min(w['confidence'] for w in dw+hw)<MIN_CONFIDENCE:
                return [],'production_district_ocr_requires_review'
            found.append({'document_id':row['document_id'],'logical_document_id':row['logical_id'],
                'document_kind':row['document_kind'],'document_number':row.get('document_number'),
                'source_sha256':source['sha256'],'page':page['page'],'role':'veterinary_3_1_'+re.sub(r'\s+','_',role.group().lower()),
                'start':a,'end':b,'quote':text[a:b],'confidence':min(w['confidence'] for w in dw+hw),
                'words':deepcopy(dw),'role_words':deepcopy(hw),'method':VERSION})
    return found,None

def candidates(registry,source,selected_lines,ocr,layouts,ref,origin):
    result={'status':'todo','fields':[],'sources':[],'todo':[],'ready_for_submission':False,'automatic_save':False}
    def todo(reason):return {**result,'todo':[reason]}
    if origin!='LT':return todo('production_region_selected_LT_origin_required')
    if (not ref or ref.get('list_id')!='7LT' or ref.get('code')!='V'
            or not re.fullmatch(r'Vilniaus\s+apskritis',ref.get('label',''),re.I)
            or ref.get('on')!=date.today().isoformat()):
        return todo('production_region_dated_7LT_unavailable')
    if (not registry.get('source_current') or not (registry.get('applied') or {}).get('current')
            or not selected_lines or len({l.get('logical_document_id') for l in selected_lines})!=1):
        return todo('production_region_current_applied_scope_required')
    applied=set(registry['applied']['logical_ids'])
    selected={l.get('logical_document_id') for l in selected_lines}
    invoices=[r for r in registry.get('documents',[]) if r['logical_id'] in selected and r.get('document_kind')=='invoice' and r.get('confirmed') and r['logical_id'] in applied]
    if len(invoices)!=1:return todo('production_region_selected_confirmed_invoice_required')
    vets=[r for r in registry.get('documents',[]) if r.get('document_kind')=='veterinary_certificate']
    if not vets:return todo('production_region_veterinary_production_source_missing')
    found=[]
    for row in vets:
        if not row.get('confirmed') or row['logical_id'] not in applied:return todo('production_region_veterinary_source_unconfirmed')
        file=next((f for f in source.get('files',[]) if f['document_id']==row['document_id'] and f.get('state')=='available'),None)
        review=ocr.get(row['document_id']);layout=layouts.get(row['document_id'])
        if not file or not review or not review.get('complete') or not layout:return todo('production_region_verified_layout_required')
        try:parsed=validate_layout(review,layout,source_sha256=file['sha256'])
        except (ValueError,OSError):return todo('production_region_verified_layout_required')
        observations,error=_observations(review,parsed,row,file)
        if error:return todo(error)
        if not observations:return todo('production_region_production_roles_missing')
        found.extend(observations)
    return {**result,'status':'proposed','fields':[{'field':'origin_region','value':ref['code'],
        'path':'Declaration/GoodsShipment/GoodsItem/regionOfDispatch','source':deepcopy(found[0])}],
        'sources':found,'reference':deepcopy(ref),'territory_binding':'explicit_vilniaus_district_to_Vilniaus_apskritis',
        'notice':'Regiono pasiūlymas iš veterinarinio dokumento gamybos vietos, ne eksportuotojo adreso. Kilmės šalies šis pasiūlymas nenustato.'}

def apply_to_proposal(proposal,report):
    from app.domain.preparation.declaration_proposal import _set_leaf
    from app.services.customs_forms import profile,inspect
    result=deepcopy(proposal);result['production_region']=deepcopy(report)
    if report.get('status')!='proposed':return result
    if proposal.get('profile_id')!='ex-ie515-3.10':
        result['production_region'].update(status='todo',fields=[],todo=['production_region_profile_unsupported'])
        return result
    ships=[n for n in result['declaration']['children'] if n['tag']=='GoodsShipment']
    items=[n for s in ships for n in s['children'] if n['tag']=='GoodsItem']
    def blocked(reason):
        result['production_region'].update(status='todo',fields=[],todo=[reason]);return result
    if len(ships)!=1 or len(items)!=1:return blocked('production_region_single_item_scope_required')
    values=lambda tag:[n.get('text','') for n in items[0]['children'] if n['tag']==tag]
    if values('countryOfOrigin')!=['LT']:return blocked('production_region_selected_LT_origin_required')
    existing=values('regionOfDispatch');value=report['fields'][0]['value']
    if len(existing)>1 or existing and existing[0] not in ('',value):return blocked('production_region_existing_value_conflict')
    if existing==[value]:return result
    spec=profile(proposal['profile_id'])
    _set_leaf(result['declaration'],spec['tree'],('GoodsShipment','GoodsItem','regionOfDispatch'),value)
    result['inspection']=inspect(proposal['profile_id'],result['declaration'])
    return result

def augment_proposal(db,draft,docs,client,registry,source,proposal,selected_lines=None):
    from app.domain.document_register import preview
    from app.domain.document_register.reconciliation_jobs import load_current_layouts
    from app.domain.document_register.reconciliation_layout import cached_layout
    ocr={};layouts={};cached=None
    for row in registry.get('documents',[]):
        if row.get('document_kind')!='veterinary_certificate':continue
        doc=next((d for d in docs if d.id==row['document_id']),None)
        if doc is None:continue
        try:
            review,job=preview._source(db,draft,doc,client,lock=False);ocr[doc.id]=review
            layout=(job.extraction or {}).get('layout_v1')
            if layout is None:
                if cached is None:cached=load_current_layouts(db,draft,docs,client)
                layout=cached.get(doc.id)
            if layout is None:layout=cached_layout(doc.sha256,review['text'])
            if layout is not None:layouts[doc.id]=layout
        except (ValueError,OSError):continue
    ships=[n for n in proposal['declaration']['children'] if n['tag']=='GoodsShipment']
    items=[n for s in ships for n in s['children'] if n['tag']=='GoodsItem']
    countries=[n.get('text','') for i in items for n in i['children'] if n['tag']=='countryOfOrigin']
    report=candidates(registry,source,selected_lines,ocr,layouts,reference(),countries[0] if len(countries)==1 else None)
    report['binding']={'source_fingerprint':source['source_fingerprint'],'registry_revision':registry['revision']}
    return apply_to_proposal(proposal,report)
