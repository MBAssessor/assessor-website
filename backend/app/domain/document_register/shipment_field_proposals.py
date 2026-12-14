"""Current original-backed shipment fields; no write, allocation or approval."""
from copy import deepcopy
from decimal import Decimal
import hashlib,json,re

VERSION='shipment_field_proposals_v1'
PACKING_VERSION='shipment_field_proposals_v2'
FIELDS=('currency','total_amount','incoterm','net_weight')
PROGRAM_REASON='Programos pasiūlymas pagal aktualų dokumentą'


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()).hexdigest()


def _packing_fields(report,binding):
    """Complete saved physical allocation plus fresh independent original totals.

    Multiple documents cannot be aggregated into a misleading single original
    citation. A single goods line, its old mass or its INV is never authority.
    """
    state=report['saved_goods'];lines=state['lines']
    analyses=report.get('packing_reviews',[]);links=report.get('packing_links')
    absent='direct_role_bound_source_not_connected'
    if not analyses or not links:return [],absent
    if (not state.get('source_current') or state.get('revision')!=report['goods_revision']
            or not state.get('report',{}).get('arithmetic_consistent')
            or not lines or any(not line.get('packing_allocation') for line in lines)):
        return [],'all_saved_goods_require_current_explicit_packing_allocation'
    allocations=[line['packing_allocation'] for line in lines]
    if len(allocations)!=1:
        return [],'multiple_allocations_require_an_explicit_aggregate_original_source'
    line=lines[0];proof=allocations[0]
    if (links.get('source_fingerprint')!=report['source_fingerprint']
            or links.get('registry_revision')!=report['registry_revision']
            or proof.get('source_fingerprint')!=report['source_fingerprint']
            or proof.get('registry_revision')!=report['registry_revision']
            or proof.get('link_revision')!=links.get('revision')
            or type(proof.get('goods_revision')) is not int
            or not 0<=proof['goods_revision']<report['goods_revision']
            or proof.get('unit')!='kg' or proof.get('unit_reviewed') is not True):
        return [],'packing_allocation_binding_stale'
    linked=[item for item in links.get('links',[]) if item['packing_logical_id']==proof.get('packing_logical_id')
        and item['invoice_logical_id']==line['logical_document_id'] and item['receipt_sha256']==proof.get('link_receipt_sha256')]
    chosen=[a for a in analyses if a['logical_document_id']==proof.get('packing_logical_id')]
    registered=[d for d in report['registry_documents'] if d['logical_document_id']==proof.get('packing_logical_id')
        and d['confirmed'] and d.get('document_kind')=='packing_list']
    decisions=[d for d in state.get('report',{}).get('packing_unit_decisions',[]) if d.get('line_id')==line['line_id']]
    if len(linked)!=1 or len(chosen)!=1 or len(registered)!=1 or len(decisions)!=1:
        return [],'current_packing_link_analysis_and_manual_unit_evidence_required'
    analysis=chosen[0];doc=registered[0];decision=decisions[0]
    printed=analysis.get('printed_total_observation');rows=analysis.get('rows',[])
    allowed={'packing_summary_missing_or_ambiguous','packing_mass_unit_requires_review','packing_summary_low_confidence'}
    if (analysis.get('scope')!='packing_review' or analysis.get('can_apply') is not False or analysis.get('can_send') is not False
            or analysis['source_sha256']!=proof.get('source_sha256') or analysis['review_fingerprint']!=proof.get('packing_review_fingerprint')
            or analysis['document_id']!=doc['document_id'] or analysis['page_start']!=doc['page_start'] or analysis['page_end']!=doc['page_end']
            or any(issue['code'] not in allowed for issue in analysis['issues']) or not printed or not rows
            or proof.get('original_page')!=printed['page'] or not doc['page_start']<=printed['page']<=doc['page_end']
            or any(row['issues'] for row in rows) or len({r['package_id'] for r in rows})!=len(rows)
            or type(printed['package_count']['value']) is not int or printed['package_count']['value']!=len(rows)
            or decision.get('kind')!='operator_original_unit_review' or decision.get('unit')!='kg'
            or decision.get('is_ocr_fact') is not False or type(decision.get('actor_id')) is not int or decision['actor_id']<=0
            or decision.get('source')!=proof or decision.get('printed_totals')!=printed
            or decision.get('physical_package_count')!=len(rows) or line.get('mass_unit')!='kg'):
        return [],'packing_original_or_explicit_unit_decision_incomplete'
    for field,prefix in [('net_weight','net'),('gross_weight','gross')]:
        if any(row.get(field) is None or not row.get(prefix+'_components') for row in rows):
            return [],'packing_physical_rows_incomplete'
        total=Decimal(0)
        for row in rows:
            components=row[prefix+'_components']
            if sum((Decimal(c['value']) for c in components),Decimal(0))!=Decimal(row[field]):
                return [],'packing_component_total_conflict'
            total+=Decimal(row[field])
        observation=printed['fields'][field];evidence=observation['evidence']
        if (line.get(field) is None or Decimal(line[field])!=total or Decimal(observation['value'])!=total
                or analysis['totals'][field]['calculated'] is None or Decimal(analysis['totals'][field]['calculated'])!=total
                or evidence['document_id']!=doc['document_id'] or evidence['source_sha256']!=analysis['source_sha256']
                or evidence['page']!=printed['page']):
            return [],'packing_saved_and_printed_mass_conflict'
    expected={f"pallet:{analysis['source_sha256'][:16]}:{r['package_id']}":r['package_id'] for r in rows}
    packages=line.get('packages') or []
    if (len(packages)!=len(rows) or {p['package_id'] for p in packages}!=set(expected)
            or len({p['type_code'] for p in packages})!=1
            or any(type(p['count']) is not int or p['count']!=1 or p.get('parent_package_id') is not None
                or p.get('marks')!=expected[p['package_id']] for p in packages)):
        return [],'packing_physical_package_scope_conflict'
    allocation_binding={'goods_revision':report['goods_revision'],'link_revision':links['revision'],
        'link_receipt_sha256':linked[0]['receipt_sha256'],'packing_review_fingerprint':analysis['review_fingerprint'],
        'manual_unit_decision_sha256':digest(decision),'line_ids':binding['line_ids']}
    fields=[]
    for field,observation in [('gross_weight',printed['fields']['gross_weight']),('package_count',printed['package_count'])]:
        evidence=observation['evidence']
        if evidence['document_id']!=doc['document_id'] or evidence['source_sha256']!=analysis['source_sha256'] or evidence['page']!=printed['page']:
            return [],'packing_total_source_identity_conflict'
        item={'field':field,'value':str(observation['value']),'logical_document_id':analysis['logical_document_id'],
            'page':evidence['page'],'evidence':deepcopy(evidence),'reason':PROGRAM_REASON,
            'scope':'whole_selected_goods_from_explicit_packing_allocation','requires_review':True,
            'allocation_binding':deepcopy(allocation_binding)}
        item['candidate_id']=digest({'version':PACKING_VERSION,'binding':binding,'candidate':item})
        fields.append(item)
    return fields,None


