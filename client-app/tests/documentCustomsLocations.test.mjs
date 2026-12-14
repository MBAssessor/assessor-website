import test from 'node:test';
import assert from 'node:assert/strict';
import {locationContext,locationsQuery,locationValue,locationsState,locationsEditors,locationsApplyRequest,
  locationDefaultsRequest,locationsPending,locationsRemember,locationsRestore,locationsClear,locationsFailure,locationsReceipt} from '../src/documentCustomsLocations.js';
const requestId='00000000-0000-4000-8000-000000000001',ruleId='00000000-0000-4000-8000-000000000002';
const sha='a'.repeat(64),candidateId='b'.repeat(64);
const context={reply_id:null,carrier:'UPS',transport_mode:'air',direction:'EX'};
const state=()=>({contract_version:1,scope:'document_customs_locations',draft_id:22,actor_id:7,client_id:4,revision:0,settings_revision:0,source_fingerprint:sha,source_current:true,context:{...context},selected:{},candidates:[],questions:[],defaults:[],reply_candidates:[],history:[],can_manage_defaults:true,changed:false,ready_for_submission:false});
const editors=()=>{const rows=locationsEditors(state());Object.assign(rows[1],{enabled:true,value:'LTKA1000',reason:'Patikrinta vežėjo laiške'});return rows;};
const args=()=>({state:state(),draftId:22,context:{...context},editors:editors(),reviewed:true,requestId});
const rule=()=>({rule_id:ruleId,label:'Konkreti sutartis',carrier:'UPS',transport_mode:'air',direction:'EX',valid_from:'2026-10-01',valid_to:'2026-12-31',enabled:false,contract_reference:'Sutartis TEST-1',values:{exit_office:'LTKA1000'}});
test('State guards isolate draft, actor, permissions, bounded sources and submission status',()=>{
  assert.equal(locationsState(state(),22).draft_id,22);
  for(const [key,value]of [['draft_id',19],['actor_id',null],['source_fingerprint','bad'],['ready_for_submission',true],['can_manage_defaults',undefined]])assert.throws(()=>locationsState({...state(),[key]:value},22));
  assert.throws(()=>locationsState({...state(),reply_candidates:[{id:0,subject:'x'}]},22));
});
test('Context uses explicit client selection and safe URL encoding without inferring carrier routes',()=>{
  assert.equal(locationsQuery(context),'?carrier=UPS&transport_mode=air&direction=EX');
  assert.equal(new URLSearchParams(locationsQuery({...context,carrier:'A&B',reply_id:181}).slice(1)).get('carrier'),'A&B');
  assert.throws(()=>locationContext({...context,reply_id:-1}));
  assert.throws(()=>locationContext({...context,direction:'IM'}));
  assert.throws(()=>locationContext({...context,carrier:'UPS\nDHL'}));
});
test('A genuine email without a subject does not make all source review unavailable',()=>{
  const value=state();value.reply_candidates=[{id:181,subject:null,from_email:'test@example.invalid'}];
  assert.equal(locationsState(value,22).reply_candidates[0].subject,null);
  assert.throws(()=>locationsState({...value,reply_candidates:[{id:181,subject:{bad:'object'}}]},22));
});
test('Office code is not silently converted into a physical goods location',()=>{
  assert.equal(locationValue('exit_office','LTKA1000'),'LTKA1000');
  for(const value of ['ltka1000',' LTKA1000','LTКA1000','LTKA100'])assert.throws(()=>locationValue('exit_office',value));
  assert.throws(()=>locationValue('goods_location','LTVR1000'));
  assert.throws(()=>locationValue('goods_location',{customs_office:'LTVR1000'}));
  assert.deepEqual(locationValue('goods_location',{type_of_location:'B',qualifier_of_identification:'Y',authorisation_number:'TEST-PERMIT',additional_identifier:''}),{type_of_location:'B',qualifier_of_identification:'Y',authorisation_number:'TEST-PERMIT'});
});
test('Apply picks only explicit reviewed fields and binds all revisions',()=>{
  const a=args(),result=locationsApplyRequest(a);
  assert.equal(result.choices.length,1);assert.equal(result.choices[0].target,'presentation_office');assert.equal(result.expected_revision,0);assert.equal(result.expected_settings_revision,0);assert.equal(result.expected_source_fingerprint,sha);
  assert.throws(()=>locationsApplyRequest({...a,reviewed:false}));
  assert.throws(()=>locationsApplyRequest({...a,editors:locationsEditors(a.state)}));
});
test('Changed source context cannot apply stale work and context object order is irrelevant',()=>{
  const a=args();assert.throws(()=>locationsApplyRequest({...a,context:{...context,carrier:'DHL'}}));
  assert.equal(locationsApplyRequest({...a,context:{direction:'EX',transport_mode:'air',carrier:'UPS',reply_id:null}}).choices.length,1);
  a.state.source_current=false;a.state.selected.exit_office={value:'LTVA1000'};assert.throws(()=>locationsApplyRequest(a));
});
test('Different existing selection requires explicit replacement, no automatic overwrite',()=>{
  const a=args();a.state.selected.presentation_office={value:'LTVR1000'};
  assert.throws(()=>locationsApplyRequest(a));a.editors[1].replace=true;
  assert.equal(locationsApplyRequest(a).choices[0].replace,true);
});
test('Candidate payload is source-bound and user cannot edit candidate value silently',()=>{
  const a=args();a.state.candidates=[{candidate_id:candidateId,target:'presentation_office',value:'LTKA1000',source:{kind:'reply_email',inbound_message_id:181}}];a.editors[1].source=candidateId;a.editors[1].value='LTVR1000';
  const choice=locationsApplyRequest(a).choices[0];assert.equal(choice.value,'LTKA1000');assert.equal(choice.source.candidate_id,candidateId);
  a.state.candidates=[];assert.throws(()=>locationsApplyRequest(a));
});
test('Manual completion of partial location preserves source but never invents missing codes',()=>{
  const a=args();a.state.candidates=[{candidate_id:candidateId,target:'goods_location',value:{street_and_number:'Test street 1'},source:{kind:'document',document_id:60,page:1}}];
  a.editors.forEach(row=>row.enabled=false);Object.assign(a.editors[0],{enabled:true,source:'manual',basisCandidateId:candidateId,value:{street_and_number:'Test street 1'},reason:'Patikrintas tikras vietos leidimas'});
  assert.throws(()=>locationsApplyRequest(a));a.editors[0].value={...a.editors[0].value,type_of_location:'B',qualifier_of_identification:'Y'};
  assert.equal(locationsApplyRequest(a).choices[0].source.candidate_id,candidateId);
  a.state.candidates=[];assert.throws(()=>locationsApplyRequest(a));
});
test('Contract defaults require concrete tuple, actual dates, contract and rights',()=>{
  const a={state:state(),rules:[rule()],reason:'Patikrinta sutartis',reviewed:true,requestId};
  assert.equal(locationDefaultsRequest(a).rules[0].enabled,false);
  assert.throws(()=>locationDefaultsRequest({...a,state:{...state(),can_manage_defaults:false}}));
  for(const patch of [{enabled:true,carrier:''},{enabled:true,transport_mode:''},{contract_reference:''},{valid_from:'2026-02-30'},{valid_to:'2026-01-01'}])assert.throws(()=>locationDefaultsRequest({...a,rules:[{...rule(),...patch}]}));
  assert.throws(()=>locationDefaultsRequest({...a,rules:Array.from({length:21},()=>rule())}));
});
test('Pending operation pins immutable bytes and survives remount only in the exact actor/client/draft scope',()=>{
  const s=state(),payload=locationsApplyRequest(args()),p=locationsPending(s,'locations_apply',payload);payload.choices[0].value='LTVR1000';
  assert.equal(JSON.parse(p.body).choices[0].value,'LTKA1000');assert.equal(locationsRestore(s),p);
  assert.equal(locationsRestore({...s,actor_id:8}),null);assert.equal(locationsRestore({...s,client_id:5}),null);assert.equal(locationsRestore({...s,draft_id:19}),null);
  locationsClear(p);assert.equal(locationsRestore(s),null);
});
test('Definitive first rejection releases request; unknown or acknowledged outcome never does',()=>{
  const p=locationsPending(state(),'locations_apply',locationsApplyRequest(args()));assert.equal(locationsFailure(p,{status:409}),null);
  const q=locationsPending(state(),'locations_apply',locationsApplyRequest(args())),unknown=locationsFailure(q,undefined);assert.equal(unknown.requestId,q.requestId);assert.equal(unknown.body,q.body);
  assert.ok(locationsFailure(unknown,{status:409}));assert.ok(locationsFailure(q,{status:422},true));locationsClear(q);
});
test('Operation receipts require actor/client/UUID/operation/revision and both digests',()=>{
  const p=locationsPending(state(),'locations_apply',locationsApplyRequest(args()));
  const response={actor_id:7,client_id:4,operation_receipt:{request_id:requestId,operation:'locations_apply',revision:1,actor_id:7,receipt_sha256:sha,intent_sha256:candidateId}};
  assert.equal(locationsReceipt(p,response),true);
  for(const patch of [{actor_id:8},{client_id:5},{operation_receipt:{...response.operation_receipt,revision:2}},{operation_receipt:{...response.operation_receipt,operation:'locations_defaults'}},{operation_receipt:{...response.operation_receipt,request_id:ruleId}}])assert.equal(locationsReceipt(p,{...response,...patch}),false);
  locationsClear(p);
});
