"""Source-bound INV parties for EX; no registry creation or guessed identities."""
from copy import deepcopy
from statistics import median
import re,unicodedata,json
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from fastapi import HTTPException
from app.domain.document_register.layout_tables import validate_layout
from app.domain.document_register.issuer_candidates import _oriented,_lines,_text
from app.domain.document_register import preview
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import profile,inspect
from app.services import exporter_archive
from app.schemas.party_registry import validate_snapshot

VERSION='invoice_parties_v1'
FIELD_PATHS={
 'exporter_eori':('Exporter','identificationNumber'),
 'consignee_name':('GoodsShipment','Consignment','Consignee','name'),
 'consignee_street':('GoodsShipment','Consignment','Consignee','Address','streetAndNumber'),
 'consignee_city':('GoodsShipment','Consignment','Consignee','Address','city'),
 'consignee_country':('GoodsShipment','Consignment','Consignee','Address','country'),
}
LEGAL=re.compile(r'^(?:AB|UAB|MB)\s+\S|\b(?:LLC|LTD|LIMITED|INC|MCHJ)\.?$',re.I)
ADDRESS=re.compile(r'\b(?:st\.?|street|building|road|avenue|g\.|gatvė|ул\.)\b',re.I)
COUNTRIES={'lietuva':'LT','lithuania':'LT'}

def normalize(value):
 return ' '.join(re.sub('["“”„«».,]','',unicodedata.normalize('NFKC',value).casefold()).split())

def _field(value,words,anchor,document,role):
 if not words or any(w['confidence']<85 for w in [*words,*anchor]):return None
 if not value or len(value)>200 or any(unicodedata.category(c) in ('Cc','Cf','Cs') for c in value):return None
 keys=('text','page','start','end','left','top','width','height','confidence')
 return {'value':value,'confidence':min(w['confidence'] for w in [*words,*anchor]),
  'evidence':{'document_id':document['document_id'],'source_sha256':document['source_sha256'],
   'page':words[0]['page'],'role':role,'method':VERSION,
   'words':[{k:w[k] for k in keys} for w in words],
   'anchors':[{k:w[k] for k in keys} for w in anchor]}}

def extract(review,document,layout):
 checked=validate_layout(review,layout,source_sha256=document['source_sha256'])
 output={'version':VERSION,'document_id':document['document_id'],'source_sha256':document['source_sha256'],
         'seller':None,'consignee':None,'todo':[]}
 observations={'seller':[],'consignee':[]}
 if document.get('document_kind')!='invoice':return output
 for page in range(document['page_start'],document['page_end']+1):
  size=checked['page_sizes'].get(page)
  if not size or size['rotation_degrees']!=0:continue
  lines=_lines(_oriented(checked['words_by_page'][page],size,0))
  titles=[l for l in lines if re.match(r'^INVOICE\b',_text(l),re.I) and all(w['confidence']>=85 for w in l)]
  if not titles:continue
  labels=[l for l in lines if _text(l).strip().rstrip(':').casefold() in {'seller','consignee','payer','buyer'}]
  for role in ('seller','consignee'):
   anchors=[l for l in labels if _text(l).strip().rstrip(':').casefold()==role]
   if not anchors:continue
   if len(anchors)!=1:
    observations[role].append({'fields':{},'todo':['invoice_party_role_ambiguous']});continue
   anchor=anchors[0];x=min(w['x'] for w in anchor);y=min(w['y'] for w in anchor);h=median(w['dy'] for w in anchor)
   right=min([min(w['x'] for w in l)-2*h for l in labels if abs(min(w['y'] for w in l)-y)<2*h and min(w['x'] for w in l)>x+3*h] or [size['width']])
   bottom=min([min(w['y'] for w in l) for l in labels+titles if min(w['y'] for w in l)>y+2*h and x-2*h<=min(w['x'] for w in l)<right] or [y+18*h])
   body=[l for l in lines if y+h<=min(w['y'] for w in l)<bottom and x-2*h<=min(w['x'] for w in l) and max(w['x']+w['dx'] for w in l)<=right]
   names=[l for l in body if min(w['y'] for w in l)<=y+4*h and LEGAL.search(_text(l))]
   fields={}
   if len(names)==1:
    name=names[0];fields['name']=_field(_text(name),name,anchor,document,role)
    following=[l for l in body if min(w['y'] for w in l)>min(w['y'] for w in name)+h*.6]
    streets=[l for l in following if ADDRESS.search(_text(l)) and re.search(r'\d',_text(l))]
    if streets:
     street=list(streets[0]);original_street_bottom=max(w['y']+w['dy'] for w in street)
     tail=sorted([l for l in following if min(w['y'] for w in l)>=original_street_bottom],key=lambda l:min(w['y'] for w in l))
     unsupported_wrap=False
     if role=='consignee':
      for l in tail:
       gap=min(w['y'] for w in l)-max(w['y']+w['dy'] for w in street)
       if gap>2*h:break
       if re.match(r'^(?:apartment|apt\.?|suite|unit|floor|building|house|room)\b',_text(l),re.I):street.extend(l)
       else:
        # An unrecognised mixed address continuation cannot be silently dropped.
        country_start=re.match(r'^[A-Z]{2}(?:\s|$)',_text(l))
        unsupported_wrap=bool(re.search(r'\d',_text(l)) and not country_start)
        break
     if not unsupported_wrap:fields['street']=_field(_text(street),street,anchor,document,role)
     street_bottom=max(w['y']+w['dy'] for w in street)
     cities=[l for l in following if street_bottom<=min(w['y'] for w in l)<=street_bottom+2*h and re.fullmatch(r'[A-Za-zÀ-ž][A-Za-zÀ-ž .-]{2,99}',_text(l))]
     if len(cities)==1:fields['city']=_field(_text(cities[0]),cities[0],anchor,document,role)
    country_words=[w for l in following for w in l if w['text'].strip(',').casefold() in COUNTRIES]
    if role=='consignee' and streets:
     country_words += [w for l in following for w in l if min(v['y'] for v in l)>max(v['y'] for v in streets[0]) and re.fullmatch('[A-Z]{2}',w['text'])]
    countries={COUNTRIES.get(w['text'].strip(',').casefold(),w['text']):w for w in country_words}
    if len(countries)==1:
     code,w=next(iter(countries.items()));fields['country']=_field(code,[w],anchor,document,role)
    for l in following:
     if re.match(r'^(?:Enterprise|Company)\s+code\b',_text(l),re.I):
      numbers=[w for w in l if re.fullmatch(r'[0-9]{6,15},?',w['text'])]
      if len(numbers)==1:fields['company_code']=_field(numbers[0]['text'].rstrip(','),numbers,anchor,document,role)
   observations[role].append({'fields':{k:v for k,v in fields.items() if v},'todo':[]})
 for role,items in observations.items():
  if not items:continue
  merged={};conflict=False
  if any(not item['fields'].get('name') for item in items):conflict=True
  for item in items:
   for key,field in item['fields'].items():
    if key in merged and normalize(merged[key]['value'])!=normalize(field['value']):conflict=True
    else:merged.setdefault(key,field)
  output[role]={'fields':{} if conflict else merged,
                'todo':['invoice_party_role_ambiguous'] if conflict else [],
                'corroborating_observations':items}
 return output

