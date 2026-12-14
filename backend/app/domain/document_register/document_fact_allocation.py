"""Explicit source-document fact -> saved invoice item association, in Goods Save.

No invoice/item-count heuristic, classification authority, independent ledger,
allocation of totals, or source mutation. Existing nonempty values are preserved.
"""
from copy import deepcopy
from typing import Annotated,Literal
import hashlib,json,re
from pydantic import Field,StrictBool,StrictInt,StrictStr,field_validator,model_validator
from app.domain.document_register.contracts import StrictContract,FieldEvidence,_uuid,_safe

VERSION='document_fact_allocation_v1'
SHA=Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$',max_length=64)]
ROLES={'hs_code':('cmr','cmr_box10_printed_statistical_code'),
       'origin':('veterinary_certificate','veterinary_section1.5_country_of_origin')}


class DocumentFactAllocation(FieldEvidence):
    version:Annotated[StrictInt,Field(ge=1,le=1)]
    field:Literal['origin','hs_code']
    value:Annotated[StrictStr,Field(min_length=2,max_length=10)]
    candidate_id:SHA
    source_fingerprint:SHA
    registry_revision:Annotated[StrictInt,Field(ge=1)]
    goods_revision:Annotated[StrictInt,Field(ge=1)]
    source_logical_id:StrictStr
    source_sha256:SHA
    document_id:Annotated[StrictInt,Field(gt=0)]
    role:Literal['cmr_box10_printed_statistical_code','veterinary_section1.5_country_of_origin']
    target_line_id:StrictStr
    invoice_logical_id:StrictStr
    relationship_reviewed:StrictBool
    reason:Annotated[StrictStr,Field(min_length=3,max_length=700)]
    classification_verified:StrictBool=False
    _ids=field_validator('source_logical_id','target_line_id','invoice_logical_id')(_uuid)

    @model_validator(mode='after')
    def valid(self):
        if self.relationship_reviewed is not True or self.classification_verified is not False:
            raise ValueError('document_fact_explicit_relationship_only')
        if self.role!=ROLES[self.field][1]:raise ValueError('document_fact_role_invalid')
        if not re.fullmatch(r'[A-Z]{2}' if self.field=='origin' else r'(?:[0-9]{6}|[0-9]{8}|[0-9]{10})',self.value):
            raise ValueError('document_fact_value_invalid')
        _safe(self.reason)
        if self.reason!=self.reason.strip():raise ValueError('document_fact_reason_invalid')
        return self


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()).hexdigest()


def factual_enrichment_only(old,line):
    """Preserve identity/physical context; permit only new origin/code metadata.

    Deliberately not just a mass/package comparison: a changed description,
    quantity, invoice, currency, conditions or other item context invalidates it.
    """
    if type(old) is not dict or type(line) is not dict:return False
    for field in ('origin','hs_code'):
        if old.get(field) is not None and old.get(field)!=line.get(field):return False
    def context(row):
        value=deepcopy(row)
        for name in ('origin','hs_code','manual_reason','document_fact_allocations'):value.pop(name,None)
        fields=value.get('field_provenance',{})
        for name in ('origin','hs_code'):fields.pop(name,None)
        return value
    return context(old)==context(line)


def build_proposals(db,draft,docs,client_id,source,registry,ledger,*,lock=False):
    from app.domain.document_register import preview
    from app.domain.document_register.document_layout_facts import extract_document_layout_facts
    context={'source_fingerprint':source['source_fingerprint'],'registry_revision':registry['revision'],'goods_revision':ledger['revision']}
    result={'version':VERSION,**context,'candidates':[],'requires_relationship_review':True,
        'classification_verified':False,'can_apply':False,'can_send':False}
    if not registry['source_current'] or ledger['revision']<1:return result
    available={f['document_id'] for f in source['files'] if f['state']=='available'}
    for row in registry['documents']:
        if not row['confirmed'] or row['document_kind'] not in ('cmr','veterinary_certificate') or row['document_id'] not in available:continue
        doc=next((d for d in docs if d.id==row['document_id']),None)
        if not doc:continue
        review,receipt=preview._source(db,draft,doc,client_id,lock=lock)
        from app.domain.document_register.reconciliation_jobs import load_current_layouts
        from app.domain.document_register.reconciliation_layout import select_layout,cached_layout
        layout=select_layout(review,doc.sha256,(receipt.extraction or {}).get('layout_v1'),
            load_current_layouts(db,draft,docs,client_id).get(doc.id),cached_layout(doc.sha256,review['text']))
        if layout is None:continue
        facts=extract_document_layout_facts(review,{'logical_document_id':row['logical_id'],'document_id':doc.id,
            'source_sha256':doc.sha256,'document_kind':row['document_kind'],
            'page_start':row['page_start'],'page_end':row['page_end']},layout)
        for fact in facts['proposals']:
            if facts['fields'].get(fact['field'],{}).get('value')!=fact['value']:continue
            item={'field':fact['field'],'value':fact['value'],'source_logical_id':row['logical_id'],
                'document_kind':row['document_kind'],'document_number':row.get('document_number'),
                'role':fact['role'],'evidence':deepcopy(fact['evidence']),
                'layout_evidence':deepcopy(fact['layout_evidence']),
                'classification_verified':False}
            if fact.get('reference'):item['reference']=deepcopy(fact['reference'])
            item['candidate_id']=candidate_id(item,context)
            result['candidates'].append(item)
    return result


