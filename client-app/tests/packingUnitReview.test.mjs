import test from 'node:test';
import assert from 'node:assert/strict';
import {packingAssignment,packingBinding,packingUnitBinding} from '../src/packingAssignment.js';
import {updateGoodsLine,goodsSaveRequest} from '../src/documentRegisterGoods.js';

test('two independent source-bound unit observations preserve the original kr citation',()=>{
 const value=fixture(),a=value.proposal.analysis;
 a.issues=[];a.totals.mass_unit='kg';a.totals.package_count={value:2};
 for(const name of ['net_weight','gross_weight'])a.totals[name]={...a.totals[name],matches:true,
  printed:{...a.printed_total_observation.fields[name],unit_evidence:{raw_value:'kr'},
   unit_corroboration:{kind:'unit',reads:[7,8].map(psm=>({psm,text:'кг',minimum_confidence:74,mean_confidence:80}))}}};
 value.proposal.unitReviewed=false;value.proposal.reviewedBinding=packingBinding(value.proposal)+':'+a.review_fingerprint;
 const before=structuredClone(value);const lines=packingAssignment(value);
 assert.equal(lines[0].mass_unit,'kg');assert.equal(lines[0].packages.length,2);assert.deepEqual(value,before);
 a.totals.net_weight.printed.unit_corroboration.reads[1].minimum_confidence=69.999;
 assert.throws(()=>packingAssignment(value));
 a.totals.net_weight.printed.unit_corroboration.reads[1].minimum_confidence=74;
 a.totals.net_weight.printed.unit_corroboration.reads[1].text='KT';
 assert.throws(()=>packingAssignment(value));
});

function fixture(){
 const line={line_id:'11111111-1111-4111-8111-111111111111',logical_document_id:'22222222-2222-4222-8222-222222222222',
  description:'Original INV goods',line_amount:'1',currency:'EUR',origin:null,hs_code:null,net_weight:'1800',mass_unit:'kg',
  field_provenance:{},manual_reason:'Existing original INV review'};
 const evidence=value=>({document_id:1,page:1,start:1,end:2,raw_value:value});
 const analysis={scope:'packing_review',contract_version:1,can_apply:false,can_send:false,source_sha256:'a'.repeat(64),
  review_fingerprint:'b'.repeat(64),logical_document_id:'33333333-3333-4333-8333-333333333333',page_start:1,page_end:1,
  rows:['139','140'].map((id,index)=>({row_id:id,package_id:id,issues:[],net_weight:'900',gross_weight:'930.125',
   net_components:[{value:'900',evidence:evidence('900')}],gross_components:[{value:'930.125',evidence:evidence('930,125')}]})),
  totals:{package_count:null,mass_unit:null,net_weight:{calculated:'1800',printed:null,matches:null},gross_weight:{calculated:'1860.25',printed:null,matches:null}},
  issues:[{code:'packing_summary_missing_or_ambiguous'},{code:'packing_mass_unit_requires_review'}],
  printed_total_observation:{page:1,package_count:{value:2},fields:{net_weight:{value:'1800',evidence:evidence('1800')},gross_weight:{value:'1860.25',evidence:evidence('1860.25')}},mass_unit:null,requires_unit_review:true}};
 const state={can_edit:true,revision:1,registry_revision:1,source_fingerprint:'c'.repeat(64),lines:[line],confirmed_invoices:[{logical_id:line.logical_document_id}]};
 const proposal={analysis,source_fingerprint:state.source_fingerprint,registry_revision:1,goods_revision:1,
  targetLineId:line.line_id,typeCode:'PX',reason:'All physical pallets reviewed',reviewed:true,
  unitReviewed:true,unitReason:'Printed kg visually confirmed on original',link_revision:1,link_receipt_sha256:'d'.repeat(64)};
 proposal.reviewedBinding=packingBinding(proposal)+':'+analysis.review_fingerprint;
 proposal.unitReviewBinding=packingUnitBinding(proposal);
 return {state,lines:structuredClone(state.lines),proposal};
}

test('separate manual kg review preserves original OCR and creates source-bound evidence',()=>{
 const value=fixture(),before=structuredClone(value);
 const result=packingAssignment(value);
 assert.deepEqual(value,before);assert.equal(result[0].gross_weight,'1860.25');assert.equal(result[0].mass_unit,'kg');
 assert.equal(result[0].packages.length,2);assert.equal(result[0].packing_allocation.unit_reviewed,true);
 assert.equal(result[0].packing_allocation.link_receipt_sha256,value.proposal.link_receipt_sha256);
 assert.equal(value.proposal.analysis.rows[0].gross_components[0].evidence.raw_value,'930,125');
 assert.equal(value.proposal.analysis.totals.mass_unit,null);
});

test('unknown OCR unit cannot pass through the broad all-pallet checkbox alone',()=>{
 const value=fixture();value.proposal.unitReviewed=false;
 assert.throws(()=>packingAssignment(value));assert.equal(value.lines[0].gross_weight,undefined);
});

test('clear source kg keeps the existing assignment path without a manual-unit decision',()=>{
 const value=fixture(),a=value.proposal.analysis;
 a.issues=[];a.totals.mass_unit='kg';a.totals.package_count={value:2};
 for(const name of ['net_weight','gross_weight'])a.totals[name]={...a.totals[name],matches:true,
  printed:{...a.printed_total_observation.fields[name],unit_evidence:{raw_value:'kg'}}};
 delete a.printed_total_observation;
 value.proposal.unitReviewed=false;delete value.proposal.unitReason;delete value.proposal.unitReviewBinding;
 delete value.proposal.link_revision;delete value.proposal.link_receipt_sha256;
 value.proposal.reviewedBinding=packingBinding(value.proposal)+':'+a.review_fingerprint;
 const result=packingAssignment(value);
 assert.equal(result[0].mass_unit,'kg');assert.equal(result[0].packages.length,2);
 assert.equal(result[0].packing_allocation,undefined);
});

test('stale unit source target link reason or analysis binding is rejected',()=>{
 for(const mutate of [p=>p.link_revision++,p=>p.analysis.review_fingerprint='f'.repeat(64),
  p=>p.unitReason='Changed original review',p=>p.link_receipt_sha256='e'.repeat(64)]){
  const value=fixture();mutate(value.proposal);assert.throws(()=>packingAssignment(value));
 }
});

test('manual kg cannot bypass missing rows, printed count, masses or contradictory cells',()=>{
 for(const mutate of [a=>a.rows.pop(),a=>a.printed_total_observation.package_count.value=3,
  a=>a.rows[0].gross_weight=null,a=>a.rows[0].issues.push('uncertain'),
  a=>a.printed_total_observation.fields.gross_weight.value='1801']){
  const value=fixture();mutate(value.proposal.analysis);assert.throws(()=>packingAssignment(value));
 }
});

test('existing goods save retains manual evidence, editing invalidates its old decision',()=>{
 const value=fixture(),lines=packingAssignment(value);
 const payload=goodsSaveRequest({state:value.state,lines,totals:[{logical_document_id:lines[0].logical_document_id,currency:'EUR',goods_total:'1'}],
  reviewed:true,reason:'Explicit original review',requestId:'44444444-4444-4444-8444-444444444444'});
 assert.deepEqual(payload.lines[0].packing_allocation,lines[0].packing_allocation);
 assert.equal(updateGoodsLine(lines[0],'gross_weight','1900').packing_allocation,undefined);
 assert.equal(lines[0].packing_allocation.unit_reviewed,true);
});
