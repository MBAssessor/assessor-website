import React, {useEffect,useRef,useState} from 'react';
import AutomaticResponseReadSettings from './AutomaticResponseReadSettings';
import {actionState,blockDescription,buildIntent,buildReadIntent,outcomeDescription,readActionState,selectedAttempts} from './manualTestState.mjs';

const formatTime = value => {
 const date = value && new Date(value);
 return date && !Number.isNaN(date.getTime()) ? date.toLocaleString('lt-LT') : 'Laikas nežinomas';
};

function AttemptList({title,attempts}){
 return <div><h5>{title}</h5>{attempts.length ? <ul>{attempts.map((a,i)=><li key={a.transport_submission_id || a.attempt_ref || i}>
  TEST · v{a.dataset_version} · {formatTime(a.created_at_utc)} · {outcomeDescription(a.state)}
  {a.delivery ? ` · pristatymas: ${a.delivery}` : ''}{a.recording ? ` · įrašymas: ${a.recording}` : ''}
  {Number.isSafeInteger(a.last_attempt_no) ? ` · bandymo eilė ${a.last_attempt_no}` : ''}
  {a.transport_submission_id ? ` · transporto ID ${a.transport_submission_id}` : ''}
 </li>)}</ul> : <p>Bandymų nėra.</p>}</div>;
}

