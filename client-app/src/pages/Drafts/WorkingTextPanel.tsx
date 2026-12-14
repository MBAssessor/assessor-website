import React,{useEffect,useRef,useState} from 'react';
import {api} from '../../api';
import {useAuth} from '../../auth';
import {useWorkWindowGuard} from '../../WorkWindowContext';
import {workingTextIdentity,createWorkingTextContextGuard,workingTextPending,canSendWorkingText,recoverWorkingTextPending} from '../../workingTextContext';

export default function WorkingTextPanel({draft}:{draft:any}){
 const {me,loading}=useAuth();
 const actorRole=me?.role_name||me?.role?.name||'';
 const shell=workingTextIdentity({workingId:draft.id,orderId:draft.order_id,parentId:draft.working_version.parent_draft_id,
  actorId:me?.id,actorClientId:me?.client_id,actorRole,actorReady:!loading&&['admin','manager'].includes(actorRole)});
 return <BoundWorkingTextPanel key={shell.key} draft={draft} shell={shell}/>;
}
function BoundWorkingTextPanel({draft,shell}:{draft:any;shell:any}){
 const [records,setRecords]=useState<any[]>([]),[recordId,setRecordId]=useState('');
 const [loaded,setLoaded]=useState<any>(null),[documentId,setDocumentId]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const [reviewed,setReviewed]=useState(false),[reason,setReason]=useState('');
 const pending=useRef<any>(null),[pendingView,setPendingView]=useState<any>(null),activeTask=useRef<any>(null);
 const identity=workingTextIdentity({...shell.identity,recordId:recordId?Number(recordId):null});
 const guard=useRef<any>(null);if(!guard.current)guard.current=createWorkingTextContextGuard(identity);
 guard.current.setContext(identity);
 const state=loaded?.key===identity.key?loaded.value:null;
 const ready=identity.identity.actorReady&&records.some(r=>r.available&&r.record_id===Number(recordId));
 useWorkWindowGuard({dirty:reviewed||!!reason.trim(),pending:!!pendingView,busy,label:'Darbo versijos tekstas'});
 useEffect(()=>{guard.current.mount();return()=>{guard.current.unmount();activeTask.current=null}},[]);
 useEffect(()=>{
  const token=guard.current.capture(),abort=new AbortController();
  api('/api/admin/order_drafts/'+token.identity.workingId+'/preparation/saved_forms',{signal:abort.signal}).then(v=>{if(guard.current.isCurrent(token))setRecords(v.items||[])}).catch(()=>{if(guard.current.isCurrent(token))setError('Susietų deklaracijų perskaityti nepavyko.')});
  return()=>abort.abort();
 },[]);
 function chooseRecord(value){
  if(activeTask.current||pending.current)return;
  guard.current.setContext(workingTextIdentity({...shell.identity,recordId:value?Number(value):null}));
  setRecordId(value);setLoaded(null);setReviewed(false);setReason('');setDocumentId('');setError('');setNotice('');
 }
 async function load(){
  if(activeTask.current||!ready)return;
  const token=guard.current.capture(),task={token};activeTask.current=task;setBusy(true);setError('');
  const current=()=>activeTask.current===task&&guard.current.isCurrent(token);
  try{
   const value=await api('/api/admin/order_drafts/'+token.identity.workingId+'/working_text?record_id='+token.identity.recordId);
   if(!current())return;
   if(value.working_draft_id!==token.identity.workingId||value.order_id!==token.identity.orderId||value.parent_draft_id!==token.identity.parentId||value.record?.record_id!==token.identity.recordId)throw Error('Darbo versijos ryšys neatitinka.');
   setLoaded({key:token.key,value});setReviewed(false);
   const owned=(value.pending_requests||[]).filter(p=>p.retry_permitted&&p.actor_user_id===token.identity.actorId);
   if(!pending.current&&owned.length===1){pending.current=recoverWorkingTextPending(token,owned[0]);setPendingView(pending.current)}
  }catch(e:any){if(current())setError(e.message||'Darbo teksto būsenos perskaityti nepavyko.')}
  finally{if(current()){activeTask.current=null;setBusy(false)}}
 }
 async function send(){
  if(activeTask.current||!pending.current)return;
  const exact=pending.current;
  if(!canSendWorkingText(guard.current,exact)){setError('Užklausa priklauso ankstesniam darbo kontekstui. Grįžkite į jos darbo versiją; ji nebus peradresuota.');return}
  const token=exact.binding,task={token};activeTask.current=task;setBusy(true);setError('');
  const current=()=>activeTask.current===task&&guard.current.isCurrent(token)&&pending.current===exact;
  try{
   const result=await api(exact.url,{method:'POST',headers:{'X-Document-Register-Action':exact.action},body:exact.body});
   if(!current())return;
   const acknowledgedId=exact.action==='working_text_refresh'?result.request_id:result.decision?.request_id;
   if(acknowledgedId!==exact.requestId)throw Error('Užklausos kvitas neatitinka.');
   pending.current=null;setPendingView(null);setReviewed(false);setReason('');setLoaded(null);
   setNotice(result.status==='failed'?'Vykdytojas uždarytas; tekstas nepakeistas. Peržiūrėkite klaidos kodą: '+result.failure_code:'Veiksmas užbaigtas. T.1 atnaujinkite būseną; naujas tekstas tampa aktualus tik po atskiros T.3 peržiūros.');
  }catch(e:any){if(current())setError('Baigtis nepatvirtinta. Išsaugota ta pati užklausa; naujas OCR nevykdomas ją tikrinant. '+(e.message||''))}
  finally{if(activeTask.current===task&&guard.current.isCurrent(token)){activeTask.current=null;setBusy(false)}}
 }
 function refresh(){
  if(!state||pending.current||activeTask.current||!ready||!reviewed)return;
  const doc=(draft.documents||[]).find(d=>d.id===Number(documentId));if(!doc)return;
  if(!window.confirm('Atnaujinti tik šio originalo tekstą darbo versijoje #'+draft.id+'? Originalas ir patvirtintas šaltinis #'+state.parent_draft_id+' nesikeis. Naują tekstą reikės atskirai peržiūrėti.'))return;
  const token=guard.current.capture(),requestId=crypto.randomUUID();
  const body={request_id:requestId,document_id:doc.id,document_sha256:doc.sha256,record_id:token.identity.recordId,expected_dataset_id:state.record.dataset_id,expected_dataset_sha256:state.record.dataset_sha256,expected_working_data_sha256:state.expected_working_data_sha256,expected_target_sha256:state.expected_target_sha256,expected_source_fingerprint:state.source.source_fingerprint,expected_text_revision:state.text_revision,expected_registry_revision:state.source.registry_revision,expected_goods_revision:state.source.goods_revision,expected_shipment_revision:state.source.shipment_revision,profile_id:state.profile_id,reviewed_refresh:true};
  pending.current=workingTextPending(token,'working_text_refresh',body);setPendingView(pending.current);void send();
 }
 function decide(candidate,accept){
  if(!state||pending.current||activeTask.current||!ready||!reviewed||reason.trim().length<3)return;
  const token=guard.current.capture(),requestId=crypto.randomUUID();
  pending.current=workingTextPending(token,'working_text_review',{request_id:requestId,target_request_id:candidate.request_id,result_receipt_sha256:candidate.receipt_sha256,expected_text_revision:state.text_revision,expected_working_data_sha256:state.expected_working_data_sha256,expected_target_sha256:state.expected_target_sha256,reviewed_source:true,accept,reason:reason.trim()});setPendingView(pending.current);void send();
 }
 return <section aria-label="T. Darbo versijos dokumentų tekstas">
  <h3>T. Darbo versijos dokumentų tekstas</h3>
  <p>Užsakymas #{draft.order_id}; darbo versija #{draft.id}; patvirtintas šaltinis #{draft.working_version.parent_draft_id}. Originalai neperrašomi. Priėmus naują tekstą, esami registro, prekių, siuntos ir deklaracijos duomenys lieka su ankstesne kilme, kol teisėtai peržiūrimi aktualūs šaltiniai.</p>
  <label>Ta pati deklaracija <select value={recordId} disabled={busy||!!pendingView} onChange={e=>chooseRecord(e.target.value)}><option value="">Pasirinkite</option>{records.filter(r=>r.available).map(r=><option key={r.record_id} value={r.record_id}>#{r.record_id} {r.lrn}</option>)}</select></label>
  <button disabled={busy||!ready} onClick={load}>T.1. Atnaujinti teksto būseną</button>
  {state&&<><p>Teksto versija {state.text_revision}; deklaracija #{state.record.record_id}, duomenų versija {state.record.version_no}.</p>
   <label>Originalas <select disabled={busy||!!pendingView} value={documentId} onChange={e=>setDocumentId(e.target.value)}><option value="">Pasirinkite PDF</option>{(draft.documents||[]).filter(d=>/\.pdf$/i.test(d.filename||'')).map(d=><option key={d.id} value={d.id}>#{d.id} {d.filename}</option>)}</select></label>
   <label><input type="checkbox" checked={reviewed} disabled={busy||!!pendingView} onChange={e=>setReviewed(e.target.checked)}/> Peržiūrėjau originalą ir pasirinkto veiksmo poveikį.</label>
   <button disabled={busy||!!pendingView||!reviewed||!documentId||state.unresolved.running.length>0||state.unresolved.review_required.length>0} onClick={refresh}>T.2. Nuskaityti pasirinkto originalo tekstą</button>
   {state.unresolved.running.length>0&&<p>Yra neužbaigta užklausa. Naujas nuskaitymas draudžiamas; išsaugokite jos identifikatorių: {state.unresolved.running.join(', ')}.</p>}
   {(state.review_candidates||[]).map(candidate=><article key={candidate.request_id}><h4>T.3. Peržiūrėti originalo #{candidate.document_id} tekstą</h4><p>Užklausa {candidate.request_id}; kvitas {candidate.receipt_sha256}. Tai nuskaitymo rezultatas, ne muitinės patvirtinimas.</p>{candidate.review.pages.map(page=><section key={page.page}><h5>Puslapis {page.page} {page.uncertain?'— reikia atidžios peržiūros':''}</h5><pre style={{whiteSpace:'pre-wrap'}}>{candidate.review.text.slice(page.start,page.end)||'Tekstas neatpažintas. Skaitykite originalą.'}</pre></section>)}<label>Peržiūros paaiškinimas <input value={reason} disabled={busy||!!pendingView} onChange={e=>setReason(e.target.value)}/></label><button disabled={busy||!!pendingView||!reviewed||reason.trim().length<3} onClick={()=>decide(candidate,true)}>T.3. Priimti kaip aktualų darbo versijos tekstą</button><button disabled={busy||!!pendingView||!reviewed||reason.trim().length<3} onClick={()=>decide(candidate,false)}>T.4. Atmesti šį teksto rezultatą</button></article>)}
  </>}
  {pendingView&&<p>Darbo versija #{pendingView.binding.identity.workingId}, užsakymas #{pendingView.binding.identity.orderId}, deklaracija #{pendingView.binding.identity.recordId}; užklausa {pendingView.requestId}. <button disabled={busy||!canSendWorkingText(guard.current,pendingView)} onClick={send}>T.5. Patikrinti tos pačios užklausos baigtį</button></p>}
  {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 </section>
}
