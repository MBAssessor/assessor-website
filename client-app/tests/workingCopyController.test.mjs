import test from 'node:test';
import assert from 'node:assert/strict';
import {createWorkingCopyController} from '../src/workingCopyController.js';

const SHA='a'.repeat(64);
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function harness(options={}){
  let sequence=0;
  const snapshot={owner:'101:201:admin',ready:true,enabled:true,body:{expected_actor_id:101,profile_id:'ex-ie515-3.10',mode:'new',record_id:null,base_dataset_id:null,content:{declaration:{tag:'Declaration',text:'',children:[]},editor_metadata:{},xml_sender_role:null,reason:'',import_source:null,preparation_source:null},editor_state:{date_drafts:{}}}};
  const calls=[],notifications=[],archives=[],timers=new Map();let timerSequence=0;
  const controller=createWorkingCopyController({current:()=>snapshot,uuid:()=>`uuid-${++sequence}`,
    send:request=>{const gate=deferred();calls.push({...request,gate});return gate.promise;},changed:state=>notifications.push(state),onArchived:result=>{archives.push(result);return options.onArchived?.(result);},
    schedule:(fn,ms)=>{const key=++timerSequence;timers.set(key,{fn,ms});return key;},cancelSchedule:key=>timers.delete(key)});
  controller.setMounted(true);
  function edit(value){snapshot.body.content.declaration.text=value;return controller.change();}
  function ack(index=calls.length-1){const call=calls[index],body=JSON.parse(call.bodyText),id=call.path.split('/').filter(Boolean).at(call.kind==='archive'?-2:-1);call.gate.resolve(call.kind==='archive'?{id,record_id:700,dataset_id:900,revision:body.expected_revision,status:'closed',replayed:false}:{id,revision:body.expected_revision+1,payload_sha256:SHA,saved_at:'2026-10-29T10:00:00Z',replayed:false});}
  return {snapshot,calls,notifications,archives,timers,c:controller,edit,ack};
}

test('debounce replaces the timer; newest exact content is saved and unchanged input is a no-op',async()=>{
  const h=harness();h.edit('a');h.edit('ab');assert.equal(h.timers.size,1);assert.equal([...h.timers.values()][0].ms,1500);
  [...h.timers.values()][0].fn();assert.equal(h.calls.length,1);assert.equal(JSON.parse(h.calls[0].bodyText).content.declaration.text,'ab');
  h.ack();await tick();assert.equal(h.c.state().phase,'saved');assert.equal(h.c.state().dirty,false);assert.equal(h.c.pending(),false);
  h.edit('ab');await h.c.flush();assert.equal(h.calls.length,1);
});

test('lost ACK freezes bytes and UUID; retry cannot overwrite newer edits and queues them after ACK',async()=>{
  const h=harness();h.edit('first');const write=h.c.flush();h.edit('second');
  h.calls[0].gate.reject(new TypeError('network'));assert.equal((await write).status,'uncertain');
  const frozen=h.calls[0].bodyText;assert.equal(h.c.pending(),true);assert.equal(h.c.state().dirty,true);
  assert.equal((await h.c.flush()).status,'uncertain');assert.equal(h.calls.length,1);
  const retry=h.c.retry();assert.equal(h.calls[1].bodyText,frozen);assert.equal(h.calls[1].path,h.calls[0].path);
  h.ack(1);await retry;assert.equal(h.c.state().dirty,true);assert.equal(h.timers.size,1);
  const newer=h.c.flush();assert.equal(JSON.parse(h.calls[2].bodyText).content.declaration.text,'second');assert.equal(JSON.parse(h.calls[2].bodyText).expected_revision,1);
  assert.notEqual(JSON.parse(h.calls[2].bodyText).request_id,JSON.parse(frozen).request_id);h.ack(2);await newer;assert.equal(h.c.state().dirty,false);
});