def _cmr_fields(report,binding,invoice_term):
    absent='direct_role_bound_source_not_connected'
    cmrs=report.get('cmr_shipment_fields',[])
    if not cmrs:return [],{'incoterm_place':absent,'vehicle':absent}
    invoices={line['logical_document_id'] for line in report['saved_goods']['lines']}
    if len(invoices)!=1:return [],{f:'cmr_complete_single_invoice_scope_required' for f in ('incoterm_place','vehicle')}
    identity=next(iter(invoices))
    matches=[c for c in cmrs if len(c.get('invoice_matches',[]))==1
        and c['invoice_matches'][0]['logical_document_id']==identity and c.get('invoice_reference')]
    if len(matches)!=1:return [],{f:'cmr_box5_exact_invoice_relationship_required' for f in ('incoterm_place','vehicle')}
    cmr=matches[0]
    registered=[d for d in report['registry_documents'] if d['confirmed'] and d['logical_document_id']==cmr['logical_document_id']
        and d['document_kind']=='cmr' and d['document_id']==cmr['document_id']
        and d['page_start']==cmr['page_start'] and d['page_end']==cmr['page_end']]
    if len(registered)!=1 or not invoice_term or cmr.get('incoterm_corroboration')!=invoice_term['value']:
        return [],{f:'cmr_and_invoice_incoterm_conflict_or_missing' for f in ('incoterm_place','vehicle')}
    relationship=cmr['invoice_reference'];ref=relationship['evidence']
    doc=registered[0]
    if (ref['source_sha256']!=cmr['source_sha256'] or ref['document_id']!=doc['document_id']
            or not doc['page_start']<=ref['page']<=doc['page_end']):
        return [],{f:'cmr_invoice_reference_source_conflict' for f in ('incoterm_place','vehicle')}
    result=[];todo={}
    for name,role in [('incoterm_place','cmr_box15_named_delivery_place'),('vehicle','cmr_box25_departure_registration')]:
        observation=cmr['fields'].get(name)
        if not observation:
            todo[name]='cmr_role_value_missing_or_low_confidence';continue
        evidence=observation['evidence']
        if (observation['role']!=role or evidence['source_sha256']!=cmr['source_sha256']
                or evidence['document_id']!=doc['document_id'] or not doc['page_start']<=evidence['page']<=doc['page_end']):
            todo[name]='cmr_role_source_conflict';continue
        item={'field':name,'value':observation['value'],'logical_document_id':cmr['logical_document_id'],
            'page':evidence['page'],'evidence':deepcopy(evidence),'reason':PROGRAM_REASON,
            'scope':'whole_selected_invoice_from_cmr_box5_reference','requires_review':True,
            'cmr_binding':{'source_fingerprint':binding['source_fingerprint'],'registry_revision':binding['registry_revision'],
                'goods_revision':binding['goods_revision'],'matched_invoice_logical_id':identity,
                'invoice_reference_sha256':digest(relationship),'relationship_evidence':deepcopy(ref),
                'role':role,'layout_evidence_sha256':digest(observation['layout_evidence']),
                'invoice_incoterm_candidate_id':invoice_term['candidate_id']}}
        item['candidate_id']=digest({'version':PACKING_VERSION,'binding':binding,'candidate':item})
        result.append(item)
    return result,todo


