import test from 'node:test';
import assert from 'node:assert/strict';
import {newShipmentFields,importShipmentFieldProposals,shipmentApplyRequest} from '../src/documentShipment.js';
const id=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`,sha='a'.repeat(64);
function state(){
 const s={contract_version:1,scope:'document_register_shipment',draft_id:2,revision:1,registry_revision:2,goods_revision:3,
  source_fingerprint:sha,source_current:true,current:true,history:[],ready_for_submission:false,handoff_available:false,
  registry_documents:[{logical_id:id(1),document_id:6,confirmed:true,page_start:2,page_end:3,document_kind:'invoice'},
   {logical_id:id(3),document_id:6,confirmed:true,page_start:1,page_end:1,document_kind:'cmr'}],
  goods:{draft_id:2,lines:[{line_id:id(2),logical_document_id:id(1),description:'Original goods',line_amount:'11000',currency:'EUR'}],
   invoice_totals:[],source_current:true,can_apply:false,ready_for_submission:false,report:{arithmetic_consistent:true}}};
 s.field_proposals={version:'shipment_field_proposals_v2',proposal_fingerprint:sha,requires_review:true,can_apply:false,can_send:false,
  binding:{source_fingerprint:sha,registry_revision:2,goods_revision:3,shipment_revision:1,line_ids:[id(2)]},todo:[],
  fields:[{field:'incoterm_place',value:'Vilnius',logical_document_id:id(3),page:1,reason:'Current CMR original source proposal',
   candidate_id:sha,requires_review:true,scope:'whole_selected_invoice_from_cmr_box5_reference',
   evidence:{document_id:6,source_sha256:sha,page:1,start:0,end:7,raw_value:'Vilnius'},
   cmr_binding:{source_fingerprint:sha,registry_revision:2,goods_revision:3,matched_invoice_logical_id:id(1),
    role:'cmr_box15_named_delivery_place',invoice_reference_sha256:sha,layout_evidence_sha256:sha,invoice_incoterm_candidate_id:sha,
    relationship_evidence:{document_id:6,source_sha256:sha,page:1,start:8,end:18,raw_value:'AVP6953836'}}}]};
 return s;
}
test('CMR15 place keeps original citation and fresh candidate on reviewed Apply request',()=>{
 const s=state(),r=importShipmentFieldProposals(newShipmentFields(),s),place=r.fields.find(f=>f.field==='incoterm_place');
 assert.equal(place.value,'Vilnius');assert.equal(place.logical_document_id,id(3));assert.equal(place.page,1);
 assert.equal(r.fields.find(f=>f.field==='vehicle').value,'');
 Object.assign(r.fields.find(f=>f.field==='incoterm'),{enabled:true,value:'FCA',logical_document_id:id(1),page:2,reason:'Independent invoice FCA reviewed'});
 const body=shipmentApplyRequest({state:s,draftId:2,lineIds:r.lineIds,fields:r.fields,reviewed:true,reason:'Current original reviewed',requestId:id(9)});
 assert.equal(body.fields.find(f=>f.field==='incoterm_place').automatic_candidate.candidate_id,sha);
});
test('CMR role cannot replace invoice fields or mismatched selected invoice source',()=>{
 for(const mutate of [s=>s.field_proposals.fields[0].field='currency',s=>s.field_proposals.fields[0].logical_document_id=id(1),
  s=>s.field_proposals.fields[0].cmr_binding.matched_invoice_logical_id=id(99),
  s=>s.field_proposals.fields[0].cmr_binding.role='cmr_box25_departure_registration',
  s=>s.field_proposals.fields[0].cmr_binding.goods_revision++,s=>s.field_proposals.version='shipment_field_proposals_v1']){
  const s=state();mutate(s);assert.throws(()=>importShipmentFieldProposals(newShipmentFields(),s));
 }
});
test('unfinished place input remains intact',()=>{
 const rows=newShipmentFields(),place=rows.find(f=>f.field==='incoterm_place');place.value='My unfinished value';
 assert.deepEqual(importShipmentFieldProposals(rows,state()).fields.find(f=>f.field==='incoterm_place'),place);
});
