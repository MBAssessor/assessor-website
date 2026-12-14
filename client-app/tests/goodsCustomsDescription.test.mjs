import test from 'node:test';
import assert from 'node:assert/strict';
import {customsDescriptionState,customsDescriptionTarget,customsDescriptionRequest,customsDescriptionReceipt,customsDescriptionFailure,customsDescriptionLength,customsDescriptionText,customsDescriptionGeneration} from '../src/goodsCustomsDescription.js';
const uuid=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`,hash='a'.repeat(64);
const target=()=>({target_id:'line:'+uuid(1),target_kind:'line',line_ids:[uuid(1)],original_description:'Original INV 1x15kg',context_sha256:hash,status:'needs_review',proposal:{description_lt:'Prekės aprašymas',uncertainties:['Patikrinti paskirtį'],identity:{model:'local-test'},current:true},approved:null,generation_pending:false});
const state=()=>({contract_version:1,draft_id:22,revision:2,registry_revision:4,goods_revision:1,max_length:280,enabled:true,source_current:true,targets:[target()]});
const request=(changes={})=>customsDescriptionRequest({state:state(),target:target(),action:'confirm',description:'Prekės aprašymas',reviewed:true,requestId:uuid(2),...changes});

test('strict state binds draft, versions, conservative limit and source flags',()=>{
  assert.equal(customsDescriptionState(state(),22).draft_id,22);
  for(const patch of [{draft_id:19},{revision:true},{registry_revision:-1},{max_length:512},{source_current:'yes'},{enabled:undefined},{targets:{}}])assert.throws(()=>customsDescriptionState({...state(),...patch},22));
});
test('duplicate, malformed and cross-line targets are rejected',()=>{
  for(const patch of [{context_sha256:'bad'},{target_id:''},{target_kind:'other'},{line_ids:[uuid(1),uuid(2)]},{status:'accepted'},{status:'confirmed',approved:null},{proposal:{description_lt:'text',uncertainties:'not-array'}}])assert.throws(()=>customsDescriptionState({...state(),targets:[{...target(),...patch}]},22));
  assert.throws(()=>customsDescriptionState({...state(),targets:[target(),target()]},22));
});
test('line and group mapping never pick the other kind or an ambiguous target',()=>{
  const group={...target(),target_id:'group:g1',target_kind:'group',line_ids:[uuid(2),uuid(1)]};
  const s={...state(),targets:[target(),group]};
  assert.equal(customsDescriptionTarget(s,{lineId:uuid(1)}).target_kind,'line');
  assert.equal(customsDescriptionTarget(s,{lineIds:[uuid(1),uuid(2)]}).target_id,'group:g1');
  assert.equal(customsDescriptionTarget(s,{lineIds:[uuid(1)]}),null);
  assert.equal(customsDescriptionTarget({...s,targets:[target(),target()]},{lineId:uuid(1)}),null);
});
test('Unicode count uses code points after NFC, not UTF16 length',()=>{
  assert.equal(customsDescriptionLength('e\u0307'),1);
  assert.equal(customsDescriptionText('e\u0307'),'ė');
  assert.equal(customsDescriptionLength('😀'),1);
  assert.equal(customsDescriptionText('e\u0307a'.repeat(140)).length,280);
});
test('text is never silently trimmed, truncated or accepted with control characters',()=>{
  for(const value of ['', ' ', ' tekstas', 'tekstas ', '\ntext', 'a\u0000b','a\ud800b','a\uffffb','a'.repeat(281)])assert.throws(()=>customsDescriptionText(value));
  assert.equal(customsDescriptionText('ab'.repeat(140)).length,280);
});
test('explicit approval payload contains only allowed request and reviewed fields',()=>{
  const input=state(),before=JSON.stringify(input),op=request({state:input,description:'e\u0307'}),body=JSON.parse(op.body);
  assert.deepEqual(Object.keys(body),['request_id','target_id','context_sha256','expected_revision','expected_registry_revision','expected_goods_revision','description_lt','reviewed']);
  assert.equal(body.description_lt,'ė');assert.equal(body.reviewed,true);assert.equal(body.actor_id,undefined);assert.equal(body.model,undefined);
  assert.equal(JSON.stringify(input),before);assert.equal(input.targets[0].original_description,'Original INV 1x15kg');
});
test('unreviewed, stale target, malformed revision and new UUID misuse are refused',()=>{
  assert.throws(()=>request({reviewed:false}));assert.throws(()=>request({requestId:'new'}));
  assert.throws(()=>request({target:{...target(),context_sha256:'b'.repeat(64)}}));
  assert.throws(()=>request({state:{...state(),revision:true}}));
});
test('generate request does not imply approval or send editable declaration text',()=>{
  const op=request({action:'generate',state:{...state(),worker_ready:true}}),body=JSON.parse(op.body);
  assert.equal(op.action,'generate');assert.equal(body.reviewed,undefined);assert.equal(body.description_lt,undefined);
});
test('receipt requires exact UUID, positive numeric revision and server hash',()=>{
  const op=request(),receipt={request_id:op.requestId,revision:3,receipt_sha256:'b'.repeat(64)};
  assert.ok(customsDescriptionReceipt(op,{operation_receipt:receipt}));
  for(const changes of [{request_id:uuid(9)},{revision:0},{revision:true},{receipt_sha256:'bad'}])assert.equal(customsDescriptionReceipt(op,{operation_receipt:{...receipt,...changes}}),false);
});
test('unknown outcome retains exact immutable UUID and body, including after GET failure',()=>{
  const op=request(),uncertain=customsDescriptionFailure(op,undefined),afterAck=customsDescriptionFailure(op,{status:403},true);
  assert.equal(uncertain.requestId,op.requestId);assert.equal(uncertain.body,op.body);assert.equal(afterAck.body,op.body);assert.ok(Object.isFrozen(uncertain));
  assert.equal(customsDescriptionFailure(uncertain,{status:409}).body,op.body);
});
test('definite rejection can release an unattempted request; timeout remains uncertain',()=>{
  assert.equal(customsDescriptionFailure(request(),{status:409}),null);
  assert.equal(customsDescriptionFailure(request(),{status:422}),null);
  assert.ok(customsDescriptionFailure(request(),{status:408}).uncertain);
});
test('regeneration state preserves approved text separately from new model text',()=>{
  const s=state();s.targets[0].approved={description_lt:'Žmogaus patvirtintas tekstas',actor_id:7,current:true};s.targets[0].proposal.description_lt='Kitas naujas pasiūlymas';s.targets[0].generation_pending=true;
  const parsed=customsDescriptionState(s,22);assert.equal(parsed.targets[0].approved.description_lt,'Žmogaus patvirtintas tekstas');assert.notEqual(parsed.targets[0].approved.description_lt,parsed.targets[0].proposal.description_lt);
});

const deferral=(attempt=1,reason='local_runtime_busy')=>({reason,attempt,retry_at:'2026-10-29T12:00:30+00:00',retry_exhausted:attempt===3});

test('DI-B readiness and deferred queue metadata are validated conservatively',()=>{
  const s={...state(),worker_ready:false,worker_enabled:true,targets:[{...target(),status:'deferred',generation_pending:true,deferral:deferral()}]};
  assert.equal(customsDescriptionState(s,22),s);
  for(const patch of [{worker_ready:'true'},{worker_enabled:0}])assert.throws(()=>customsDescriptionState({...s,...patch},22));
  for(const patch of [{generation_pending:'yes'},{deferral:null},{deferral:{...deferral(),reason:'model_says_ready'}},{deferral:{...deferral(),attempt:0}},{deferral:{...deferral(),attempt:4}},{deferral:{...deferral(),retry_exhausted:'true'}},{deferral:{...deferral(),retry_at:'tomorrow'}},{deferral:{...deferral(),retry_at:'2026-10-29T12:00:00'}}])assert.throws(()=>customsDescriptionState({...s,targets:[{...s.targets[0],...patch}]},22));
});

test('queued and deferred jobs wait without becoming model failures',()=>{
  const s={...state(),worker_enabled:true,worker_ready:true};
  for(const t of [{...target(),status:'pending',generation_pending:true},{...target(),status:'deferred',generation_pending:true,deferral:deferral()}]){
    const result=customsDescriptionGeneration(s,t);
    assert.equal(result.label,'Laukia DI vykdytojo');assert.equal(result.waiting,true);assert.equal(result.canGenerate,false);
  }
  const exhausted=customsDescriptionGeneration(s,{...target(),status:'deferred',generation_pending:false,deferral:deferral(3)});
  assert.equal(exhausted.waiting,false);assert.equal(exhausted.canGenerate,true);assert.match(exhausted.label,/reikia pakartoti/);assert.doesNotMatch(exhausted.label,/Nepavyko/);
});

test('server configuration decides readiness, never proposal identity or output',()=>{
  const t={...target(),proposal:{...target().proposal,identity:{model:'ready-8b'},description_lt:'Vykdytojas parengtas'}};
  const missing=customsDescriptionGeneration({...state(),worker_ready:false},t);
  assert.equal(missing.label,'DI-B dar nesukonfigūruotas');assert.equal(missing.canGenerate,false);
  assert.equal(customsDescriptionGeneration({...state(),worker_ready:false,worker_enabled:false},t).label,'DI vykdymas šiuo metu išjungtas');
  assert.equal(customsDescriptionGeneration(state(),{...t,deferral:deferral(1,'description_role_unavailable')}).label,'DI-B dar nesukonfigūruotas');
  assert.equal(customsDescriptionGeneration({...state(),worker_ready:true},{...t,status:'deferred',deferral:deferral(3,'description_role_unavailable')}).canGenerate,true);
});

test('deferred generation leaves the human approval and source text intact',()=>{
  const s={...state(),worker_ready:true};s.targets[0]={...target(),status:'confirmed',approved:{description_lt:'Žmogaus patvirtintas tekstas',current:true},generation_pending:true,deferral:deferral()};
  const before=JSON.stringify(s),parsed=customsDescriptionState(s,22),generation=customsDescriptionGeneration(parsed,parsed.targets[0]);
  assert.equal(generation.label,'Laukia DI vykdytojo');assert.equal(parsed.targets[0].status,'confirmed');assert.equal(parsed.targets[0].approved.description_lt,'Žmogaus patvirtintas tekstas');assert.equal(JSON.stringify(s),before);
});


test('unknown DI readiness blocks generation while preserving manual approval',()=>{
  const s=state(),t={...target(),status:'confirmed',approved:{description_lt:'Žmogaus patvirtintas tekstas',current:true}};
  s.targets=[t];const before=JSON.stringify(s),generation=customsDescriptionGeneration(s,t);
  assert.equal(generation.canGenerate,false);assert.equal(generation.label,'DI vykdytojo būsena nepatvirtinta');
  assert.throws(()=>request({state:s,target:t,action:'generate'}),/parengtis nepatvirtinta/);
  assert.throws(()=>request({state:{...s,worker_ready:false},target:t,action:'generate'}),/parengtis nepatvirtinta/);
  const manual=request({state:s,target:t,description:'Rankiniu būdu peržiūrėtas tekstas'});
  assert.equal(manual.action,'confirm');assert.equal(JSON.parse(manual.body).reviewed,true);
  assert.equal(s.targets[0].approved.description_lt,'Žmogaus patvirtintas tekstas');assert.equal(s.targets[0].status,'confirmed');assert.equal(JSON.stringify(s),before);
});


test('server can stop retry early at capacity without falsifying attempts or approval',()=>{
  for(const attempt of [1,2]){
    const s={...state(),worker_ready:true},t={...target(),status:'deferred',generation_pending:false,deferral:{...deferral(attempt),retry_exhausted:true}};
    s.targets=[t];const before=JSON.stringify(s);customsDescriptionState(s,22);
    const generation=customsDescriptionGeneration(s,t);
    assert.equal(generation.canGenerate,true);assert.equal(generation.waiting,false);assert.match(generation.detail,/Automatinis kartojimas sustabdytas/);assert.ok(generation.detail.includes(`Atlikta bandymų: ${attempt}.`));assert.equal(s.targets[0].approved,null);assert.equal(JSON.stringify(s),before);
    assert.equal(customsDescriptionGeneration({...s,worker_ready:false},t).canGenerate,false);
  }
});

test('official customs alphabet rejects multiplier variants but allows percent and escaped XML punctuation',()=>{
 for(const value of ['1 × 15 kg','Prekė “A”','A–B','A🙂B','A\u00a0B','A\nB','A'.repeat(8)])assert.throws(()=>customsDescriptionText(value));
 assert.equal(customsDescriptionText('Prekė "A" & <B> 20,9 %'),'Prekė "A" & <B> 20,9 %');
 assert.equal(customsDescriptionText('1'.repeat(280)).length,280);
});
test('previous proposal receipt remains readable even if its multiplication character is now forbidden for new approval',()=>{
 const old={...target(),proposal:{description_lt:'1 × 15 kg',uncertainties:[]}};
 assert.equal(customsDescriptionState({...state(),targets:[old]},22).targets[0].proposal.description_lt,'1 × 15 kg');
});
