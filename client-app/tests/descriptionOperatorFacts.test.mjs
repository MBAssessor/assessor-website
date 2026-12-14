import test from 'node:test';
import assert from 'node:assert/strict';
import {customsDescriptionRequest,customsDescriptionState,customsDescriptionFailure} from '../src/goodsCustomsDescription.js';

const hash='a'.repeat(64),uuid='00000000-0000-4000-8000-000000000001';
const target=()=>({target_id:'line:one',target_kind:'line',line_ids:['one'],context_sha256:hash,
  original_description:'Frozen chicken broiler wings, not classified',status:'not_generated',partial_preview_only:true});
const state=t=>({contract_version:1,draft_id:2,revision:3,registry_revision:2,goods_revision:2,max_length:280,
  enabled:true,source_current:true,targets:[t]});
const facts=()=>({wing_form:'parts',note:'Operator confirms parts only.',source_reference:'Customer clarification in the local review.'});
const request=(changes={})=>{const t=target();return customsDescriptionRequest({state:state(t),target:t,
  action:'clarify',description:facts(),reviewed:true,requestId:uuid,...changes});};

test('clarification uses exact CAS context and no client identity or source hashes',()=>{
  const req=request(),payload=JSON.parse(req.body);
  assert.equal(payload.wing_form,'parts');assert.equal(payload.expected_revision,3);
  assert.equal(payload.expected_registry_revision,2);assert.equal(payload.expected_goods_revision,2);
  assert.equal(payload.context_sha256,hash);assert.equal(payload.reviewed,true);
  assert.deepEqual(Object.keys(payload).sort(),['request_id','target_id','context_sha256','expected_revision',
    'expected_registry_revision','expected_goods_revision','wing_form','note','source_reference','reviewed'].sort());
  assert.equal(customsDescriptionFailure(req,{status:503},false).body,req.body);
});

test('no implicit cut form, absent review, unknown form or blank source',()=>{
  for(const patch of [{wing_form:''},{wing_form:'boneless'},{source_reference:''},{note:'x'}])
    assert.throws(()=>request({description:{...facts(),...patch}}));
  assert.throws(()=>request({reviewed:false}));
  const t={...target(),target_kind:'group',line_ids:['one','two']};
  assert.throws(()=>request({target:t,state:state(t)}));
});

test('partial preview cannot become a final confirmation',()=>{
  assert.throws(()=>request({action:'confirm',description:'Sparnelių dalys, sušaldytos.'}),/dalinio aprašymo/);
});

test('new provenance response retains exact original and rejects malformed current facts',()=>{
  const t=target();t.operator_fact_review={wing_form:'parts',current:true,receipt_sha256:hash,
    actor_id:1,source_reference:'Customer clarification',note:'Operator review only'};
  assert.equal(customsDescriptionState(state(t),2).targets[0].original_description,t.original_description);
  for(const patch of [{wing_form:'unknown'},{current:'yes'},{actor_id:0},{receipt_sha256:'bad'}]){
    const broken={...t,operator_fact_review:{...t.operator_fact_review,...patch}};
    assert.throws(()=>customsDescriptionState(state(broken),2));
  }
});

test('supplier label omission requires explicit selection; absent stays absent for legacy replay',()=>{
  assert.equal(Object.hasOwn(JSON.parse(request().body),'qualifier_disposition'),false);
  const req=request({description:{...facts(),qualifier_disposition:'omit_supplier_label'}});
  assert.equal(JSON.parse(req.body).qualifier_disposition,'omit_supplier_label');
  assert.equal(customsDescriptionFailure(req,{status:503},false).body,req.body);
  for(const value of [null,'','unknown','omit_all','boneless',true])
    assert.throws(()=>request({description:{...facts(),qualifier_disposition:value}}));
});