test('timeout then 403 retains uncertain receipt and pending close protection',async()=>{
  const h=harness();h.edit('a');const write=h.c.flush();h.calls[0].gate.reject(Object.assign(new Error('timeout'),{status:408}));await write;
  const retry=h.c.retry();h.calls[1].gate.reject(Object.assign(new Error('forbidden'),{status:403}));await retry;
  assert.equal(h.c.state().phase,'uncertain');assert.equal(h.c.pending(),true);assert.equal(h.c.state().canRetry,true);assert.equal(h.c.startNew().status,'blocked');
  const again=h.c.retry();assert.equal(h.calls[2].bodyText,h.calls[0].bodyText);h.ack(2);await again;assert.equal(h.c.pending(),false);
});

test('409 is a hard conflict with no CAS bump or automatic retry',async()=>{
  const h=harness();h.edit('a');const write=h.c.flush();h.calls[0].gate.reject(Object.assign(new Error('CAS'),{status:409}));await write;
  assert.equal(h.c.state().phase,'conflict');assert.equal(h.c.state().revision,0);assert.equal(h.c.state().canRetry,false);
  h.edit('b');await h.c.retry();await h.c.flush();assert.equal(h.calls.length,1);assert.equal(h.c.state().dirty,true);
});

test('new edits during an in-flight write are acknowledged independently and serialized',async()=>{
  const h=harness();h.edit('old');const write=h.c.flush();h.edit('new');assert.equal(h.calls.length,1);assert.equal(h.c.state().busy,true);
  h.ack(0);await tick();assert.equal(h.calls.length,2);assert.equal(h.c.state().dirty,true);h.ack(1);await write;
  assert.equal(h.c.state().revision,2);assert.equal(h.c.state().dirty,false);
});

test('owner changes invalidate late ACK and old retry, including archive navigation',async()=>{
  const h=harness();h.edit('owner one');const write=h.c.flush();const firstId=h.c.state().id;
  h.snapshot.owner='102:202:admin';h.c.setOwner(h.snapshot.owner);h.snapshot.body.content.declaration.text='owner two';
  h.ack(0);assert.equal((await write).status,'stale');assert.equal(h.c.state().revision,0);assert.notEqual(h.c.state().id,firstId);
  assert.equal((await h.c.retry()).status,'blocked');assert.equal(h.archives.length,0);assert.equal(h.c.pending(),false);
});

test('readiness and permission gate prevent autosave and manual writes',async()=>{
  const h=harness();h.snapshot.ready=false;h.edit('a');assert.equal((await h.c.flush()).status,'blocked');assert.equal((await h.c.archive()).status,'blocked');assert.equal(h.timers.size,0);
  h.snapshot.ready=true;h.snapshot.enabled=false;h.edit('b');await h.c.flush();assert.equal(h.calls.length,0);
});

test('restore establishes exact baseline, preserves partial dates and does not write',async()=>{
  const h=harness();const content=structuredClone(h.snapshot.body.content);content.declaration.text='restored';
  const copy={id:'restored-uuid',revision:4,payload_sha256:SHA,saved_at:'yesterday',status:'open',can_restore:true,source_current:true,content,editor_state:{date_drafts:{date54:{base:'',value:'2026-',error:'incomplete'}}}};
  const restored=h.c.restore(copy);assert.equal(restored.status,'restored');h.snapshot.body=restored.body;h.c.change();await h.c.flush();assert.equal(h.calls.length,0);assert.equal(h.c.state().revision,4);assert.equal(h.c.state().dirty,false);
  assert.equal(h.snapshot.body.editor_state.date_drafts.date54.value,'2026-');
  assert.equal(h.c.restore({...copy,status:'closed'}).status,'blocked');assert.equal(h.c.restore({...copy,source_current:false}).status,'blocked');assert.equal(h.c.restore({...copy,can_restore:false}).status,'blocked');
});

