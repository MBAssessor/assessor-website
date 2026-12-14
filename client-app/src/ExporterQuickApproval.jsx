import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';
import {useAuth} from './auth';
import {useWorkWindowGuard} from './WorkWindowContext';
import {exporterState,exporterRestore,exporterHasPending,exporterBlockerText} from './exporterApproval.js';
import {quickExporterReview,chooseReviewedExporter} from './exporterQuickFlow.js';

export default function ExporterQuickApproval({partyId,onUpdated,onChoose,onAdvanced,onGuard,selectAfterConfirm=true}){
 const {me,loading}=useAuth(),owner=JSON.stringify([me?.id,me?.client_id]);
 const [state,setState]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[pending,setPending]=useState(null);
 const mounted=useRef(true),running=useRef(false),opened=useRef({partyId,owner}),latest=useRef(null),callbacks=useRef(null),seq=useRef(0);
 latest.current={partyId,owner,loading};callbacks.current={onUpdated,onChoose,onAdvanced,onGuard};
 const current=()=>mounted.current&&!latest.current.loading&&latest.current.owner===opened.current.owner&&latest.current.partyId===opened.current.partyId;
 const base='/api/reference-data/parties/'+encodeURIComponent(partyId)+'/exporter_contract';
 const guard=useWorkWindowGuard({dirty:false,busy,pending:!!pending,label:'Eksportuotojo patvirtinimas'});
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;seq.current++;};},[]);
 useEffect(()=>{callbacks.current.onGuard?.({dirty:false,busy,pending:!!pending});return()=>callbacks.current.onGuard?.({dirty:false,busy:false,pending:false});},[busy,pending]);
 async function load(){if(running.current||!current())return;const token=++seq.current;setState(null);setBusy(true);setError('');try{const value=exporterState(await api(base),partyId,{actorId:me?.id,clientId:me?.client_id});if(token!==seq.current||!current())return;setState(value);setPending(exporterRestore(value));}catch(e){if(current())setError('Archyvo patikra nepavyko. Duomenys nepasirinkti.');}finally{if(token===seq.current&&current())setBusy(false);}}
 useEffect(()=>{load();},[]);
 useEffect(()=>{const refresh=()=>{if(!running.current)load();};window.addEventListener('exporter-archive-updated',refresh);return()=>window.removeEventListener('exporter-archive-updated',refresh);},[]);
 async function choose(){
  if(running.current||!state||!current())return;running.current=true;setBusy(true);setError('');
  try{
   const full=await chooseReviewedExporter({state,read:()=>api(base),post:(op,body)=>api(base+'/'+op,{method:'POST',headers:{'X-Exporter-Archive-Action':op},body}),refresh:p=>callbacks.current.onUpdated(p),current,uuid:()=>crypto.randomUUID(),pendingChanged:p=>{if(mounted.current)setPending(p);window.dispatchEvent(new CustomEvent('exporter-archive-updated'));},stateChanged:value=>{if(current())setState(value);}});
   if(current())callbacks.current.onChoose(full);
  }catch(e){if(current())setError(e.message+' Įvestis ir esami duomenys išsaugoti.');}
  finally{running.current=false;if(mounted.current)setBusy(false);}
 }
 const review=state&&quickExporterReview(state),foreignPending=state&&exporterHasPending(me?.id,me?.client_id)&&!pending;
 return <section {...guard} className="exporter-quick-approval" aria-label="Eksportuotojo pasirinkimas" style={{padding:10,background:'#f2f5f7',border:'1px solid #9aa8b1'}}>
  {!state&&!error&&<p role="status">Tikrinama išsaugota organizacijos kortelė…</p>}
  {state&&<><p><strong>{state.confirmed?'Eksportuotojo duomenys patvirtinti':'Peržiūrėkite ir patvirtinkite eksportuotoją'}</strong></p>
   <p>{state.party.name} · {state.party.eori}<br/>{state.party.street}, {state.party.postcode} {state.party.city}, {state.party.country}<br/>Sutartis 9L32: <strong>{state.archive_contract?.mt_number||'TODO — numeris'}</strong> · {state.archive_contract?.mt_date||'TODO — data'}{state.saved?.valid_to&&<> · Galioja iki {state.saved.valid_to}</>}</p>
   {review.blockers.length>0&&<ul>{review.blockers.map(code=><li key={code}>{exporterBlockerText(code)}</li>)}</ul>}
   <p>{state.confirmed?'Pakartotinis patvirtinimas nereikalingas.':selectAfterConfirm?'Paspausdami patvirtinate parodytus išsaugotus duomenis ir pasirenkate šią įmonę deklaracijai.':'Paspausdami patvirtinate parodytus išsaugotus organizacijos duomenis ir MT sutartį.'} Deklaracija muitinei nesiunčiama.</p>
   <button type="button" disabled={busy||foreignPending||(!pending&&!review.allowed)||!current()||!!error&&!pending||!!pending&&!pending.quickReview||!selectAfterConfirm&&state.confirmed} onClick={choose}>{busy?'Vykdoma…':pending?'Pakartoti tą patį patvirtinimo žingsnį':state.confirmed?(selectAfterConfirm?'Pasirinkti šią įmonę':'Įmonės duomenys patvirtinti'):(selectAfterConfirm?'Patvirtinti ir pasirinkti':'Patvirtinti įmonės duomenis')}</button>
  </>}
  {error&&<p role="alert">{error}</p>}
  {foreignPending&&<p role="alert">Kitas šios aplinkos MT veiksmas dar neužbaigtas.</p>}
  {error&&!pending&&<button type="button" disabled={busy} onClick={load}>Atnaujinti patikrą</button>}
  <button type="button" disabled={busy||!!pending?.quickReview} onClick={()=>callbacks.current.onAdvanced()}>Išsami peržiūra ir taisymas</button>
 </section>;
}
