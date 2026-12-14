"""Pure, bounded description-policy evaluation over UNVERIFIED evidence claims.

No DB, file access, source authentication, approval, wording generation or AI.
The later authenticated adapter must establish each item/property/source link.
"""
import hashlib,json,re
from typing import Literal
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator

POLICY_VERSION=2
MAX_INPUT_BYTES=1_000_000
PROPERTIES=('name','article','model','material','composition','specification','purpose','packaging')
PREFERRED={'name':'invoice','article':'invoice','model':'invoice','material':'manufacturer_spec',
 'composition':'manufacturer_spec','specification':'manufacturer_spec','purpose':'manufacturer_spec','packaging':'packing'}
Property=Literal['name','article','model','material','composition','specification','purpose','packaging']


def _safe(value):
    if value is None:return value
    try:
        value.encode('utf-8',errors='strict')
        if not value.strip() or any(ord(c)<32 or 0x7f<=ord(c)<=0x9f for c in value):raise ValueError('unsafe_text')
    except UnicodeError as exc:raise ValueError('unsafe_text') from exc
    return value


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


class _Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',revalidate_instances='always')


class ItemClaim(_Strict):
    item_key:str=Field(strict=True,min_length=1,max_length=128)
    article:str|None=Field(default=None,strict=True,min_length=1,max_length=128)
    model:str|None=Field(default=None,strict=True,min_length=1,max_length=128)
    _text=field_validator('item_key','article','model')(_safe)


class LocationClaim(_Strict):
    kind:Literal['page_text','extraction_text','cell','clarification_excerpt','catalogue_entry']
    locator:str=Field(strict=True,min_length=1,max_length=256)
    page:int|None=Field(default=None,strict=True,ge=1,le=10000)
    _text=field_validator('locator')(_safe)

    @model_validator(mode='after')
    def page_scope(self):
        if (self.kind=='page_text') != (self.page is not None):raise ValueError('page_location_mismatch')
        return self


class SourceClaim(_Strict):
    kind:Literal['invoice','manufacturer_spec','packing','clarification','catalogue']
    source_key:str=Field(strict=True,min_length=1,max_length=128)
    version:str=Field(strict=True,min_length=1,max_length=128)
    original_sha256:str=Field(strict=True,pattern=r'^[0-9a-f]{64}$')
    extraction_sha256:str=Field(strict=True,pattern=r'^[0-9a-f]{64}$')
    location:LocationClaim
    quote:str=Field(strict=True,min_length=1,max_length=2048)
    claimed_current:bool=Field(strict=True)
    article:str|None=Field(default=None,strict=True,min_length=1,max_length=128)
    model:str|None=Field(default=None,strict=True,min_length=1,max_length=128)
    same_item_review_claimed:bool=Field(default=False,strict=True)
    catalogue_identity_review_claimed:bool=Field(default=False,strict=True)
    catalogue_freshness_review_claimed:bool=Field(default=False,strict=True)
    question_id:str|None=Field(default=None,strict=True,max_length=36)
    question_item_key:str|None=Field(default=None,strict=True,min_length=1,max_length=128)
    question_property:Property|None=None
    question_attribute:str|None=Field(default=None,strict=True,min_length=1,max_length=128)
    answer_review_claimed:bool=Field(default=False,strict=True)
    _text=field_validator('source_key','version','quote','article','model','question_item_key','question_attribute')(_safe)

    @field_validator('question_id')
    @classmethod
    def canonical_question(cls,value):
        if value is not None and str(UUID(value))!=value:raise ValueError('question_id_invalid')
        return value

    @model_validator(mode='after')
    def source_scope(self):
        if self.kind=='clarification':
            if self.location.kind!='clarification_excerpt':raise ValueError('clarification_location_required')
        elif any(v is not None for v in (self.question_id,self.question_item_key,self.question_property,self.question_attribute)) or self.answer_review_claimed:
            raise ValueError('question_scope_not_applicable')
        if self.kind=='catalogue' and self.location.kind!='catalogue_entry':raise ValueError('catalogue_location_required')
        if self.kind in {'invoice','manufacturer_spec','packing'} and self.location.kind not in {'page_text','extraction_text','cell'}:
            raise ValueError('document_location_required')
        return self


class FactClaim(_Strict):
    property:Property
    attribute:str|None=Field(default=None,strict=True,min_length=1,max_length=128)
    literal:str=Field(strict=True,min_length=1,max_length=512)
    source:SourceClaim
    _text=field_validator('attribute','literal')(_safe)

    @model_validator(mode='after')
    def exact_literal(self):
        if self.literal not in self.source.quote:raise ValueError('literal_not_in_claimed_quote')
        if (self.property=='specification') != (self.attribute is not None):raise ValueError('specification_attribute_required')
        return self


