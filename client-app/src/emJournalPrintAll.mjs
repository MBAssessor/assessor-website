import {journalList,transportLabel,processLabel,responseLabel,sourceLabel} from './emJournalContract.mjs';
import {validateFilters,sameFilters} from './emJournalFilterProfiles.mjs';
import {visibleColumns,columnLabel} from './emJournalColumns.mjs';
const date=x=>x?new Date(x).toLocaleString('lt-LT'):'—';
export function printRowsDocument(value,filters,session){
 if(!value||value.scope!=='filtered_all'||!['repeatable_read','single_transaction'].includes(value.consistency)||!sameFilters(value.filters,filters)||
  !Number.isSafeInteger(value.total)||value.total<0||value.total>5000||!Array.isArray(value.items)||value.items.length!==value.total)throw Error('Nepavyko patvirtinti viso atrinktų įrašų rinkinio.');
 const ids=new Set();
 for(let offset=0;offset<value.total;offset+=100){
  const items=value.items.slice(offset,offset+100);
  journalList({...value,items,limit:100,offset,reading:filters.reading,record_window:'first'},session,filters.reading,'first');
  for(const row of items){if(ids.has(row.id))throw Error('Spaudinio įrašai kartojasi.');ids.add(row.id);}
 }
 // Empty results must still be bound to the expected signed-in employee.
 if(value.client_id!==session.client_id||value.actor_user_id!==session.id)throw Error('Spaudinio darbuotojo seansas pasikeitė.');
 return value;
}
function cell(r,id){
 switch(id){
  case 'open':return `Atverti #${r.id}`;
  case 'lrn':return r.lrn||'—';case 'mrn':return r.mrn||'—';case 'type':return r.record_type;
  case 'created':return date(r.created_at);
  case 'transport':return `${transportLabel(r.transport)}\nSiuntimas: ${r.transport.submission_id??'—'} · ${sourceLabel(r.transport)}`;
  case 'response':return `${responseLabel(r)}\nPranešimas: ${r.response.id??'—'}${r.response.id!==null?'\n'+(r.response.reading.is_read?'Skaityta':'Neskaityta'):''}`;
  case 'process':return processLabel(r);
  case 'consignor':case 'consignee':case 'declarant':case 'carrier':return r[id]||'—';
  case 'office':return r.customs_office_code||'—';case 'responseDate':return date(r.response.created_at);
  default:throw Error('Nežinomas spaudinio stulpelis.');
 }
}
export async function requestPrintStream(path,{signal}={}){
 const response=await fetch(path,{signal,credentials:'include',headers:{Accept:'application/x-ndjson'}});
 if(!response.ok)throw Object.assign(Error('Nepavyko pradėti viso spaudinio rinkimo.'),{status:response.status});
 return response;
}
export async function collectFilteredPrint(request,filters,columns,session,signal,onProgress){
 const checked=validateFilters(filters),shown=visibleColumns(columns),query=new URLSearchParams(checked);
 for(const [key,value] of [...query])if(!value)query.delete(key);
 const response=await request('/api/v1/admin/em_journal/print_rows_stream?'+query,{signal});
 if(!response.body||!response.headers.get('content-type')?.startsWith('application/x-ndjson'))throw Error('Spaudinio srauto formatas nepatvirtintas.');
 const reader=response.body.getReader(),decoder=new TextDecoder('utf-8',{fatal:true}),rows=[],ids=[],seen=new Set();let buffer='',bytes=0,start=null,complete=null;
 const fail=()=>{throw Error('Spaudinys nebaigtas arba viršyta išteklių riba. Dalinis rezultatas nespausdinamas.');};
 function accept(line){
  const frame=JSON.parse(line);if(complete)fail();
  if(frame.type==='error')fail();
  if(frame.type==='start'){
   if(start||frame.scope!=='filtered_all'||!['repeatable_read','single_transaction'].includes(frame.consistency)||frame.client_id!==session.client_id||frame.actor_user_id!==session.id||!sameFilters(frame.filters,checked)||!Number.isSafeInteger(frame.total)||frame.total<0||frame.total>50000)fail();
   start=frame;onProgress?.(0,frame.total);return;
  }
  if(!start)fail();
  if(frame.type==='complete'){
   if(frame.rows!==start.total||rows.length!==start.total||!/^[a-f0-9]{64}$/.test(frame.id_sha256))fail();complete=frame;return;
  }
  if(frame.type!=='rows'||frame.offset!==rows.length||!Array.isArray(frame.items)||!frame.items.length||frame.items.length>250||rows.length+frame.items.length>start.total)fail();
  for(let i=0;i<frame.items.length;i+=100)journalList({...start,items:frame.items.slice(i,i+100),limit:100,offset:frame.offset+i,reading:checked.reading,record_window:'first'},session,checked.reading,'first');
  for(const row of frame.items){if(seen.has(row.id))fail();seen.add(row.id);ids.push(row.id);rows.push(shown.map(c=>cell(row,c.id)));}
  onProgress?.(rows.length,start.total);
 }
 try{
  while(true){signal?.throwIfAborted();const result=await reader.read();if(result.done)break;bytes+=result.value.byteLength;if(bytes>64*1024*1024)fail();buffer+=decoder.decode(result.value,{stream:true});if(buffer.length>4*1024*1024)fail();let newline;while((newline=buffer.indexOf('\n'))>=0){const line=buffer.slice(0,newline);buffer=buffer.slice(newline+1);if(!line)fail();accept(line);}}
  buffer+=decoder.decode();if(buffer||!complete||!start)fail();signal?.throwIfAborted();
  const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(ids.join(','))));
  if([...digest].map(x=>x.toString(16).padStart(2,'0')).join('')!==complete.id_sha256)fail();signal?.throwIfAborted();
  if(!start.total)throw Error('Pagal aktyvų filtrą įrašų nėra.');
  return {headers:shown.map(c=>columnLabel(c.id)),rows,total:start.total};
 }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
}
