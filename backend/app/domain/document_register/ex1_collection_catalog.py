"""Instruction-driven EX collection catalogue; never a customs readiness grant.

Official structure/conditions, local collection policies, source verification and
transfer decisions remain separate. Unresolved rules are not an optional rule.
"""
from copy import deepcopy
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import re

from app.domain.document_register.ex1_source_plans import source_plan,normalize_path,POLICY_VERSION

PROFILE='ex-ie515-3.10'
BASE=Path(__file__).resolve().parents[2]/'customs'
MANIFEST=BASE/'reference/ex1-collection-source-v2.json'
DIRECT_MAPPINGS={
 'total_amount':('totalAmountInvoiced',),
 'currency':('invoiceCurrency',),
 'incoterm':('GoodsShipment','DeliveryTerms','incotermCode'),
 'incoterm_place':('GoodsShipment','DeliveryTerms','location'),
 'gross_weight':('GoodsShipment','Consignment','grossMass'),
}
def digest(value):return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def rule_ids(node):return sorted(set(node.get('rules',[]))|set(re.findall(r'\bR\d+LT\b',node.get('description',''))))
def build_catalog(spec):
 if spec.get('id')!=PROFILE:return None
 try:
  pin=json.loads(MANIFEST.read_text(encoding='utf-8'))
  checks={name:(BASE/'xsd'/PROFILE/name).is_file() and sha256((BASE/'xsd'/PROFILE/name).read_bytes()).hexdigest()==expected for name,expected in pin['xsd_sha256'].items()}
  # A matching tree alone is not a matching rule/source catalogue. The
  # reviewed revision pins the complete current profile and authenticates the
  # exact predecessor plus the only two reviewed metadata corrections.
  previous=pin['previous_revision'];relative=previous['snapshot_path']
  if not isinstance(relative,str) or not re.fullmatch(r'forms/history/[0-9a-f]{64}[.]json',relative):raise ValueError('collection_history_path')
  history_path=BASE/relative
  if history_path.is_symlink() or history_path.stat().st_size>2_000_000:raise ValueError('collection_history_file')
  history_bytes=history_path.read_bytes();historical=json.loads(history_bytes)
  history_valid=(sha256(history_bytes).hexdigest()==previous['snapshot_raw_sha256']
   and digest(historical)==previous['profile_content_sha256']
   and historical.get('id')==PROFILE and historical.get('source_files')==pin['xsd_sha256']
   and historical.get('tree')==spec.get('tree'))
  revised=deepcopy(historical)
  old_rule=historical['rules']['R1250LT'];current_rule=spec['rules']['R1250LT']
  revised['rules']['R1250LT']=current_rule
  revised['deferred_rules']=[r for r in historical['deferred_rules'] if r!='R972LT']
  correction_valid=(old_rule.startswith(current_rule+'\n3.47 Code lists') and revised==spec)
  verified=(pin.get('manifest_version')==2
   and pin.get('profile_id')==PROFILE
   and pin.get('profile_content_canonicalization')=='json-sort-keys-compact-utf8-ensure-ascii-false'
   and bool(checks) and all(checks.values())
   and spec.get('source_files')==pin['xsd_sha256']
   and spec.get('source_url')==pin.get('official_url')
   and digest(spec)==pin['profile_content_sha256']
   and digest(spec['tree'])==pin['schema_tree_sha256']
   and history_valid and correction_valid)
 except (OSError,ValueError,KeyError,TypeError,AttributeError):pin={};checks={};verified=False
 entries=[]
 def walk(node,parent=''):
  path=parent+'/'+node['tag'] if parent else node['tag'];plan=source_plan(path)
  entries.append({'schema_path':path,'label':node['label'],'de':node.get('de'),'kind':'group' if node['children'] else 'field',
   'min_occurs':node['min'],'max_occurs':node['max'],'required_when_parent_used':node['min']>0,
   'instruction_status':node.get('status'),'system_managed':node.get('system',False),'rule_ids':rule_ids(node),
   'codelist':node.get('codelist'),'facets':deepcopy(node.get('facets',{})),
   'source_page':node.get('source_page'),'source_page_verified':node.get('source_page') in pin.get('verified_pages',[]),
   'source_plan':plan})
  for c in node['children']:walk(c,path)
 walk(spec['tree'])
 catalog={'contract_version':1,'profile_id':PROFILE,'policy_version':POLICY_VERSION,'engine_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),'source':{'verified':verified,'official_url':spec['source_url'],
  'official_pdf_sha256':pin.get('official_pdf_sha256'),'archive_sha256':pin.get('archive_sha256'),
  'profile_content_sha256':digest(spec),'xsd_sha256':spec.get('source_files',{}),'xsd_checks':checks,
  'manifest_version':pin.get('manifest_version'),
  'schema_tree_sha256':digest(spec['tree']),
  'profile_revision_reviewed':verified,
  'verification_scope':pin.get('verified_scope'),'all_rule_texts_verified':False,
  'verified_pages':pin.get('verified_pages',[]),'bundled_pdf_is_not_official_pdf':True},
  'entries':entries,'local_inputs':[
   {'id':'item_invoice_amount','label':'42 · Prekės faktūrinė suma','source_plan':source_plan('Declaration/GoodsShipment/GoodsItem/invoice_amount'),'authority':'application_workspace_input','not_an_XML_field':True},
   {'id':'01EK','label':'MĮF · Pridedamos išlaidos iki LT sienos','authority':'application_calculation_input','required_when':'statistical_value_calculation','unknown_is_zero':False},
   {'id':'02EK','label':'MĮF · Atimamos išlaidos','authority':'application_calculation_input','required_when':'statistical_value_calculation','unknown_is_zero':False}],
  'entry_count':len(entries),'field_count':sum(e['kind']=='field' for e in entries),
  'non_system_field_count':sum(e['kind']=='field' and not e['system_managed'] for e in entries),
  'mapped_source_field_count':sum(e['kind']=='field' and not e['system_managed'] and e['source_plan']['mapped'] for e in entries),
  'ready_for_submission':False,'all_official_rules_implemented':False,
  'notice':'Katalogas apima struktūrą ir žinomas sąlygas; paieškos planas nėra oficialaus privalomumo taisyklė ar muitinės patvirtinimas.'}
 catalog['catalog_sha256']=digest(catalog);return catalog