class DescriptionFactsIn(_Strict):
    item:ItemClaim
    facts:list[FactClaim]=Field(max_length=200)

    @field_validator('facts',mode='before')
    @classmethod
    def literal_list(cls,value):
        if type(value) is not list:raise ValueError('facts_list_required')
        return value


def _policy_reasons(item,fact):
    source=fact.source;reasons=[]
    if not source.claimed_current:reasons.append('source_claimed_stale')
    if not source.same_item_review_claimed:reasons.append('same_item_review_claim_missing')
    for key in ('article','model'):
        target=getattr(item,key);candidate=getattr(source,key)
        if target is not None and candidate is not None and target!=candidate:reasons.append(key+'_mismatch')
        # Identifying literals must not contradict their own/target identity.
        if fact.property==key and ((target is not None and target!=fact.literal) or (candidate is not None and candidate!=fact.literal)):
            reasons.append(key+'_literal_mismatch')
    if source.kind=='manufacturer_spec' and (item.model is None or source.model is None or item.model!=source.model):
        reasons.append('exact_nonempty_model_required')
    if source.kind=='catalogue':
        if not source.catalogue_identity_review_claimed:reasons.append('catalogue_identity_review_claim_missing')
        if not source.catalogue_freshness_review_claimed:reasons.append('catalogue_freshness_review_claim_missing')
        if not any(getattr(item,k) is not None and getattr(item,k)==getattr(source,k) for k in ('article','model')):
            reasons.append('catalogue_common_identity_required')
    if source.kind=='clarification':
        if not source.question_id or source.question_item_key!=item.item_key or source.question_property!=fact.property or source.question_attribute!=fact.attribute:
            reasons.append('question_item_property_binding_required')
        if not source.answer_review_claimed:reasons.append('answer_review_claim_missing')
    return sorted(set(reasons))


def evaluate_description_fact_claims(payload):
    """Rank claims under policy; NEVER authenticate or approve their contents."""
    request=DescriptionFactsIn.model_validate(payload)
    normalized=request.model_dump(mode='json')
    if len(json.dumps(normalized,ensure_ascii=False).encode())>MAX_INPUT_BYTES:raise ValueError('description_facts_input_limit')
    candidates=[];seen=set();slots={}
    for fact in request.facts:
        claim=fact.model_dump(mode='json');identity=_digest(claim)
        if identity in seen:raise ValueError('duplicate_fact_claim')
        seen.add(identity);reasons=_policy_reasons(request.item,fact)
        candidate={'fact_id':identity,**claim,'policy_state':'excluded' if reasons else 'candidate_requires_review',
                   'policy_reasons':reasons,'source_evidence_verified':False,'approved':False,'eligible_for_mapping':False}
        candidates.append(candidate);slots.setdefault((fact.property,fact.attribute),[]).append(candidate)
    for key in PROPERTIES:
        if key!='specification':slots.setdefault((key,None),[])
    reports=[]
    for (key,attribute),items in sorted(slots.items()):
        available=[i for i in items if not i['policy_reasons']]
        values=sorted({i['literal'] for i in available})
        reports.append({'property':key,'attribute':attribute,'preferred_source_kind':PREFERRED[key],
            'candidate_fact_ids':sorted(i['fact_id'] for i in available),
            'preferred_fact_ids':sorted(i['fact_id'] for i in available if i['source']['kind']==PREFERRED[key]),
            'excluded_fact_ids':sorted(i['fact_id'] for i in items if i['policy_reasons']),
            'distinct_literals':values,'state':'missing' if not values else 'differing_literals_require_review' if len(values)>1 else 'observed_requires_review',
            'selected_fact_id':None,'approved':False})
    candidates.sort(key=lambda i:i['fact_id'])
    generic=any(i['property']=='name' and not i['policy_reasons'] and re.fullmatch(r'(?:parts?|goods|items?|dalys|prekės)(?:\s+.*)?',i['literal'],re.IGNORECASE) for i in candidates)
    result={'contract_version':1,'policy_version':POLICY_VERSION,'scope':'unverified_description_fact_claims',
        'item':normalized['item'],'candidates':candidates,'properties':reports,
        'warnings':['generic_name_requires_review'] if generic else [],
        'input_fingerprint':_digest({'policy_version':POLICY_VERSION,'item':normalized['item'],
                                   'facts':sorted(normalized['facts'],key=_digest)}),
        'original_name_fact_ids':sorted(i['fact_id'] for i in candidates if i['property']=='name' and i['source']['kind']=='invoice'),
        'proposed_wording':None,'approved_final_text':None,'source_evidence_verified':False,
        'description_sufficiency_assessed':False,'complete':False,'approved':False,'changed':False,
        'eligible_for_mapping':False,'business_rules_checked':False,'ready_for_submission':False,'handoff_available':False}
    result['result_fingerprint']=_digest(result)
    return result
