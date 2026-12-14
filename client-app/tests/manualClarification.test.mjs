import test from 'node:test';
import assert from 'node:assert/strict';
import { buildManualRequest, validManualRequest, findManualAcknowledgement, retainManualPending } from '../src/manualClarification.js';
const id = '123e4567-e89b-42d3-a456-426614174000';
const questionId = '123e4567-e89b-42d3-a456-426614174001';
test('definite first rejection unlocks, prior uncertain write always retains exact intent', () => {
  for (const status of [409,422]) assert.equal(retainManualPending({status},false),false);
  for (const status of [0,401,403,500,502,409,422]) assert.equal(retainManualPending({status},true),true);
  for (const error of [new Error('network'),{status:500},{status:'409'},null]) assert.equal(retainManualPending(error,false),true);
});
function fixture() {
  const fields = ['temperature','vehicle'];
  const request = buildManualRequest(id,1,'a'.repeat(64),fields,{temperature:'+4 C',vehicle:'SYN-123'},
    'Operatoriaus žinoma sintetinė informacija','Sutikrintas vienos bylos papildymas',true);
  const answer = {request,request_id:id,draft_id:1,client_id:1,question_id:questionId,bound_by:1,
    binding:'manual_operator_attestation',source_kind:'manual_operator_attestation',
    source_fingerprint:request.expected_source_fingerprint,answer_sha256:'b'.repeat(64),intent_sha256:'c'.repeat(64),
    values:request.values,text:request.values.map(row=>`${row.field}: ${row.value}`).join('\n')};
  const ledger = {revision:2,sent:false,applied_to_declaration:false,items:[{id:questionId,fields,answer,answer_history:[]}]};
  return {fields,request,answer,ledger,scope:{draftId:1,questionId,fields}};
}
test('manual consent binds all question fields, raw values and current revision/context', () => {
  const {request,fields} = fixture();
  assert.equal(validManualRequest(request,fields),true);
  const raw = buildManualRequest(id,1,'a'.repeat(64),['temperature'],{temperature:'  +4 C  '},'known basis','reason',true);
  assert.equal(raw.values[0].value,'  +4 C  ');
  for (const mutate of [r=>{r.attested_known_information=false;},r=>{r.attested_known_information=1;},
    r=>{r.values.pop();},r=>{r.values[1].field='temperature';},r=>{r.values[0].field='other';},
    r=>{r.expected_revision=true;},r=>{r.values[0].value='';},r=>{r.values[0].value='one\ntwo';},
    r=>{r.knowledge_basis='';},r=>{r.expected_source_fingerprint='bad';},r=>{r.extra='override';}]) {
    const bad=structuredClone(request);mutate(bad);assert.equal(validManualRequest(bad,fields),false);
  }
});
test('exact current or retained historical acknowledgement resolves intent without asserting current review', () => {
  const {ledger,request,answer,scope} = fixture();
  assert.deepEqual(findManualAcknowledgement(ledger,request,scope),answer);
  ledger.items[0].answer_history=[{answer,review:{accepted:false}}]; ledger.items[0].answer=null;
  ledger.items[0].effective_status='stale';
  assert.deepEqual(findManualAcknowledgement(ledger,request,scope),answer);
  assert.equal(findManualAcknowledgement({...ledger,items:[]},request,scope),null);
});
test('rejects forged mail/source, altered request/value and cross-case acknowledgement', () => {
  const mutations=[a=>{a.binding='explicit_staff_selection';},a=>{a.source_kind='email_body';},
    a=>{a.draft_id=2;},a=>{a.question_id=id;},a=>{a.client_id=true;},a=>{a.bound_by=true;},
    a=>{a.source_fingerprint='d'.repeat(64);},a=>{a.text='other';},
    a=>{a.request={...a.request,reason:'other'};},a=>{a.values=[{field:'temperature',value:'other'}];}];
  for(const mutate of mutations){const {ledger,request,answer,scope}=fixture();mutate(answer);
    assert.throws(()=>findManualAcknowledgement(ledger,request,scope));}
  const {ledger,request,scope}=fixture();ledger.items[0].answer_history=[{answer:ledger.items[0].answer}];
  assert.throws(()=>findManualAcknowledgement(ledger,request,scope));
});
