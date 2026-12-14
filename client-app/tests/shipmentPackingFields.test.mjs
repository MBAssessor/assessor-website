import test from 'node:test';
import assert from 'node:assert/strict';
import {newShipmentFields,importShipmentFieldProposals,shipmentApplyRequest} from '../src/documentShipment.js';
const id=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`;
const sha='a'.repeat(64);
function state(){
 const s={contract_version:1,scope:'document_register_shipment',draft_id:2,revision:1,registry_revision:2,goods_revision:2,
  source_fingerprint:sha,source_current:true,current:true,history:[],ready_for_submission:false,handoff_available:false,
  registry_documents:[{logical_id:id(1),document_id:6,confirmed:true,page_start:2,page_end:3,document_kind:'invoice'},
   {logical_id:id(3),document_id:6,confirmed:true,page_start:6,page_end:8,document_kind:'packing_list'}],
  goods:{draft_id:2,lines:[{line_id:id(2),logical_document_id:id(1),description:'Original goods',line_amount:'11000',currency:'EUR'}],
   invoice_totals:[],source_current:true,can_apply:false,ready_for_submission:false,report:{arithmetic_consistent:true}}};
 const allocation={goods_revision:2,link_revision:1,link_receipt_sha256:sha,packing_review_fingerprint:sha,
  manual_unit_decision_sha256:sha,line_ids:[id(2)]};
 s.field_proposals={version:'shipment_field_proposals_v2',proposal_fingerprint:sha,requires_review:true,can_apply:false,can_send:false,
  binding:{source_fingerprint:sha,registry_revision:2,goods_revision:2,shipment_revision:1,line_ids:[id(2)]},todo:[],
  fields:[['gross_weight','21588'],['package_count','32']].map(([field,value])=>({field,value,logical_document_id:id(3),page:8,
   reason:'Programos pasiūlymas pagal aktualų dokumentą',candidate_id:'b'.repeat(64),requires_review:true,
   scope:'whole_selected_goods_from_explicit_packing_allocation',allocation_binding:structuredClone(allocation),
   evidence:{document_id:6,source_sha256:'c'.repeat(64),page:8,start:0,end:value.length,raw_value:value}}))};
 return s;
}

test('fresh packing gross and physical count import with p8 citations and exact program binding',()=>{
 const s=state(),before=structuredClone(s),r=importShipmentFieldProposals(newShipmentFields(),s);
 assert.equal(r.fields.find(f=>f.field==='gross_weight').value,'21588');
 assert.equal(r.fields.find(f=>f.field==='package_count').value,'32');
 assert.equal(r.fields.find(f=>f.field==='gross_weight').logical_document_id,id(3));
 assert.equal(r.fields.find(f=>f.field==='gross_weight').page,8);assert.deepEqual(s,before);
 const request=shipmentApplyRequest({state:s,draftId:2,lineIds:r.lineIds,fields:r.fields,reviewed:true,
  reason:'Original totals and saved physical allocation reviewed',requestId:id(9)});
 assert.equal(request.fields.length,2);assert.equal(request.fields[0].automatic_candidate.proposal_fingerprint,sha);
});

test('packing candidate cannot replace original INV fields or claim invoice as physical source',()=>{
 for(const mutate of [s=>s.field_proposals.fields[0].field='currency',
  s=>s.field_proposals.fields[0].logical_document_id=id(1),s=>s.field_proposals.fields[0].page=2]){
  const s=state();mutate(s);assert.throws(()=>importShipmentFieldProposals(newShipmentFields(),s));
 }
});

test('stale manual allocation proof, old v1 or incomplete selected scope fails closed',()=>{
 for(const mutate of [s=>s.field_proposals.fields[0].allocation_binding.goods_revision++,
  s=>delete s.field_proposals.fields[0].allocation_binding.manual_unit_decision_sha256,
  s=>s.field_proposals.version='shipment_field_proposals_v1',
  s=>s.field_proposals.fields[0].allocation_binding.line_ids.push(id(99))]){
  const s=state();mutate(s);assert.throws(()=>importShipmentFieldProposals(newShipmentFields(),s));
 }
 assert.throws(()=>importShipmentFieldProposals(newShipmentFields(),state(),[id(99)]));
});

test('existing mass/count values, manual source and unfinished input remain intact',()=>{
 for(const patch of [{value:'19000'},{logical_document_id:id(3)},{reason:'Unfinished review'},{enabled:true}]){
  const rows=newShipmentFields();Object.assign(rows.find(f=>f.field==='gross_weight'),patch);
  const before=structuredClone(rows),r=importShipmentFieldProposals(rows,state());
  assert.deepEqual(r.fields.find(f=>f.field==='gross_weight'),before.find(f=>f.field==='gross_weight'));
 }
});