test('archive flushes current copy then sends only revision and hash, once despite duplicate clicks',async()=>{
  const h=harness();h.edit('manual');const archive=h.c.archive();const duplicate=h.c.archive();assert.equal(h.c.state().archivePending,true);assert.equal(h.calls.length,1);
  h.ack(0);await tick();assert.equal(h.calls.length,2);const body=JSON.parse(h.calls[1].bodyText);
  assert.deepEqual(Object.keys(body).sort(),['expected_actor_id','expected_payload_sha256','expected_revision','request_id']);assert.equal(body.expected_revision,1);assert.equal(body.expected_payload_sha256,SHA);assert.equal(body.expected_actor_id,101);
  h.ack(1);assert.equal((await archive).status,'archived');await duplicate;assert.equal(h.archives.length,1);assert.equal(h.c.state().closed,true);assert.equal(h.c.state().id,h.archives[0].id);assert.equal(h.archives[0].record_id,700);
  await h.c.archive();await h.c.flush();assert.equal(h.calls.length,2);
});

test('archive waits for an already running autosave and its newer generation',async()=>{
  const h=harness();h.edit('a');const write=h.c.flush();h.edit('b');const archive=h.c.archive();h.ack(0);await tick();
  assert.equal(h.calls[1].kind,'working-copy');h.ack(1);await write;await tick();assert.equal(h.calls[2].kind,'archive');h.ack(2);await archive;assert.equal(h.archives.length,1);
});

test('manual lost ACK retries frozen POST, never repeats working-copy write or creates a new intent',async()=>{
  const h=harness();h.edit('a');const archive=h.c.archive();h.ack(0);await tick();h.calls[1].gate.reject(Object.assign(new Error('lost'),{status:503}));await archive;
  assert.equal(h.c.state().archivePending,true);assert.equal(h.c.pending(),true);h.snapshot.body.content.declaration.text='unexpected late input';assert.equal(h.c.change().status,'blocked');
  h.snapshot.body.content.declaration.text='a';const retry=h.c.retry();assert.equal(h.calls[2].bodyText,h.calls[1].bodyText);assert.equal(h.calls[2].path,h.calls[1].path);h.ack(2);await retry;assert.equal(h.archives.length,1);assert.equal(h.c.pending(),false);
});

test('late edits after archive freeze are retained and do not navigate away on ACK',async()=>{
  const h=harness();h.edit('a');const archive=h.c.archive();h.ack(0);await tick();h.snapshot.body.content.declaration.text='late';h.ack(1);
  assert.equal((await archive).status,'archived-with-newer-edits');assert.equal(h.archives.length,0);assert.equal(h.c.state().closed,true);assert.equal(h.c.state().dirty,true);
});

test('unmount removes timers and stale responses; remount can reconcile frozen receipt explicitly',async()=>{
  const h=harness();h.edit('a');const write=h.c.flush();h.c.setMounted(false);assert.equal(h.timers.size,0);h.ack(0);await write;assert.equal(h.c.state().revision,0);
  h.c.setMounted(true);const retry=h.c.retry();assert.equal(h.calls[1].bodyText,h.calls[0].bodyText);h.ack(1);await retry;assert.equal(h.c.state().revision,1);
});

test('two controllers never share ids, dirty state, pending receipt or archive callback',async()=>{
  const a=harness(),b=harness();a.edit('one');b.edit('two');const first=a.c.flush();assert.equal(a.c.state().busy,true);assert.equal(b.c.state().busy,false);assert.equal(b.calls.length,0);
  a.ack();await first;assert.equal(a.c.state().dirty,false);assert.equal(b.c.state().dirty,true);assert.equal(b.c.pending(),false);
});

test('definitive validation failure allows correction with a new operation',async()=>{
  const h=harness();h.edit('invalid');const write=h.c.flush();h.calls[0].gate.reject(Object.assign(new Error('invalid'),{status:422}));await write;assert.equal(h.c.state().phase,'invalid');
  h.edit('corrected');const next=h.c.flush();assert.notEqual(h.calls[1].bodyText,h.calls[0].bodyText);h.ack(1);await next;assert.equal(h.c.state().dirty,false);
});

test('malformed success is uncertain, never falsely clears dirty or triggers archive callback',async()=>{
  const h=harness();h.edit('a');const write=h.c.flush();h.calls[0].gate.resolve({id:'wrong',revision:1,payload_sha256:SHA});await write;
  assert.equal(h.c.state().phase,'uncertain');assert.equal(h.c.state().dirty,true);assert.equal(h.c.pending(),true);assert.equal(h.archives.length,0);
});