def resolve_exporter(db,client,actor,observation):
 fields=(observation or {}).get('fields',{})
 if not fields.get('name') or not fields.get('country'):return {'state':'todo','reason':'invoice_seller_identity_incomplete'}
 country=fields['country']['value'];name=normalize(fields['name']['value'])
 if db.new or db.dirty or db.deleted:return {'state':'todo','reason':'invoice_registry_session_dirty'}
 try:
  with db.begin_nested():
   rows=db.execute(text("SELECT * FROM declaration_parties WHERE client_id=:cid AND active=1 AND registry_kind IN ('lt','foreign') LIMIT 5001"),{'cid':client}).mappings().all()
 except SQLAlchemyError:return {'state':'todo','reason':'invoice_exporter_registry_unavailable'}
 if len(rows)>5000:return {'state':'todo','reason':'invoice_exporter_registry_limit'}
 matches=[]
 for raw in rows:
  row=dict(raw)
  if normalize(row['name'])!=name or row['country']!=country or row['role'] not in ('sender','both'):continue
  try:details=exporter_archive.archive_document_details(row)
  except HTTPException:return {'state':'todo','reason':'invoice_exporter_registry_invalid'}
  company=fields.get('company_code',{}).get('value')
  if company and details.get('company_code') and details['company_code']!=company:continue
  matches.append(row)
 if len(matches)!=1:return {'state':'todo','reason':'invoice_exporter_registry_not_unique','matches':len(matches)}
 row=matches[0]
 if not re.fullmatch(r'[A-Z]{2}[A-Z0-9]{1,15}',row['eori'] or ''):return {'state':'todo','reason':'invoice_exporter_eori_unavailable'}
 try:check=exporter_archive.response(db,client,actor,row['id'])
 except HTTPException:return {'state':'todo','reason':'invoice_exporter_archive_invalid'}
 if not check['confirmed']:return {'state':'todo','reason':'invoice_exporter_archive_unconfirmed','blockers':check['blockers']}
 snapshot=validate_snapshot('Exporter',{**{k:row[k] for k in ('id','version','registry_kind','name','eori','country','city','street','postcode')},'details':exporter_archive.archive_document_details(row)})
 return {'state':'matched','party_snapshot':snapshot,'party_sha256':check['party_sha256'],
         'contract_sha256':check['contract_sha256'],'archive_revision':check['revision']}

def selected_invoice(registry,source,lines):
 selected={r['logical_document_id'] for r in lines}
 if len(selected)!=1 or not registry.get('source_current') or not (registry.get('applied') or {}).get('current'):return None
 rows=[r for r in registry['documents'] if r['logical_id'] in selected and r['document_kind']=='invoice' and r['confirmed'] and r['logical_id'] in registry['applied']['logical_ids']]
 if len(rows)!=1:return None
 row=rows[0]
 return row if any(f['document_id']==row['document_id'] and f['state']=='available' for f in source['files']) else None

