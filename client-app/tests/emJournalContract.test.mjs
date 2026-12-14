import test from 'node:test';
import assert from 'node:assert/strict';
import {journalList,journalHistory,journalContent,transportLabel,processLabel,responseLabel} from '../src/emJournalContract.mjs';
import {readingState} from '../src/emJournalContract.mjs';
const session={id:1,client_id:1};
const t={submission_id:40,record_submission_id:20,dataset_id:30,status:'accepted',delivery:null,binding:'unverified',source:'stored_transport_columns'};
const m={id:50,submission_id:40,direction:'inbound',system:'em_vartai',message_type:'NACK',created_at:'2026-10-21T10:00:00Z',sha256:'a'.repeat(64),size_bytes:7,reading:{is_read:false,revision:0}};
const row={id:10,client_id:1,record_type:'EX',process_status:'draft',created_at:m.created_at,updated_at:m.created_at,
  transport:t,response:{id:50,message_type:'NACK',created_at:m.created_at,source:'order_submission_messages',reading:{is_read:false,revision:0}}};
const list=()=>structuredClone({client_id:1,actor_user_id:1,reading:'all',record_window:'first',items:[row],total:1,limit:50,offset:0});
const history=()=>structuredClone({client_id:1,actor_user_id:1,record_id:10,items:[{...t,messages:[m]}]});
test('carrier is bounded text or explicit unavailable; legacy response remains readable',()=>{
  assert.equal(journalList(list(),session).items.length,1);
  for(const carrier of [null,'SYN carrier','<script>']){
    const v=list();Object.assign(v.items[0],{carrier,carrier_source:'record_snapshot'});
    assert.equal(journalList(v,session).items[0].carrier,carrier);
  }
  for(const fields of [{carrier:123,carrier_source:'record_snapshot'},{carrier:'a'.repeat(501),carrier_source:'record_snapshot'},
    {carrier:'false name',carrier_source:'schema_unavailable'},{carrier:null},{carrier_source:'invented'}]){
    const v=list();Object.assign(v.items[0],fields);assert.throws(()=>journalList(v,session));
  }
});
test('three states retain independent origin; accepted transport and MRN do not become customs success',()=>{
  const value=journalList(list(),session);
  assert.equal(transportLabel(value.items[0].transport),'Transporto būsena: accepted');
  assert.equal(processLabel(row),'Proceso įrašas: draft');
  assert.equal(responseLabel(row),'Gautas NACK');
  assert.equal(transportLabel({...t,status:null,delivery:'UNKNOWN'}),'Pristatymas neaiškus — nekartoti');
});
test('client/actor mismatch and unexpected shape fail closed',()=>{
  for(const mutate of [
    x=>x.client_id=2,x=>x.actor_user_id=2,x=>x.items[0].client_id=2,
    x=>x.items[0].record_type='IM',x=>x.items.push(x.items[0]),x=>x.items={},
    x=>x.items[0].transport.delivery=true,x=>x.items[0].response.created_at='bad',
  ]){const v=list();mutate(v);assert.throws(()=>journalList(v,session));}
});
test('missing transport is explicit and never a false success',()=>{
  const v=list();v.items[0].transport={submission_id:null,record_submission_id:null,dataset_id:null,status:null,delivery:null,binding:'absent',source:'no_transport'};
  v.items[0].response={id:null,message_type:null,created_at:null,source:'no_bound_response'};
  assert.equal(transportLabel(journalList(v,session).items[0].transport),'Siuntimo duomenų nėra');
  assert.equal(responseLabel(v.items[0]),'Susieto atsakymo nėra');
  v.items[0].response.id=50;assert.throws(()=>journalList(v,session));
});
test('history preserves exact record/submission/dataset hierarchy and rejects foreign/duplicate messages',()=>{
  assert.equal(journalHistory(history(),session,10).items[0].dataset_id,30);
  for(const mutate of [x=>x.record_id=11,x=>x.items[0].messages[0].submission_id=41,
    x=>x.items[0].messages.push(x.items[0].messages[0]),x=>x.items.push(x.items[0])]){
    const v=history();mutate(v);assert.throws(()=>journalHistory(v,session,10));
  }
});
test('selected content checks exact message, submission, actor/client, size and SHA identity',()=>{
  const v={...m,record_id:10,client_id:1,actor_user_id:1,payload_text:'<NACK/>'};
  assert.equal(journalContent(v,session,10,40,m).id,50);
  for(const patch of [{id:51},{submission_id:41},{record_id:11},{actor_user_id:2},
    {client_id:2},{sha256:'b'.repeat(64)},{size_bytes:8},{payload_text:null}]){
    assert.throws(()=>journalContent({...v,...patch},session,10,40,m));
  }
});

test('malformed personal reading states are never silently displayed as unread',()=>{
  for(const state of [undefined,null,{is_read:'false',revision:0},{is_read:true,revision:0},{is_read:false,revision:-1},{is_read:false,revision:1,customs_status:'accepted'}]){
    assert.throws(()=>readingState(state));
  }
  const v=history();delete v.items[0].messages[0].reading;assert.throws(()=>journalHistory(v,session,10));
});

test('reading filter echo and returned row markers must match the selected mode',()=>{
  const v=list();v.reading='unread';assert.equal(journalList(v,session,'unread').total,1);
  assert.throws(()=>journalList(v,session,'read'));
  v.items[0].response.reading={is_read:true,revision:1};assert.throws(()=>journalList(v,session,'unread'));
  v.reading='read';assert.equal(journalList(v,session,'read').total,1);
  v.items[0].response={id:null,message_type:null,created_at:null,source:'no_bound_response'};assert.throws(()=>journalList(v,session,'read'));
});