test('many edits keep a single working-copy id and never archive without manual intent',async()=>{
  const h=harness(),id=h.c.state().id;
  for(let n=1;n<=8;n++){h.edit('edit-'+n);const write=h.c.flush();assert.equal(h.calls.at(-1).path,`/api/record-templates/working-copies/${id}`);h.ack();await write;}
  h.edit('edit-8');await h.c.flush();assert.equal(h.calls.length,8);assert(h.calls.every(call=>call.method==='PUT'&&call.kind==='working-copy'));assert.equal(h.archives.length,0);assert.equal(h.c.state().revision,8);
});

test('validation failure has no retry timer; correction preserves the working-copy id',async()=>{
  const h=harness();const id=h.c.state().id;h.edit('bad');const write=h.c.flush();h.calls[0].gate.reject(Object.assign(new Error('invalid'),{status:422}));await write;
  assert.equal(h.timers.size,0);assert.equal(h.c.pending(),false);h.edit('fixed');const next=h.c.flush();assert.equal(h.c.state().id,id);h.ack(1);await next;
});

test('unmount/remount before response still requires explicit frozen retry',async()=>{
  const h=harness();h.edit('a');const write=h.c.flush();h.c.setMounted(false);h.c.setMounted(true);assert.equal((await h.c.retry()).status,'blocked');h.ack(0);await write;
  assert.equal(h.c.state().revision,0);assert.equal(h.c.state().uncertain,true);const retry=h.c.retry();h.ack(1);await retry;assert.equal(h.c.state().revision,1);
});

test('archive callback failure keeps acknowledged archive closed and never repeats POST',async()=>{
  const h=harness({onArchived:()=>{throw new Error('navigation failed');}});h.edit('a');const archive=h.c.archive();h.ack(0);await tick();h.ack(1);
  assert.equal((await archive).status,'archived-callback-error');assert.equal(h.c.state().closed,true);assert.equal(h.archives.length,1);assert.equal(h.c.state().error.message,'navigation failed');
  await h.c.retry();await h.c.archive();assert.equal(h.calls.length,2);
});

test('archive validation failure permits editing the same working copy instead of locking the editor',async()=>{
  const h=harness();h.edit('a');const archive=h.c.archive();h.ack(0);await tick();h.calls[1].gate.reject(Object.assign(new Error('partial date'),{status:422}));await archive;
  assert.equal(h.c.state().phase,'invalid');assert.equal(h.c.state().archivePending,false);assert.equal(h.c.pending(),false);assert.equal(h.c.state().closed,false);
  h.edit('completed');const write=h.c.flush();h.ack(2);await write;assert.equal(h.c.state().revision,2);
});

test('an archive request whose preliminary flush is unknown requires explicit retry and new manual intent',async()=>{
  const h=harness();h.edit('a');const archive=h.c.archive();h.calls[0].gate.reject(new Error('lost'));await archive;
  const retry=h.c.retry();assert.equal(h.calls[1].kind,'working-copy');h.ack(1);await retry;assert.equal(h.archives.length,0);assert.equal(h.c.state().archivePending,false);assert.equal(h.calls.length,2);
  const next=h.c.archive();await tick();assert.equal(h.calls[2].kind,'archive');h.ack(2);await next;assert.equal(h.archives.length,1);
});

test('late archive response after actor change never calls old navigation callback',async()=>{
  const h=harness();h.edit('a');const archive=h.c.archive();h.ack(0);await tick();h.snapshot.owner='another-owner';h.c.setOwner('another-owner');h.ack(1);
  assert.equal((await archive).status,'stale');assert.equal(h.archives.length,0);assert.equal(h.c.state().closed,false);assert.equal(h.c.state().revision,0);
});