def build_field_proposals(report,shipment_revision):
    """Input is the server's fresh authorized reconciliation, never client data.

    One complete saved invoice scope only. Goods totals come from the original
    document observation, not from line sums. Net requires complete matching
    saved item masses; it never assigns a document total to an item.
    """
    state=report['saved_goods'];lines=state['lines']
    binding={k:report[k] for k in ('source_fingerprint','registry_revision','goods_revision')}
    binding.update(shipment_revision=shipment_revision,line_ids=sorted(r['line_id'] for r in lines))
    result={'version':VERSION,'binding':binding,'fields':[],'todo':[],
        'requires_review':True,'can_apply':False,'can_send':False}
    current=report['source_current'] and state.get('source_current') is True and report['goods_revision']>=1
    invoices={r['logical_document_id'] for r in lines}
    if not current or not lines or len(invoices)!=1:
        result['todo']=[{'field':f,'reason':'current_single_complete_invoice_scope_required'} for f in FIELDS]
    else:
        identity=next(iter(invoices))
        registry={d['logical_document_id']:d for d in report['registry_documents'] if d['confirmed']}
        documents={d['logical_document_id']:d for d in report['reconciliation']['original_documents']}
        doc=documents.get(identity);reviewed=registry.get(identity)
        if not doc or doc['document_kind']!='invoice' or not reviewed:
            result['todo']=[{'field':f,'reason':'current_confirmed_invoice_required'} for f in FIELDS]
        else:
            for name in FIELDS:
                observation=doc.get('fields',{}).get(name)
                reason=None
                if not observation or observation.get('value') is None:
                    reason='direct_original_field_not_found'
                else:
                    value=observation['value'];evidence=observation['evidence']
                    if (evidence['document_id']!=doc['document_id'] or evidence['source_sha256']!=doc['source_sha256']
                            or not reviewed['page_start']<=evidence['page']<=reviewed['page_end']):reason='source_identity_or_segment_conflict'
                    elif name=='currency' and (not re.fullmatch(r'[A-Z]{3}',str(value)) or {r['currency'] for r in lines}!={value}):reason='goods_currency_conflict'
                    elif name=='incoterm' and value not in {'EXW','FCA','CPT','CIP','DAP','DPU','DDP','FAS','FOB','CFR','CIF'}:reason='incoterm_unknown'
                    elif name in ('total_amount','net_weight'):
                        if not re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,6})?',str(value)):reason='numeric_field_ambiguous'
                        elif name=='total_amount':
                            totals=[t for t in state['invoice_totals'] if t['logical_document_id']==identity]
                            if (len(totals)!=1 or totals[0]['currency']!=lines[0]['currency']
                                    or doc.get('fields',{}).get('currency',{}).get('value')!=lines[0]['currency']
                                    or Decimal(totals[0]['goods_total'])!=Decimal(value)):reason='saved_invoice_total_conflict_or_missing'
                        elif doc.get('fields',{}).get('mass_unit',{}).get('value')!='kg':reason='original_mass_unit_unknown'
                        elif any(r.get('net_weight') is None or r.get('mass_unit')!='kg' for r in lines):reason='goods_net_weight_incomplete'
                        elif sum((Decimal(r['net_weight']) for r in lines),Decimal(0))!=Decimal(value):reason='goods_net_weight_conflict'
                    if reason is None:
                        item={'field':name,'value':str(value),'logical_document_id':identity,'page':evidence['page'],
                            'evidence':deepcopy(evidence),'reason':PROGRAM_REASON,'scope':'whole_selected_invoice',
                            'requires_review':True}
                        item['candidate_id']=digest({'version':VERSION,'binding':binding,'candidate':item})
                        result['fields'].append(item)
                if reason:result['todo'].append({'field':name,'reason':reason})
    packing,packing_reason=_packing_fields(report,binding) if current else ([], 'direct_role_bound_source_not_connected')
    cmr,cmr_todo=_cmr_fields(report,binding,next((f for f in result['fields'] if f['field']=='incoterm'),None)) if current else ([],{})
    if not any(f['field']=='incoterm_place' for f in cmr):
        result['todo'].append({'field':'incoterm_place','reason':cmr_todo.get('incoterm_place','direct_role_bound_source_not_connected')})
    if packing:
        result['version']=PACKING_VERSION
        result['fields'].extend(packing)
    else:
        result['todo'].extend({'field':f,'reason':packing_reason} for f in ('gross_weight','package_count'))
    if cmr:
        result['version']=PACKING_VERSION;result['fields'].extend(cmr)
    if not any(f['field']=='vehicle' for f in cmr):
        result['todo'].append({'field':'vehicle','reason':cmr_todo.get('vehicle','direct_role_bound_source_not_connected')})
    result['proposal_fingerprint']=digest(result)
    return result


def match_field(item,proposals,line_ids):
    """Exact current program binding, including the current original citation."""
    binding=item.get('automatic_candidate')
    if (type(binding) is not dict or binding.get('proposal_fingerprint')!=proposals['proposal_fingerprint']
            or sorted(line_ids)!=proposals['binding']['line_ids']):return False
    return any(binding.get('candidate_id')==candidate['candidate_id']
        and all(item.get(k)==candidate[k] for k in ('field','value','logical_document_id','page','reason'))
        for candidate in proposals['fields'])