def candidate_id(item,context):
    return digest({'version':VERSION,'context':context,'field':item['field'],'value':item['value'],
        'source_logical_id':item['source_logical_id'],'document_kind':item['document_kind'],
        'role':item['role'],'evidence':item['evidence'],'layout_evidence':item['layout_evidence'],
        'reference':{k:v for k,v in item.get('reference',{}).items() if k!='on'}})


def validate_allocations(db,draft,docs,client_id,source,registry,request,ledger,*,lock_sources=True):
    from app.domain.declarations import attachment_packager as packages
    def fail():raise packages.DeclarationAttachmentConflictError('document_goods_fact_allocation_changed')
    selected=[line for line in request['lines'] if line.get('document_fact_allocations')]
    if not selected:return []
    proposals=build_proposals(db,draft,docs,client_id,source,registry,ledger,lock=lock_sources)
    previous=ledger['entries'][-1] if ledger['entries'] else None
    old_lines={r['line_id']:r for r in previous['request']['lines']} if previous else {}
    old_decisions=previous['report'].get('document_fact_decisions',[]) if previous else []
    invoices={r['logical_id'] for r in registry['documents'] if r['confirmed'] and r['document_kind']=='invoice'}
    decisions=[]
    for line in selected:
        old=old_lines.get(line['line_id'])
        if (not old or old['logical_document_id']!=line['logical_document_id']
                or line['logical_document_id'] not in invoices or not factual_enrichment_only(old,line)):fail()
        for proof in line['document_fact_allocations']:
            field=proof['field']
            carried=(factual_enrichment_only(old,line) and proof in old.get('document_fact_allocations',[])
                and any(d.get('line_id')==line['line_id'] and d.get('field')==field and d.get('allocation_sha256')==digest(proof) for d in old_decisions))
            if (proof['target_line_id']!=line['line_id'] or proof['invoice_logical_id']!=line['logical_document_id']
                    or proof['source_fingerprint']!=source['source_fingerprint'] or proof['registry_revision']!=registry['revision']
                    or not carried and proof['goods_revision']!=ledger['revision']
                    or line.get(field)!=proof['value'] or not carried and old.get(field) is not None):fail()
            citation={k:proof[k] for k in ('document_id','page','start','end','raw_value')}
            if line['field_provenance'].get(field)!=citation:fail()
            matches=[p for p in proposals['candidates'] if p['field']==field and p['value']==proof['value']
                and p['source_logical_id']==proof['source_logical_id'] and p['role']==proof['role']
                and p['evidence']=={**citation,'source_sha256':proof['source_sha256']}]
            if len(matches)!=1:fail()
            context={k:proof[k] for k in ('source_fingerprint','registry_revision','goods_revision')}
            if candidate_id(matches[0],context)!=proof['candidate_id']:fail()
            decisions.append({'line_id':line['line_id'],'invoice_logical_id':line['logical_document_id'],
                'field':field,'value':proof['value'],'source_logical_id':proof['source_logical_id'],
                'role':proof['role'],'evidence':deepcopy(matches[0]['evidence']),
                'relationship_reviewed':True,'reason':proof['reason'],'classification_verified':False,
                'legal_classification_verified':False,
                **({'reference':deepcopy(matches[0]['reference'])} if matches[0].get('reference') else {}),
                'allocation_sha256':digest(proof)})
    return decisions
