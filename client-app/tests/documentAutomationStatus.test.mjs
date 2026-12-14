import test from 'node:test';
import assert from 'node:assert/strict';
import {documentAutomationStatus as status} from '../src/documentAutomationStatus.js';
const a=()=>({contract_version:1,draft_id:2,enabled:true,jobs:[]});
const d=()=>({contract_version:1,draft_id:2,worker_enabled:true,worker_ready:true,source_current:true,targets:[]});
test('empty queue means idle, not disabled or a real inference',()=>{
 const s=status(a(),d(),2);assert.equal(s.attachments.enabled,true);assert.equal(s.attachments.pending,0);assert.equal(s.descriptions.lastInvocation,null);
});
test('unready role and disabled worker remain distinct',()=>{
 const v=d();v.worker_ready=false;let s=status(a(),v,2);assert.equal(s.descriptions.enabled,true);assert.equal(s.descriptions.ready,false);
 v.worker_enabled=false;assert.equal(status(a(),v,2).descriptions.enabled,false);
});
test('stale jobs never count as pending current work',()=>{
 const v=a();v.jobs=[{source_current:false,state:'running'},{source_current:true,state:'needs_review'}];
 const s=status(v,d(),2);assert.equal(s.attachments.pending,0);assert.equal(s.attachments.stale,1);assert.equal(s.attachments.needsReview,1);
});
test('only explicit recorded model invocation is evidence; dates use chronological order',()=>{
 const v=d();v.targets=[{proposal:{recorded_at:'2026-11-03T01:00:00+02:00',identity:{model_invoked:false}}},
 {proposal:{recorded_at:'2026-11-02T22:43:00Z',current:true,identity:{model_invoked:true,model:'14B'}}}];
 assert.equal(status(a(),v,2).descriptions.lastInvocation.model,'14B');
});
test('foreign draft or incomplete contract is rejected',()=>{
 assert.throws(()=>status({...a(),draft_id:22},d(),2));assert.throws(()=>status(a(),{},2));
});

test('current missing-policy response and copy review are separate; history is excluded from evidence counts',()=>{
 const diag={scope:'attachment_preparation_proposals',adapter_status:'validated_proposals',response_validated:true,
 model_identity:{provider:'local',model:'4B',version:'v1'},selection_status:'workflow_policy_missing',
 document_types_without_rule:['invoice'],evidence_scope:'excerpt_only',legal_obligations_verified:false,requires_review:true,can_send:false};
 const v=a();v.jobs=[{source_current:true,state:'needs_review',ai_assessment:diag},{source_current:false,state:'needs_review',ai_assessment:diag}];
 const result=status(v,d(),2).attachments;
 assert.equal(result.validatedResponses,1);assert.equal(result.policyMissing,1);assert.equal(result.needsReview,1);assert.equal(result.stale,1);
});