def _matches_path(actual,reported):
 # One missing [1] is the same singleton occurrence, never strip [2] etc.
 return re.sub(r'\[1\](?=/|$)','',actual)==re.sub(r'\[1\](?=/|$)','',reported)

def _key(path):return re.sub(r'\[1\](?=/|$)','',path)

def evaluate(spec,tree,inspection,*,catalog=None,transfers=None,binding=None,editor_metadata=None):
 catalog=catalog or build_catalog(spec)
 if catalog is None:return None
 entries={e['schema_path']:e for e in catalog['entries']}
 conditions=inspection.get('field_conditions',[]);issues=inspection.get('issues',[])
 covered=set(inspection.get('conditional_checks',{}).get('rules',[]))
 rows=[];tasks=[];counts=Counter();total_rows=0;total_tasks=0
 condition_index={};issue_index={}
 for c in conditions:condition_index.setdefault(_key(c['path']),[]).append(c)
 for i in issues:issue_index.setdefault(_key(i['path']),[]).append(i)
 trusted={_key(f['path']):f for f in (transfers or []) if f.get('source') or f.get('choice')}
 def walk(schema,nodes,path,parent_active=True):
  nonlocal total_rows,total_tasks
  definition=entries[normalize_path(path)]
  same=condition_index.get(_key(path),[])
  official=[c for c in same if not any(str(r).startswith('LOCAL_') for r in c.get('rules',[]))]
  local=[c for c in same if c not in official]
  states={c['status'] for c in official};local_optional=any(c['status']=='optional' for c in local)
  present=len(nodes)>0
  duplicate=len(nodes)>schema['max'] if isinstance(schema['max'],int) else False
  required='required' in states or schema['min']>0
  if not parent_active:requirement='not_applicable'
  elif schema['system']:requirement='system_managed'
  elif 'prohibited' in states and 'required' in states:requirement='conflict'
  elif 'prohibited' in states:requirement='prohibited'
  elif local_optional:requirement='optional_local'
  elif 'required' in states:requirement='required'
  elif 'pending' in states:requirement='pending'
  elif not states and schema.get('status')=='C':requirement='pending'
  elif 'optional' in states:requirement='required' if schema['min']>0 else 'optional'
  else:requirement='required' if required else 'optional'
  node=nodes[0] if nodes else None
  is_group=bool(schema['children'])
  value=(node or {}).get('text','')
  used=bool((node or {}).get('children')) if is_group else bool(value.strip())
  field_issues=issue_index.get(_key(path),[])
  if requirement=='system_managed':state='system_managed'
  elif not parent_active:state='not_applicable'
  elif duplicate or requirement=='conflict':state='conflict'
  elif requirement=='prohibited':state='conflict' if used else 'not_applicable'
  elif field_issues:state='missing' if not used and requirement=='required' else 'invalid'
  elif not used and requirement=='required':state='missing'
  elif requirement=='pending' or local_optional and any(c['status']=='pending' for c in official):state='review_required'
  elif used:state='present'
  else:state='empty'
  plan=definition['source_plan']
  if state in ('missing','invalid','conflict','review_required'):
   if state=='conflict':action='preserve_and_resolve_conflict'
   elif state=='review_required':action='resolve_official_condition'
   elif not plan['mapped']:action='operator_review_unmapped_source'
   elif plan.get('transfer_mode')=='derived_sequence':action='derive_selected_record_sequence'
   elif plan.get('transfer_mode')=='external_event_no_automatic_write':action='await_authoritative_customs_event'
   elif plan.get('transfer_mode') in ('calculated_from_reviewed_inputs','calculation') or 'calculation' in plan.get('source_kinds',[]):action='collect_calculation_inputs'
   elif 'operator_profile' in plan.get('source_kinds',[]) or 'operator_decision' in plan.get('source_kinds',[]):action='review_operator_or_registry_source'
   else:action='search_sources_then_prepare_question'
  else:action='preserve_existing' if used else 'none'
  matching=trusted.get(_key(path))
  if matching and matching.get('value')!=value:matching=None
  label=plan['label']+(' · '+schema['label'] if plan['label']!=schema['label'] else '') if plan['mapped'] else schema['label']
  label=next((c['label'] for c in official if c.get('label') and c['label']!=schema['label']),label)
  row={'path':path,'schema_path':definition['schema_path'],'label':label,
   'de':schema.get('de'),'kind':definition['kind'],'requirement':requirement,'state':state,'value':value[:300] if not is_group else None,
   'action':action,'source_plan_id':plan.get('plan_id'),'source_kinds':plan.get('source_kinds',[]),'source_plan_mapped':plan['mapped'],
   'source_verified':matching is not None,'source':deepcopy(matching.get('source') or matching.get('choice')) if matching else None,
   'rule_ids':definition['rule_ids'],'unresolved_rule_ids':sorted(set(definition['rule_ids'])-covered-set(r for c in official for r in c['rules'])),
   'official_conditions':[{k:c.get(k) for k in ('rules','status','reason','source_pages')} for c in official],
   'local_conditions':[{k:c.get(k) for k in ('rules','status','reason')} for c in local],
   'official_condition_pending':any(c['status']=='pending' for c in official),'issues':[i.get('message','') for i in field_issues]}
  total_rows+=1
  if not is_group:counts[state]+=1
  if len(rows)<2000:rows.append(row)
  if (not is_group or state in ('review_required','conflict')) and action not in ('preserve_existing','none'):
   total_tasks+=1
   if len(tasks)<500:tasks.append({'task_id':digest({'catalog':catalog['catalog_sha256'],'path':path,'action':action,'binding':binding})[:24],
    'path':path,'label':row['label'],'requirement':requirement,'state':state,'action':action,'sources_to_check':row['source_kinds'],
    'question_draft':('Prašome pateikti arba patikslinti: '+row['label']+'.') if action=='search_sources_then_prepare_question' else None,
    'source_search_complete':False,'sent':False,'reason':row['issues'] or [c.get('reason','') for c in official]})
  if is_group:
   child_active=parent_active and requirement!='prohibited' and (present or requirement=='required')
   # Absent optional groups do not make their min=1 children global requirements.
   actual_children=(node or {}).get('children',[])
   for child in schema['children']:
    matches=[n for n in actual_children if n.get('tag')==child['tag']]
    if not matches:walk(child,[],path+'/'+child['tag']+'[1]',child_active)
    else:
     for i,n in enumerate(matches,1):walk(child,[n],path+'/'+child['tag']+f'[{i}]',child_active)
 walk(spec['tree'],[tree],'Declaration')
 local_checks=[]
 if editor_metadata is None:
  local_checks.append({'id':'item_invoice_amount','state':'not_evaluated','reason':'Formos XML patikra netikrina atskirų prekių faktūrinių sumų metaduomenų.'})
 else:
  invoice_rows={r['goods_id']:r.get('invoice_amount_text') for r in editor_metadata.get('mif_item_invoice_v1',[])}
  for identity in editor_metadata.get('goods_identity_v1',[]):
   amount=invoice_rows.get(identity['goods_id'])
   local_checks.append({'id':'item_invoice_amount','path':identity['path'],'state':'known' if isinstance(amount,str) and bool(re.fullmatch(r'\d+(?:\.\d+)?',amount)) else 'unknown','value':amount})
 mif=tree.get('paper_data',{}).get('mif') or {}
 for code in ('01EK','02EK'):
  row=next((r for r in mif.get('rows',[]) if r.get('code')==code),None)
  state='unknown'
  if row is not None:
   from app.schemas.paper_data import MifRow
   try:
    validated=MifRow.model_validate(row);state='reviewed' if validated.review_state and validated.review_basis else 'legacy_unreviewed'
   except (ValueError,TypeError):state='invalid'
  local_checks.append({'id':code,'state':state,'value':None if row is None else row.get('amount'),'unknown_is_zero':False})
 for task in tasks:
  if task['action']=='collect_calculation_inputs':task['input_requirements']=deepcopy(local_checks)
 return {'contract_version':1,'profile_id':PROFILE,'catalog_sha256':catalog['catalog_sha256'],
  'source_verified':catalog['source']['verified'],'source_url':catalog['source']['official_url'],'rows':rows,'tasks':tasks,'counts':dict(counts),'binding':deepcopy(binding),
  'row_count':total_rows,'task_count':total_tasks,'truncated':total_rows>len(rows) or total_tasks>len(tasks),
  'catalog_field_count':catalog['field_count'],'mapped_source_field_count':catalog['mapped_source_field_count'],
  'unmapped_source_field_count':catalog['non_system_field_count']-catalog['mapped_source_field_count'],
  'local_input_checks':local_checks,'all_official_rules_implemented':False,'ready_for_submission':False,'automatic_save':False,
  'notice':'Duomenų surinkimo planas. Nežinomi duomenys nespėjami; užklausos tik parengiamos, nesiunčiamos. Esamos reikšmės nėra automatiškai patvirtintas šaltinis.'}

