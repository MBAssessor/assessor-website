import test from 'node:test';
import assert from 'node:assert/strict';
import {massApplyPayload,validMassApply,massWriteNotice} from '../src/massApplyReview.js';
const sha='a'.repeat(64),next='b'.repeat(64),id='12345678-1234-4234-8234-123456789abc';
const pf={record_id:1,dataset_id:2,version_no:2,dataset_sha256:sha,fingerprint:sha};
const journal={revision:1,line_evidence_fingerprint:sha};
const placement={receipt_sha256:sha,observation_id:sha,target_goods_item_number:1,
 reviewed_mass_unit:true,reviewed_correspondence:true,reason:'Sutikrinta su originalu'};
function proposal(){
 const choice={receipt_sha256:sha,observation_id:sha,candidate_id:sha,field:'net_weight',cell_kind:'literal',
  raw_value:'1,25',decimal_value:'1.25',notation:'decimal_comma',context:{mass_unit:'kg'},
  source:{document_id:7,original_sha256:sha,artifact_sha256:sha,location:{kind:'xlsx',sheet:'Invoice',row:2}},coordinate:'D2'};
 const {receipt_sha256,...source}=structuredClone(choice);
 return {contract_version:1,scope:'saved_draft_goods_mass_proposal',record_id:1,dataset_id:2,dataset_sha256:sha,
  preflight_fingerprint:sha,catalog_sha256:sha,line_evidence_fingerprint:sha,line_choices_revision:1,
  proposal_fingerprint:sha,state:'proposed',changed:false,eligible_for_mapping:false,business_rules_checked:false,
  ready_for_submission:false,handoff_available:false,target_options:[{goods_item_number:1,path:'/Declaration/GoodsShipment[1]/GoodsItem[1]',description:'Item'}],
  current_choices:[choice],placements:[{...placement,current_value:'',source,assessment:{status:'proposed',diagnostics:[],
   proposed_value:'1.25',unit:'kg',target_path:'IE515.Declaration.GoodsShipment.GoodsItem.netMass',eligible_for_mapping:false,ready_for_submission:false,handoff_available:false}}]};
}
function result(){return {record_id:1,source_dataset_id:2,dataset_id:3,version_no:3,dataset_sha256:next,
 preflight_fingerprint:next,changed:true,replayed:false,template_review_required:true,
 business_rules_checked:false,ready_for_submission:false,handoff_available:false};}
test('Apply binds reviewed proposal without accepting a mass value from UI',()=>{
 const v=proposal(),before=structuredClone(v),p=massApplyPayload(pf,journal,v,placement,true,id);
 assert.equal(p.request_id,id);assert.equal(p.expected_proposal_fingerprint,sha);
 assert.deepEqual(p.placements,[placement]);assert.equal('decimal_value' in p.placements[0],false);
 assert.deepEqual(v,before);assert.deepEqual(massApplyPayload(pf,journal,v,placement,true,id),p);
});
test('missing explicit final review and invalid UUID cannot Apply',()=>{
 for(const review of [false,1,'true',null]) assert.throws(()=>massApplyPayload(pf,journal,proposal(),placement,review,id));
 for(const uuid of [id.toUpperCase(),'bad',null]) assert.throws(()=>massApplyPayload(pf,journal,proposal(),placement,true,uuid));
});
test('blocked, equal-only, substituted or stale previews cannot Apply',()=>{
 for(const mutate of [v=>v.state='blocked',v=>v.placements[0].assessment.status='already_present',
  v=>v.placements[0].source.decimal_value='9',v=>v.dataset_id=99,v=>v.line_choices_revision=9,
  v=>v.ready_for_submission=true,v=>v.placements[0].reviewed_correspondence=false]){
  const v=proposal();mutate(v);assert.throws(()=>massApplyPayload(pf,journal,v,placement,true,id));
 }
});
test('equal-only provenance binding requires explicit separate operation',()=>{
 const v=proposal();v.placements[0].assessment.status='already_present';v.placements[0].current_value='+01.2500';
 assert.throws(()=>massApplyPayload(pf,journal,v,placement,true,id));
 const p=massApplyPayload(pf,journal,v,placement,true,id,'rebind');
 assert.equal(p.reviewed_placements,true);assert.equal('decimal_value' in p.placements[0],false);
 assert.throws(()=>massApplyPayload(pf,journal,proposal(),placement,true,id,'rebind'));
 assert.throws(()=>massApplyPayload(pf,journal,v,placement,false,id,'rebind'));
 assert.throws(()=>massApplyPayload(pf,journal,v,placement,true,id,'unknown'));
});
test('committed and exact replay responses have the same version semantics',()=>{
 const v=result();assert.equal(validMassApply(v,pf),true);v.changed=false;v.replayed=true;
 assert.equal(validMassApply(v,pf),true);
});
test('pending or lost reply never claims declaration data were unchanged',()=>{
 assert.match(massWriteNotice(true),/dar nepatvirtintas/);
 assert.ok(!massWriteNotice(true).includes('duomenys nepakeisti'));
 assert.match(massWriteNotice(false),/duomenys nepakeisti/);
});
test('wrong target, old version, invalid digest or approval flags reject success',()=>{
 for(const mutate of [v=>v.record_id=9,v=>v.source_dataset_id=9,v=>v.dataset_id=2,v=>v.version_no=2,
  v=>v.version_no=4,v=>v.dataset_sha256=sha,v=>v.dataset_sha256='x',v=>v.preflight_fingerprint=null,
  v=>v.changed=false,v=>v.replayed=true,v=>v.template_review_required=false,
  v=>v.business_rules_checked=true,v=>v.ready_for_submission=true,v=>v.handoff_available=true]){
  const v=result();mutate(v);assert.equal(validMassApply(v,pf),false);
 }
 assert.equal(validMassApply(null,pf),false);assert.equal(validMassApply(result(),{...pf,version_no:'2'}),false);
});
