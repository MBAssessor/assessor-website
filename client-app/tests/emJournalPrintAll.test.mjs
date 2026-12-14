import test from 'node:test';import assert from 'node:assert/strict';
import {createHash,webcrypto} from 'node:crypto';
if(!globalThis.crypto)globalThis.crypto=webcrypto;
import {collectFilteredPrint,printRowsDocument} from '../src/emJournalPrintAll.mjs';
import {defaultFilters} from '../src/emJournalFilterProfiles.mjs';import {defaultColumns} from '../src/emJournalColumns.mjs';
const filters=defaultFilters(),session={id:1,client_id:1};
const row=id=>({id,client_id:1,record_type:'EX',process_status:'draft',created_at:null,updated_at:null,lrn:`ROW-${id}`,mrn:null,
 transport:{submission_id:null,record_submission_id:null,dataset_id:null,status:null,delivery:null,binding:'absent',source:'no_transport'},
 response:{id:null,message_type:null,created_at:null,source:'no_bound_response'}});
const doc=()=>({scope:'filtered_all',consistency:'repeatable_read',client_id:1,actor_user_id:1,total:205,items:Array.from({length:205},(_,i)=>row(i+1)),filters:{...filters}});
function frames(d){const {items,...header}=d;return [{type:'start',...header},...Array.from({length:Math.ceil(items.length/250)},(_,i)=>({type:'rows',offset:i*250,items:items.slice(i*250,i*250+250)})),{type:'complete',rows:d.total,id_sha256:createHash('sha256').update(items.map(r=>r.id).join(',')).digest('hex')}];}
function stream(f){const bytes=new TextEncoder().encode(f.map(x=>JSON.stringify(x)+'\n').join(''));return new Response(new ReadableStream({start(control){for(let i=0;i<bytes.length;i+=371)control.enqueue(bytes.slice(i,i+371));control.close();}}),{headers:{'Content-Type':'application/x-ndjson'}});}
test('all 205 rows survive over two former page boundaries, only visible columns, no paging parameters',async()=>{
 const calls=[],columns=defaultColumns().map(c=>({...c,visible:c.id==='lrn'}));
 const table=await collectFilteredPrint(async(url,options)=>{calls.push({url,options});return stream(frames(doc()));},filters,columns,session);
 assert.equal(calls.length,1);assert.ok(!/[?&](limit|offset|record_window)=/.test(calls[0].url));
 assert.equal(table.total,205);assert.deepEqual(table.headers,['Numeris (LRN)']);assert.deepEqual(table.rows[204],['ROW-205']);assert.equal(table.rows.length,205);
});
test('foreign actor, changed filter, incomplete and duplicate full snapshot are rejected',()=>{
 for(const mutate of [d=>d.actor_user_id=2,d=>d.client_id=2,d=>d.total++,d=>d.items[200]=d.items[0],d=>d.filters.q='other',d=>d.consistency='offset_pages']){const d=doc();mutate(d);assert.throws(()=>printRowsDocument(d,filters,session));}
 const d=doc();d.total=0;d.items=[];d.actor_user_id=2;assert.throws(()=>printRowsDocument(d,filters,session));
});
test('empty filter and request cancellation never produce a partial print table',async()=>{
 const d=doc();d.items=[];d.total=0;await assert.rejects(collectFilteredPrint(async()=>stream(frames(d)),filters,defaultColumns(),session));
 const control=new AbortController();control.abort();await assert.rejects(collectFilteredPrint(async(url,{signal})=>{signal.throwIfAborted();},filters,defaultColumns(),session,control.signal));
});
test('5101 rows across 21 streamed batches have one final ordered-ID checksum and no omitted or repeated row',async()=>{
 const d=doc();d.total=5101;d.items=Array.from({length:5101},(_,i)=>row(i+1));const progress=[];
 const table=await collectFilteredPrint(async()=>stream(frames(d)),filters,defaultColumns().map(c=>({...c,visible:c.id==='lrn'})),session,undefined,(done,total)=>progress.push([done,total]));
 assert.equal(table.rows.length,5101);assert.deepEqual(table.rows[0],['ROW-1']);assert.deepEqual(table.rows[5100],['ROW-5101']);assert.deepEqual(progress.at(-1),[5101,5101]);
});
test('truncated stream, bad checksum, duplicate batch, source error or wrong actor never produce a partial print table',async()=>{
 const d=doc();d.total=510;d.items=Array.from({length:510},(_,i)=>row(i+1));
 for(const mutate of [f=>f.pop(),f=>f.at(-1).id_sha256='0'.repeat(64),f=>f[2].items[0]=f[1].items[0],f=>f.splice(2,0,{type:'error'}),f=>f[0].actor_user_id=2,f=>f[2].offset--]){
  const f=frames(d);mutate(f);await assert.rejects(collectFilteredPrint(async()=>stream(f),filters,defaultColumns(),session));
 }
});
test('50000 complete rows keep exact order and uniqueness at the maximum; every row has all visible cells',async()=>{
 const d=doc();d.total=50000;d.items=Array.from({length:50000},(_,i)=>row(i+1));const columns=defaultColumns(),progress=[];
 const f=frames(d);assert.equal(f.filter(x=>x.type==='rows').length,200);
 const table=await collectFilteredPrint(async()=>stream(f),filters,columns,session,undefined,(n,total)=>progress.push([n,total]));
 assert.equal(table.total,50000);assert.equal(table.rows.length,50000);assert.equal(new Set(table.rows.map(r=>r.join('|'))).size,50000);
 for(let i=0;i<50000;i++){assert.ok(table.rows[i].includes(`ROW-${i+1}`));assert.equal(table.rows[i].length,table.headers.length);}
 assert.deepEqual(progress.at(-1),[50000,50000]);
});
test('50001 header, 50000 truncated after final batch, duplicate final row and bad final digest never return any print table',async()=>{
 const d=doc();d.total=50000;d.items=Array.from({length:50000},(_,i)=>row(i+1));
 for(const mutate of [f=>f[0].total=50001,f=>f.pop(),f=>f.at(-2).items[249]=f[1].items[0],f=>f.at(-1).id_sha256='0'.repeat(64)]){
  const f=frames(d);mutate(f);await assert.rejects(collectFilteredPrint(async()=>stream(f),filters,defaultColumns(),session));
 }
});