def _put(tree,schema,path,value):
 from app.services.customs_forms import blank
 node=tree
 for tag in path:
  parent_schema=schema
  schemas=[c for c in schema['children'] if c['tag']==tag and not c['system']]
  if len(schemas)!=1:raise ValueError('collection_schema_path_invalid')
  schema=schemas[0];matches=[c for c in node['children'] if c['tag']==tag]
  if len(matches)>1:raise ValueError('collection_target_ambiguous')
  if not matches:
   created=blank(schema)
   # Insert a new group/leaf in schema order; existing repeated rows are intact.
   order={c['tag']:i for i,c in enumerate(parent_schema['children'])}
   position=next((i for i,c in enumerate(node['children']) if order.get(c['tag'],len(order))>order[tag]),len(node['children']))
   node['children'].insert(position,created);matches=[created]
  node=matches[0]
 if schema['children']:raise ValueError('collection_scalar_required')
 if node.get('text') not in ('',value):raise ValueError('collection_existing_value_conflict')
 node['text']=value

def project_fields(spec,tree,fields,*,inspect_fn,binding):
 """Only server-revalidated shipment choices enter this adapter, never raw OCR.

 No HTTP endpoint accepts this structure directly. The shipment ledger verifies
 actor/client ownership, current originals and selected source before this call.
 """
 original=deepcopy(tree);catalog=build_catalog(spec);decisions=[];applied=[]
 if not catalog or not catalog['source']['verified']:
  return original,[],{'status':'blocked','reason':'collection_official_source_pin_mismatch','decisions':[],'ready_for_submission':False}
 # Related choices are atomic. A delivery conflict cannot erase a valid invoice
 # or mass proposal; an invalid currency cannot detach its invoice amount.
 groups=[('invoice',('currency','total_amount')),('delivery_terms',('incoterm','incoterm_place')),
         ('gross_mass',('gross_weight',))]
 pending={};outcomes={}
 for group,names in groups:
  selected=[name for name in names if name in fields]
  if not selected:continue
  trial=deepcopy(original);items=[]
  try:
   for field in selected:
    path=DIRECT_MAPPINGS[field];choice=fields[field];plan=source_plan('Declaration/'+'/'.join(path))
    if (not plan['mapped'] or not isinstance(choice,dict) or type(choice.get('value')) is not str
        or not choice.get('logical_document_id') or type(choice.get('page')) is not int
        or not 1<=choice['page']<=20):raise ValueError('collection_source_choice_invalid')
    _put(trial,spec['tree'],path,choice['value'])
    items.append({'field':field,'path':'Declaration/'+'/'.join(path),'value':choice['value'],'choice':deepcopy(choice)})
   pending[group]=items
  except (ValueError,KeyError,TypeError) as exc:
   outcomes[group]={'group':group,'fields':selected,'status':'blocked','reason':str(exc)}
 def rebuild():
  output=deepcopy(original)
  for items in pending.values():
   for item in items:_put(output,spec['tree'],DIRECT_MAPPINGS[item['field']],item['value'])
  return output
 def affects(path,reported):
  target,problem=_key(path),_key(reported)
  return target==problem or target.startswith(problem+'/')
 # Removing a blocked group may change another group's conditions. Recheck until
 # no more groups are removed; the set only shrinks and the loop is bounded.
 while pending:
  tentative=rebuild();check=inspect_fn(PROFILE,tentative);rejected=[]
  for group,items in pending.items():
   if any(any(affects(item['path'],issue['path']) for issue in check.get('issues',[]))
          or any(affects(item['path'],condition['path']) and condition['status'] in ('prohibited','pending')
                 for condition in check.get('field_conditions',[])) for item in items):rejected.append(group)
  if not rejected:break
  for group in rejected:
   items=pending.pop(group)
   outcomes[group]={'group':group,'fields':[item['field'] for item in items],
                    'status':'blocked','reason':'collection_target_invalid_or_condition_pending'}
 tentative=rebuild()
 for group,names in groups:
  if group not in pending:continue
  items=pending[group];applied.extend(items)
  outcomes[group]={'group':group,'fields':[item['field'] for item in items],'status':'proposed'}
  for item in items:decisions.append({'field':item['field'],'path':item['path'],
     'status':'source_matched_proposal','source':deepcopy(item['choice'])})
 blocked=any(item['status']=='blocked' for item in outcomes.values())
 status='partial' if applied and blocked else 'blocked' if blocked else 'proposed' if applied else 'preserved'
 result={'status':status,'catalog_sha256':catalog['catalog_sha256'],'binding':deepcopy(binding),
  'groups':[outcomes[group] for group,_ in groups if group in outcomes],'decisions':decisions,
  'ready_for_submission':False,'automatic_save':False}
 if status=='blocked':result['reason']=next(item['reason'] for item in outcomes.values() if item['status']=='blocked')
 return tentative,applied,result

def augment_proposal(proposal):
 from app.services.customs_forms import profile
 spec=profile(proposal['profile_id']);transfers=list(proposal.get('applied_fields',[]))
 for row in proposal.get('register_goods',[]):
  transfers.extend({**f,'source':row.get('field_provenance',{})} for f in row.get('applied_fields',[]))
 for key in ('transport_modes','transport_vehicle','shipment_countries','document_references','security_policy','invoice_parties','production_region','staff_defaults','delivery_location'):
  transfers.extend(proposal.get(key,{}).get('fields',[]))
 transfers.extend(proposal.get('reviewed_conditions',{}).get('scope_fields',[]))
 output=deepcopy(proposal)
 output['collection_report']=evaluate(spec,proposal['declaration'],proposal['inspection'],transfers=transfers,binding=proposal['binding'],editor_metadata={'goods_identity_v1':proposal['initial_goods_identity'],'mif_item_invoice_v1':proposal['initial_mif_invoice']})
 output['collection_report']['transfer_groups']=deepcopy(proposal.get('collection_transfer',{}).get('groups',[]))
 return output
