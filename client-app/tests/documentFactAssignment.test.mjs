import test from 'node:test';
import assert from 'node:assert/strict';
import {assignDocumentFact} from '../src/documentFactAssignment.js';
import {updateGoodsLine,goodsFailure} from '../src/documentRegisterGoods.js';
const id=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`;
function fixture(){
 const row={line_id:id(1),logical_document_id:id(2),description:'Original item',quantity:'10',unit:'kg',line_amount:'10',currency:'EUR',
  origin:null,hs_code:null,net_weight:'2',gross_weight:'3',mass_unit:'kg',packages:[{package_id:'P1',type_code:'PX',count:1}],
  packing_allocation:{version:1,source_sha256:'a'.repeat(64)},field_provenance:{},manual_reason:'Existing packing unit review'};
 const state={can_edit:true,source_current:true,revision:2,registry_revision:2,source_fingerprint:'b'.repeat(64),lines:[row],confirmed_invoices:[{logical_id:id(2)}]};
 state.document_fact_proposals={version:'document_fact_allocation_v1',goods_revision:2,registry_revision:2,source_fingerprint:state.source_fingerprint,candidates:[
  {candidate_id:'c'.repeat(64),field:'origin',value:'LT',source_logical_id:id(3),role:'veterinary_section1.5_country_of_origin',classification_verified:false,
   evidence:{document_id:5,source_sha256:'d'.repeat(64),page:1,start:10,end:19,raw_value:'Lithuania'}},
  {candidate_id:'e'.repeat(64),field:'hs_code',value:'02071470',source_logical_id:id(4),role:'cmr_box10_printed_statistical_code',classification_verified:false,
   evidence:{document_id:6,source_sha256:'f'.repeat(64),page:1,start:20,end:28,raw_value:'02071470'}}]};return state;
}
function assign(state,lines,field='origin',changes={}){return assignDocumentFact({state,lines,candidateId:state.document_fact_proposals.candidates.find(c=>c.field===field).candidate_id,targetLineId:id(1),reviewed:true,reason:'Original explicitly associated with selected invoice item',...changes})}
test('explicit target and review required even with one saved invoice item',()=>{
 const s=fixture();assert.throws(()=>assign(s,s.lines,'origin',{targetLineId:''}));assert.throws(()=>assign(s,s.lines,'origin',{reviewed:false}));assert.throws(()=>assign(s,s.lines,'origin',{reason:''}));
 assert.equal(s.lines[0].origin,null);
});
test('two distinct source facts enrich only selected empty fields and preserve packing',()=>{
 const s=fixture(),before=structuredClone(s);let lines=assign(s,s.lines);lines=assign(s,lines,'hs_code');
 assert.equal(lines[0].origin,'LT');assert.equal(lines[0].hs_code,'02071470');assert.equal(lines[0].document_fact_allocations.length,2);
 assert.equal(lines[0].document_fact_allocations[1].classification_verified,false);
 assert.deepEqual(lines[0].packing_allocation,s.lines[0].packing_allocation);assert.equal(lines[0].manual_reason,s.lines[0].manual_reason);assert.deepEqual(s,before);
});
test('existing values, stale revisions and unfinished business input are never overwritten',()=>{
 const s=fixture();let changed=structuredClone(s.lines);changed[0].origin='UZ';assert.throws(()=>assign(s,changed));
 for(const name of ['description','quantity','logical_document_id','net_weight','line_amount','currency']){
  changed=structuredClone(s.lines);changed[0][name]='Other';assert.throws(()=>assign(s,changed));
 }
 const stale=fixture();stale.document_fact_proposals.goods_revision=1;assert.throws(()=>assign(stale,stale.lines));
});
test('manual edits clear fact attestations and do not carry them to a different item',()=>{
 const s=fixture();const row=assign(s,s.lines)[0];const different=updateGoodsLine(row,'description','Changed product');
 assert.equal(different.document_fact_allocations,undefined);assert.equal(different.packing_allocation,undefined);
 const manual=updateGoodsLine(row,'origin','UZ');assert.equal(manual.document_fact_allocations,undefined);assert.equal(manual.field_provenance.origin,undefined);
});
test('a definitive stale fact refusal clears only a first request with no unknown outcome',()=>{
 const cause={status:409,detail:'document_goods_fact_allocation_changed'},pending={uncertain:false};
 assert.equal(goodsFailure(pending,cause),null);
 assert.equal(goodsFailure({...pending,uncertain:true},cause).uncertain,true);
});
