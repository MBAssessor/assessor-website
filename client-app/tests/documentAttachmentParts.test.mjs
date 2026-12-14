import test from 'node:test';
import assert from 'node:assert/strict';
import { attachmentCopyUrl, attachmentJobPending, attachmentJobsResponse } from '../src/documentAttachmentJobs.js';
const id='12345678-1234-4234-8234-123456789abc';
function value() { return {contract_version:1,draft_id:22,source_fingerprint:'a'.repeat(64),registry_revision:4,
  enabled:true,requires_review:true,can_send:false,operation_receipt:null,operation_receipts:[],jobs:[{
    job_id:id,document_id:58,candidate_id:'b'.repeat(64),document_kind:'invoice',pages:[1,2,3],state:'needs_review',reason:null,
    source_current:true,copy_available:true,output_sha256:'c'.repeat(64),output_size:2000000,requires_review:true,can_send:false,
    copy_profile:'page_parts_2500k_v1',parts:[{part_number:1,part_count:2,pages:[1,2],size:1000000,sha256:'d'.repeat(64)},
      {part_number:2,part_count:2,pages:[3],size:1000000,sha256:'e'.repeat(64)}]}]}; }
test('linked parts cover the original pages once and produce fixed same-origin URLs',()=>{
  assert.equal(attachmentJobsResponse(value(),22).jobs[0].parts.length,2);
  assert.equal(attachmentCopyUrl(22,id,2),`/api/admin/order_drafts/22/document_register/attachment_jobs/${id}/copy?part=2`);
  for(const bad of [0,21,true,'1','../original'])assert.throws(()=>attachmentCopyUrl(22,id,bad));
});
test('missing, duplicated, shuffled or oversized parts are rejected',()=>{
  for(const change of [j=>j.parts[1].pages=[2],j=>j.parts[0].pages=[2,1],j=>j.parts.pop(),
      j=>j.parts[0].size=2500001,j=>j.parts[0].part_number=2,j=>j.parts=[],j=>delete j.parts]){
    const v=value();change(v.jobs[0]);assert.throws(()=>attachmentJobsResponse(v,22));
  }
});
test('an uncertain request keeps its profile in the immutable original body',()=>{
  const pending=attachmentJobPending(22,id,'a'.repeat(64),'page_parts_2500k_v1');
  assert.equal(JSON.parse(pending.body).copy_profile,'page_parts_2500k_v1');
  assert.ok(Object.isFrozen(pending));
});
