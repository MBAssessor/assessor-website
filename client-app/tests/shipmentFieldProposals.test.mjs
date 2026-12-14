import test from 'node:test';
import assert from 'node:assert/strict';
import {newShipmentFields,importShipmentFieldProposals,shipmentApplyRequest} from '../src/documentShipment.js';
const id=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`;
const sha='a'.repeat(64);
function state(){
  const s={contract_version:1,scope:'document_register_shipment',draft_id:2,revision:0,registry_revision:2,goods_revision:1,
    source_fingerprint:sha,source_current:true,current:false,history:[],ready_for_submission:false,handoff_available:false,
    registry_documents:[{logical_id:id(1),document_id:6,confirmed:true,page_start:2,page_end:3,document_kind:'invoice'}],
    goods:{draft_id:2,lines:[{line_id:id(2),logical_document_id:id(1),description:'Original product',line_amount:'11000',currency:'EUR'}],
      invoice_totals:[],source_current:true,can_apply:false,ready_for_submission:false,report:{arithmetic_consistent:true}}};
  s.field_proposals={version:'shipment_field_proposals_v1',proposal_fingerprint:sha,requires_review:true,can_apply:false,can_send:false,
    binding:{source_fingerprint:sha,registry_revision:2,goods_revision:1,shipment_revision:0,line_ids:[id(2)]},todo:[],
    fields:[{field:'currency',value:'EUR',logical_document_id:id(1),page:2,reason:'Programos pasiūlymas pagal aktualų dokumentą',
      candidate_id:'b'.repeat(64),requires_review:true,evidence:{document_id:6,source_sha256:'c'.repeat(64),page:2,start:0,end:3,raw_value:'EUR'}}]};
  return s;
}
test('initial empty fields receive exact program values and source binding without Apply',()=>{
  const s=state(),before=structuredClone(s);const r=importShipmentFieldProposals(newShipmentFields(),s);
  const field=r.fields.find(f=>f.field==='currency');assert.equal(field.value,'EUR');assert.equal(field.enabled,true);
  assert.equal(field.automatic_candidate.candidate_id,'b'.repeat(64));assert.deepEqual(r.lineIds,[id(2)]);
  assert.equal(r.changed,true);assert.deepEqual(s,before);
  assert.equal(r.fields.find(f=>f.field==='incoterm_place').value,'');
});
test('manual text, chosen document and an existing automatic input are never overwritten',()=>{
  for(const patch of [{value:'USD'},{logical_document_id:id(1)},{reason:'My unfinished note'},{enabled:true}]){
    const fields=newShipmentFields();Object.assign(fields[0],patch);const before=structuredClone(fields);
    const r=importShipmentFieldProposals(fields,state());assert.deepEqual(r.fields,before);assert.equal(r.changed,false);
  }
});
test('stale source revisions, unconfirmed documents and partial line scopes fail closed',()=>{
  for(const mutate of [s=>s.field_proposals.binding.goods_revision++,s=>s.field_proposals.binding.registry_revision++,
    s=>s.field_proposals.binding.source_fingerprint='f'.repeat(64),s=>s.registry_documents[0].confirmed=false]){
    const s=state();mutate(s);assert.throws(()=>importShipmentFieldProposals(newShipmentFields(),s));
  }
  assert.throws(()=>importShipmentFieldProposals(newShipmentFields(),state(),[id(99)]));
});
test('program binding is included only for program fields; operator review still required',()=>{
  const s=state(),r=importShipmentFieldProposals(newShipmentFields(),s);
  const args={state:s,draftId:2,lineIds:r.lineIds,fields:r.fields,reviewed:true,reason:'Operator checked shipment',requestId:id(9)};
  const request=shipmentApplyRequest(args);assert.equal(request.fields[0].automatic_candidate.proposal_fingerprint,sha);
  assert.throws(()=>shipmentApplyRequest({...args,reviewed:false}));
  const manual={...r.fields[0],automatic_candidate:undefined};
  assert.equal('automatic_candidate' in shipmentApplyRequest({...args,fields:[manual]}).fields[0],false);
});