def _node(tree,path):
 for tag in path:
  nodes=[n for n in tree.get('children',[]) if n['tag']==tag]
  if len(nodes)>1:raise ValueError('invoice_party_target_ambiguous')
  tree=nodes[0] if nodes else {}
 return tree

def apply_to_proposal(proposal,report):
 output=deepcopy(proposal);output['invoice_parties']=deepcopy(report);report=output['invoice_parties'];report['fields']=[]
 spec=profile('ex-ie515-3.10');tree=output['declaration']
 def apply_group(values,snapshot=None):
  trial=deepcopy(tree)
  for key,value,source in values:
   path=FIELD_PATHS[key];old=_node(tree,path).get('text','')
   if old not in ('',value):raise ValueError('invoice_party_existing_value_conflict')
   _set_leaf(trial,spec['tree'],path,value)
  if snapshot is not None:
   old=_node(tree,('Exporter',))
   if old.get('registry_snapshot') not in (None,snapshot):raise ValueError('invoice_exporter_snapshot_conflict')
   if any(n.get('text') or any(c.get('text') for c in n.get('children',[])) for n in old.get('children',[]) if n['tag']!='identificationNumber'):raise ValueError('invoice_exporter_existing_details_require_review')
   _node(trial,('Exporter',))['registry_snapshot']=deepcopy(snapshot)
  # Validate actual XML target facets/codes. Unrelated missing fields (including
  # an unknown postcode) stay TODO; never truncate or discard a sourced value.
  target_paths={'Declaration/'+'/'.join(FIELD_PATHS[key]) for key,_,_ in values}
  root_path='Declaration/Exporter' if snapshot is not None else 'Declaration/GoodsShipment/Consignment/Consignee'
  normalize_path=lambda path:re.sub(r'\[[0-9]+\]','',path)
  for issue in inspect('ex-ie515-3.10',trial).get('issues',[]):
   path=normalize_path(issue.get('path',''))
   if path in target_paths or path==root_path:raise ValueError('invoice_party_target_invalid')
  tree.clear();tree.update(trial)
  report['fields'].extend({'field':key,'path':'Declaration/'+'/'.join(FIELD_PATHS[key]),'value':value,'source':deepcopy(source)} for key,value,source in values)
 exporter=report.get('exporter') or {}
 if exporter.get('state')=='matched':
  try:apply_group([('exporter_eori',exporter['party_snapshot']['eori'],{'invoice':report['observation']['seller'],'registry':exporter})],exporter['party_snapshot'])
  except ValueError as exc:exporter.update(state='conflict',reason=str(exc))
 consignee=(report.get('observation') or {}).get('consignee') or {};fields=consignee.get('fields',{})
 if all(k in fields for k in ('name','street','city','country')):
  try:apply_group([('consignee_'+k,fields[k]['value'],fields[k]['evidence']) for k in ('name','street','city','country')])
  except ValueError as exc:consignee.update(state='conflict',reason=str(exc))
 else:consignee['state']='todo';consignee['reason']='invoice_consignee_address_incomplete'
 output['inspection']=inspect('ex-ie515-3.10',tree)
 return output

def augment_proposal(db,draft,docs,client,actor,registry,source,lines,proposal):
 report={'version':VERSION,'state':'todo','observation':None,'exporter':None,'fields':[],
         'ready_for_submission':False,'automatic_save':False,'reason':'invoice_party_scope_unavailable'}
 if proposal.get('profile_id')!='ex-ie515-3.10':return proposal
 row=selected_invoice(registry,source,lines)
 if row is None:return apply_to_proposal(proposal,report)
 doc=next((d for d in docs if d.id==row['document_id']),None)
 if doc is None:return apply_to_proposal(proposal,report)
 review,job=preview._source(db,draft,doc,client)
 from app.domain.document_register.reconciliation_jobs import load_current_layouts
 from app.domain.document_register.reconciliation_layout import cached_layout
 layout=(job.extraction or {}).get('layout_v1') or load_current_layouts(db,draft,docs,client).get(doc.id) or cached_layout(doc.sha256,review['text'])
 if layout is None:return apply_to_proposal(proposal,report)
 core={'document_kind':'invoice','document_id':doc.id,'source_sha256':doc.sha256,'page_start':row['page_start'],'page_end':row['page_end']}
 observation=extract(review,core,layout)
 from app.domain.document_register.shipment_countries import reference
 ref=reference()
 if not ref:return apply_to_proposal(proposal,{**report,'reason':'invoice_party_country_reference_unavailable'})
 for role in ('seller','consignee'):
  f=(observation.get(role) or {}).get('fields',{})
  if f.get('country',{}).get('value') not in ref['aliases']:f.pop('country',None)
 exporter_archive.lock(db,client)
 exporter=resolve_exporter(db,client,actor,observation['seller'])
 report.update(state='observed',reason='invoice_roles_from_current_selected_source',observation=observation,exporter=exporter,
               binding={'source_fingerprint':source['source_fingerprint'],'registry_revision':registry['revision'],'invoice_logical_document_id':row['logical_id']},
               country_reference={k:ref[k] for k in ('on','list_id','sha256')})
 return apply_to_proposal(proposal,report)