export default function RecordOriginalTest({record,datasetId,versions=[],onDatasetChange}){
 const [helper,setHelper]=useState(null),[dataset,setDataset]=useState(null),[artifact,setArtifact]=useState(null),[status,setStatus]=useState(null);
 const [busy,setBusy]=useState(false),[uncertain,setUncertain]=useState(false),[error,setError]=useState(''),[retryReason,setRetryReason]=useState(''),[replayNotice,setReplayNotice]=useState('');
 const [readBusy,setReadBusy]=useState(false),[readUncertain,setReadUncertain]=useState(false),[readError,setReadError]=useState(''),[readNotice,setReadNotice]=useState('');
 const recordId=record?.id;
 const running=useRef(false),generation=useRef(0),baseline=useRef(null),lastRecord=useRef(recordId),pendingIntent=useRef(null);
 const readRunning=useRef(false),readPending=useRef(null);
 useEffect(()=>{
  const own=++generation.current;let stopped=false,polling=false;
  setDataset(null);setArtifact(null);setStatus(null);setHelper(null);setError('');setRetryReason('');setReadError('');setReadNotice('');
  if(lastRecord.current!==recordId){running.current=false;baseline.current=null;pendingIntent.current=null;readRunning.current=false;readPending.current=null;setBusy(false);setUncertain(false);setReplayNotice('');setReadBusy(false);setReadUncertain(false);setReadNotice('');setReadError('');lastRecord.current=recordId}
  if(!Number.isSafeInteger(recordId)||recordId<=0||!Number.isSafeInteger(Number(datasetId))||Number(datasetId)<=0)return()=>{stopped=true;generation.current++};
  const get=async path=>{const r=await fetch(path,{credentials:'include',redirect:'error',cache:'no-store'});if(!r.ok)throw Error('Nepavyko gauti pasirinktos deklaracijos TEST būsenos.');return r.json()};
  const poll=async()=>{if(polling)return;polling=true;try{
   const id=Number(datasetId),base=`/api/records/${recordId}`;
   const [s,d,a]=await Promise.all([get(`${base}/manual-test-status?dataset_id=${id}`),get(`${base}/dataset/${id}`).catch(()=>null),get(`${base}/dataset/${id}/xml-artifact`).catch(()=>null)]);
   if(stopped||generation.current!==own)return;
   const requestId=s?.bap_request_id;
   const h=Number.isSafeInteger(requestId)&&requestId>0 ? await get(`/api/admin/bap-cert-requests/${requestId}/helper/status`) : null;
   if(stopped||generation.current!==own)return;
   setStatus(s);setDataset(d);setArtifact(a);setHelper(h);setError('');
   if(baseline.current!==null){
    const count=Array.isArray(s?.history)?s.history.length:0;
    if(count>baseline.current){setBusy(false);setUncertain(false);running.current=false;baseline.current=null;pendingIntent.current=null}
   }
   if(readPending.current?.recordId===recordId && readPending.current.datasetId===id &&
      s?.record_id===recordId && s.dataset_id===id &&
      s?.latest_read?.read_intent_ref===readPending.current.intent.idempotency_key &&
      s.latest_read.checked_at_utc){
    readRunning.current=false;readPending.current=null;setReadBusy(false);setReadUncertain(false)
   }
  }catch(e){if(!stopped&&generation.current===own){setError(e.message);setStatus(null);setHelper(null)}}finally{polling=false}};
  poll();const timer=setInterval(poll,3000);return()=>{stopped=true;generation.current++;clearInterval(timer)};
 },[recordId,datasetId]);
 const state=actionState({record,selectedId:datasetId,dataset,artifact,status,helper,busy,uncertain,retryReason});
 const readState=readActionState({record,selectedId:datasetId,status,helper,busy:readBusy,uncertain:readUncertain});
 const selected=selectedAttempts(status,state.binding);
 const history=Array.isArray(status?.history)?status.history.filter(a=>a?.record_id===recordId):[];
 const send=async (retry,replay=false)=>{
  const reason=retry?state.retryReason:state.startReason;
  if(replay){if(!uncertain||busy||pendingIntent.current?.recordId!==recordId)return}
  else if(reason||running.current||!state.binding||!state.root)return;
  const own=generation.current;
  if(!replay){running.current=true;setUncertain(false);baseline.current=Array.isArray(status?.history)?status.history.length:0}
  setBusy(true);setError('');setReplayNotice('');
  try{
   const retryInfo=retry?{previous_submission_id:status.retry_previous_submission_id,reason:retryReason}:null;
   const intent=replay?pendingIntent.current.intent:buildIntent(state.binding,crypto.randomUUID(),retryInfo);
   const root=replay?pendingIntent.current.root:state.root;
   if(!replay)pendingIntent.current={recordId,root,intent};
   const body=new FormData();body.append('intent',JSON.stringify(intent));
   const r=await fetch(root+'/helper/start?purpose=record_submit',{method:'POST',credentials:'include',redirect:'error',headers:{'X-Bap-Action':'test-login'},body});
   const result=await r.json().catch(()=>({}));
   const detail=result.detail;
   if(generation.current!==own){
    if(lastRecord.current!==recordId)return;
    setBusy(false);
    if(!r.ok&&detail&&typeof detail==='object'&&detail.state==='NOT_STARTED'&&detail.auth_started===false&&detail.submit_attempted===false){
     setUncertain(false);running.current=false;baseline.current=null;pendingIntent.current=null;
    }else setUncertain(baseline.current!==null);
    return;
   }
   if(!r.ok&&detail&&typeof detail==='object'&&detail.state==='NOT_STARTED'&&detail.auth_started===false&&detail.submit_attempted===false){
    setError(detail.message||detail.code||'Bandymas nepradėtas.');setBusy(false);setUncertain(false);running.current=false;baseline.current=null;pendingIntent.current=null;return;
   }
   if(r.ok&&result.replayed===true&&result.queued===false&&result.purpose==='record_submit'){
    setReplayNotice(`Serveris grąžino esamą TEST bandymą #${result.transport_submission_id || 'nežinomas'}. Naujas bandymas nepradėtas.`);
    setBusy(false);setUncertain(baseline.current!==null);return;
   }
   if(!r.ok||result.queued!==true||result.purpose!=='record_submit')throw Error('Bandymo pradžia nepatvirtinta. Patikrinkite išsaugotą būseną; pakartotinai nesiųskite.');
   setBusy(false);setUncertain(baseline.current!==null);
  }catch(e){if(lastRecord.current===recordId){if(generation.current===own)setError(e.message);setBusy(false);setUncertain(baseline.current!==null)}}
 };
 const readResponse=async replay=>{
  if(replay){if(!readUncertain||readBusy||readPending.current?.recordId!==recordId||readPending.current.datasetId!==Number(datasetId))return}
  else if(readState.reason||readRunning.current||!readState.target||!readState.root)return;
  const own=generation.current;
  if(!replay){
   const intent=buildReadIntent(readState.target,crypto.randomUUID());
   readPending.current={recordId,datasetId:Number(datasetId),root:readState.root,intent};
   readRunning.current=true;setReadUncertain(false)
  }
  setReadBusy(true);setReadError('');setReadNotice('');
  try{
   const {root,intent}=readPending.current;
   const body=new FormData();body.append('intent',JSON.stringify(intent));
   const r=await fetch(root+'/helper/start?purpose=record_read',{method:'POST',credentials:'include',redirect:'error',headers:{'X-Bap-Action':'test-login'},body});
   const result=await r.json().catch(()=>({}));
   if(lastRecord.current!==recordId)return;
   setReadBusy(false);
   if(!r.ok){
    if(generation.current===own)setReadError(typeof result.detail==='string'?result.detail:'Skaitymo pradžia nepatvirtinta. Patikrinkite serverio būseną.');
    setReadUncertain(readPending.current!==null);return;
   }
   if(result.replayed===true && result.queued===false && result.purpose==='record_read'){
    if(generation.current===own)setReadNotice('Serveris grąžino esamą skaitymo užklausą. Nauja užklausa nepradėta.');
    setReadUncertain(readPending.current!==null);return;
   }
   if(result.queued!==true||result.purpose!=='record_read')throw Error('Skaitymo pradžia nepatvirtinta. Patikrinkite serverio būseną.');
   if(generation.current===own)setReadNotice('Užklausa perduota TEST pagalbininkui. Jei reikia, patvirtinkite veiksmą Windows aplinkoje.');
   setReadUncertain(readPending.current!==null);
  }catch(e){if(lastRecord.current===recordId){setReadBusy(false);setReadUncertain(readPending.current!==null);if(generation.current===own)setReadError(e.message)}}
 };
 const selectionChange=e=>{generation.current++;setDataset(null);setArtifact(null);setStatus(null);setHelper(null);setError('');onDatasetChange?.(e.target.value?Number(e.target.value):null)};
 return <section aria-label="Deklaracijos TEST iš archyvo" style={{padding:16,border:'1px solid #94a3b8',borderRadius:8,background:'#fff',color:'#17212b'}}>
  <h4>Rankinis siuntimas į muitinės TEST</h4>
  <p>EX · LRN {record?.lrn || 'nežinomas'}.</p>
  <label>Siunčiama išsaugota versija <select aria-label="Siunčiama išsaugota versija" value={datasetId||''} disabled={busy} onChange={selectionChange}><option value="">Pasirinkite</option>{versions.map(v=><option key={v.id} value={v.id}>Versija {v.version_no} ({v.status})</option>)}</select></label>
  <p>Naudojamas tik pasirinktos versijos saugomas XML. Naujesnė versija pasirinkimo nepakeičia.</p>
  {artifact?.download_filename&&<p>XML: {artifact.download_filename}</p>}
  {state.binding&&<details><summary>Pasirinkto XML kilmė</summary><p style={{overflowWrap:'anywhere'}}>Versija {state.binding.version}, SHA-256 {state.binding.xmlSha}.</p><p>XSD ir verslo pastabos nepatvirtina muitinės priėmimo.</p></details>}
  {artifact?.xml_sha256&&artifact.xsd_validation?.valid!==true&&<p role="status">Pasirinkto XML XSD tinkamumas nepatvirtintas. TEST atsakymą pateiks muitinė.</p>}
  <p>{helper?.connected?'Pasirašymo pagalbininkas prisijungęs.':'Tikrinamas pasirašymo pagalbininko ryšys.'}</p>
  <button type="button" disabled={!!state.startReason||running.current} onClick={()=>send(false)}>Siųsti pasirinktą XML į TEST</button>
  <div style={{marginTop:12}}><label>Pakartojimo priežastis <input aria-label="Pakartojimo priežastis" value={retryReason} onChange={e=>setRetryReason(e.target.value)} maxLength={500} disabled={busy} /></label>{' '}
   <button type="button" disabled={!!state.retryReason||running.current} onClick={()=>send(true)}>Pakartoti TEST bandymą</button></div>
  {uncertain&&pendingIntent.current?.recordId===recordId&&<button type="button" disabled={busy} onClick={()=>send(false,true)}>Pakartoti tą pačią užklausą (tas pats UUID)</button>}
  <p role="status">Naujas bandymas: {state.startReason||'leidžiamas.'} Pakartojimas: {state.retryReason||'leidžiamas.'}</p>
  {replayNotice&&<p role="status">{replayNotice}</p>}
  {status?.block_reason&&<p>Serverio blokavimo priežastis: {blockDescription(status.block_reason)}</p>}
  {error&&<p role="alert">{error}</p>}
  <div style={{borderTop:'1px solid #cbd5e1',marginTop:16,paddingTop:12}}>
   <h5>Muitinės atsakymo patikra</h5>
   <p>Tikrinamas anksčiau pateikto dokumento atsakymas pagal išsaugotą DocID. Deklaracija pakartotinai nesiunčiama.</p>
   <button type="button" disabled={!!readState.reason||readRunning.current} onClick={()=>readResponse(false)}>Patikrinti muitinės atsakymą</button>
   {readUncertain&&readPending.current?.recordId===recordId&&readPending.current.datasetId===Number(datasetId)&&<button type="button" disabled={readBusy} onClick={()=>readResponse(true)}>Atkurti šios skaitymo užklausos rezultatą</button>}
   <p role="status">{readState.reason||'Serveris leidžia tikrinti atsakymą.'}</p>
   {status?.read_block_reason&&<p>Skaitymo blokavimo priežastis: {blockDescription(status.read_block_reason)}</p>}
   {readNotice&&<p role="status">{readNotice}</p>}{readError&&<p role="alert">{readError}</p>}
   {status?.latest_read&&<p>Paskutinė atsakymo patikra: {formatTime(status.latest_read.checked_at_utc)} · {outcomeDescription(status.latest_read.state)}{status.latest_read.message_type?` · atsakymo tipas ${status.latest_read.message_type}`:''}{status.latest_read.error?` · klaida ${status.latest_read.error}`:''}. ACK arba DocID savaime nereiškia deklaracijos priėmimo.</p>}
  </div>
  <AutomaticResponseReadSettings requestId={Number.isSafeInteger(status?.bap_request_id) ? status.bap_request_id : null}/>
  <AttemptList title={`Pasirinkta versija ${status?.dataset_version ? `v${status.dataset_version}` : ''} · rezultatai`} attempts={selected}/>
  <AttemptList title="Viso įrašo TEST bandymų istorija" attempts={history}/>
 </section>;
}