test('typing through an automatic request queues one debounce instead of a write loop',async()=>{
  const h=harness();h.edit('first');const timer=[...h.timers.entries()][0];h.timers.delete(timer[0]);timer[1].fn();h.edit('second');h.edit('third');h.ack(0);await tick();
  assert.equal(h.calls.length,1);assert.equal(h.timers.size,1);assert.equal(h.c.state().dirty,true);const next=[...h.timers.entries()][0];h.timers.delete(next[0]);next[1].fn();assert.equal(h.calls.length,2);assert.equal(JSON.parse(h.calls[1].bodyText).content.declaration.text,'third');h.ack(1);await tick();assert.equal(h.c.state().dirty,false);
});

test('explicit restore can resolve a definitive existing-copy conflict without making another copy',async()=>{
  const h=harness();h.edit('local intent');const write=h.c.flush();h.calls[0].gate.reject(Object.assign(new Error('existing working copy'),{status:409}));await write;
  const copy={id:'existing-copy',revision:3,payload_sha256:SHA,status:'open',can_restore:true,source_current:true,content:structuredClone(h.snapshot.body.content),editor_state:{date_drafts:{}}};
  const restored=h.c.restore(copy);assert.equal(restored.status,'restored');h.snapshot.body=restored.body;await h.c.flush();assert.equal(h.calls.length,1);assert.equal(h.c.state().id,'existing-copy');assert.equal(h.c.state().dirty,false);
});

test('restore never discards an uncertain receipt even when its retry later returns 409',async()=>{
  const h=harness();h.edit('local');const write=h.c.flush();h.calls[0].gate.reject(new Error('lost'));await write;const retry=h.c.retry();h.calls[1].gate.reject(Object.assign(new Error('conflict'),{status:409}));await retry;
  assert.equal(h.c.restore({id:'other',revision:2,payload_sha256:SHA,status:'open',can_restore:true,source_current:true,content:h.snapshot.body.content,editor_state:{date_drafts:{}}}).status,'blocked');assert.equal(h.c.pending(),true);assert.equal(h.c.state().canRetry,false);
});

test('PUT freezes expected actor with UUID and body through unknown response and later permission error',async()=>{
  const h=harness();h.edit('owner 101');const write=h.c.flush();assert.equal(JSON.parse(h.calls[0].bodyText).expected_actor_id,101);
  h.calls[0].gate.reject(new Error('response lost'));await write;h.snapshot.body.expected_actor_id=202;const retry=h.c.retry();
  assert.equal(h.calls[1].bodyText,h.calls[0].bodyText);assert.equal(JSON.parse(h.calls[1].bodyText).expected_actor_id,101);
  h.calls[1].gate.reject(Object.assign(new Error('actor mismatch'),{status:403}));await retry;assert.equal(h.c.state().uncertain,true);assert.equal(h.c.pending(),true);
});

test('archive actor is captured from the flushed snapshot and never rewritten on replay',async()=>{
  const h=harness();h.edit('owner 101');const archive=h.c.archive();h.ack(0);await tick();assert.equal(JSON.parse(h.calls[1].bodyText).expected_actor_id,101);
  h.calls[1].gate.reject(Object.assign(new Error('unknown'),{status:503}));await archive;h.snapshot.body.expected_actor_id=202;const retry=h.c.retry();
  assert.equal(h.calls[2].bodyText,h.calls[1].bodyText);assert.equal(JSON.parse(h.calls[2].bodyText).expected_actor_id,101);
  h.calls[2].gate.reject(Object.assign(new Error('actor mismatch'),{status:403}));await retry;assert.equal(h.archives.length,0);assert.equal(h.c.pending(),true);
});

test('restoring a shared copy retains current actor binding rather than creator metadata',async()=>{
  const h=harness();const copy={id:'shared-copy',expected_actor_id:999,revision:3,payload_sha256:SHA,status:'open',can_restore:true,source_current:true,content:structuredClone(h.snapshot.body.content),editor_state:{date_drafts:{}}};
  const restored=h.c.restore(copy);assert.equal(restored.status,'restored');assert.equal(restored.body.expected_actor_id,101);h.snapshot.body=restored.body;h.edit('updated by 101');const write=h.c.flush();assert.equal(JSON.parse(h.calls[0].bodyText).expected_actor_id,101);h.ack(0);await write;
});
