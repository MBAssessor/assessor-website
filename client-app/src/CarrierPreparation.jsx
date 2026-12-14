import React, {useState,useRef,useEffect} from 'react';
import {api} from './api';
import {useWorkWindowGuard} from './WorkWindowContext';
import PartyCodeChoice from './PartyCardChoices.jsx';
const states={matched:'Vežėjas rastas organizacijų registre',not_found:'Vežėjo įrašo registre nerasta',eori_missing_or_invalid:'Registre trūksta tinkamo EORI',needs_details:'Rekvizitų nepakanka patikimam atitikmeniui',ambiguous:'Rasti keli galimi vežėjai',registry_unavailable:'Registras laikinai nepasiekiamas',source_unavailable:'Vežėjo šaltinį reikia patikslinti',conflict:'Esami vežėjo duomenys nesutampa'};
export default function CarrierPreparation({report,questionState,onRetry,onDecisionSaved,disabled=false}){
 if(!report)return null;
 const fields=report.observation?.fields||{},match=report.resolution?.proposal,q=report.question_draft;
 const cite=fields.name?.evidence;
 return <section aria-label="Vežėjas iš CMR ir organizacijų registro" style={{border:'1px solid #aebbb3',background:'#f0f2f0',color:'#202a30',padding:10,margin:'12px 0'}}>
  <h4>Vežėjas · CMR spaudas → organizacijų registras</h4>
  <p role="status">{report.state==='operator_confirmed'?'Vežėją patvirtino operatorius':report.state==='requires_operator_confirmation'?'Reikia operatoriaus patvirtinimo — automatinis vežėjo priskyrimas sustabdytas':states[report.state]||'Vežėjo patikra nebaigta'}</p>
  {fields.name&&<p><strong>CMR vežėjas:</strong> {fields.name.value}{fields.country_name?' · '+fields.country_name.value:''}</p>}
  <p><strong>Spaudo adresas:</strong> {fields.address?.value||'TODO — patikimai nenuskaitytas'}</p>
  {cite&&<p>Šaltinis: CMR, dokumentas #{cite.document_id}, {cite.page} psl. · <a href={`/api/admin/draft_documents/${cite.document_id}/download#page=${cite.page}`} target="_blank" rel="noopener noreferrer">Atverti originalą</a></p>}
  {report.state==='matched'&&match&&<p><strong>EORI:</strong> {match.identification_number} · {match.party_snapshot.name}. {report.projected_fields?.length?'Įtrauktas į EX ruošinio vežėjo lauką.':'Parengtas pasiūlymas; esami duomenys neperrašyti.'}</p>}
  {q&&<><h5>Klausimas klientui dėl vežėjo EORI</h5><p className="carrier-question-text">{q.customer_text||q.text}</p>
    {questionState?.status==='saved'?<p role="status">Klausimas išsaugotas prie šios bylos. Klientui neišsiųstas.</p>:questionState?.status==='pending'?<p role="status">Klausimas išsaugomas…</p>:<><p role="alert">Klausimo išsaugojimas dar nepatvirtintas. Duomenys ir tekstas išliko.</p><button type="button" disabled={disabled} onClick={onRetry}>Pakartoti vežėjo klausimo išsaugojimą</button></>}
  </>}
  {!q&&report.state!=='matched'&&<p>Neaiškūs duomenys lieka TODO. Registro gedimas nelaikomas nerastu įrašu; esami vežėjo duomenys neperrašomi.</p>}
  <p>TIN, licencija, banko ir transporto numeriai nepakeičia EORI. Išorinė EORI patikra yra informacinė.</p>
  {report.identity_check&&<CarrierIdentityReview report={report} disabled={disabled} onSaved={onDecisionSaved}/>}
 </section>;
}

const reasons={carrier_stamp_identity_missing:'CMR spaudo pavadinimas ar šalis patikimai nenuskaityti.',carrier_ec_not_checked:'Dar nėra oficialaus atsakymo šiam numeriui.',carrier_ec_unavailable_or_stale:'Oficiali patikra nepasiekiama arba atsakymas pasenęs.',carrier_ec_number_not_valid:'Oficialus atsakymas nepatvirtina EORI galiojimo.',carrier_ec_identity_missing:'Oficialiame atsakyme trūksta pavadinimo ar šalies.',carrier_ec_name_mismatch:'Oficialus pavadinimas nesutampa su spaudu.',carrier_ec_country_mismatch:'Oficiali šalis nesutampa su spaudu.'};
export function CarrierCasePanel({draftId,disabled=false,onChanged}){
 const [report,setReport]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const sequence=useRef(0);
 async function load(){const token=++sequence.current;setBusy(true);setError('');
  try{const r=await api(`/api/admin/order_drafts/${draftId}/document_register/carrier`);if(token===sequence.current)setReport(r);}
  catch(e){if(token===sequence.current)setError('Vežėjo patikra nepasiekiama. Ankstesnė įvestis palikta; atnaujinkite patikrą.');}
  finally{if(token===sequence.current)setBusy(false);}}
 useEffect(()=>{load();return()=>{sequence.current++;};},[draftId]);
 return <section aria-label="Bylos vežėjo patvirtinimas"><button type="button" disabled={disabled||busy} onClick={load}>Atnaujinti vežėjo patikrą</button>
  {error&&<p role="alert">{error}</p>}
  {report?.draft_id===draftId&&<CarrierPreparation report={report} disabled={disabled||busy||!!error} onDecisionSaved={async()=>{await load();onChanged?.();}}/>}
 </section>;
}
function CarrierIdentityReview({report,disabled,onSaved}){
 const pending=useRef(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[saved,setSaved]=useState(false);
 const initial=report.operator_decision?.current?report.operator_decision.request:null;
 const [values,setValues]=useState(()=>({name:initial?.name||report.observation?.fields?.name?.value||'',country:initial?.country||report.observation?.fields?.country?.value||'',eori:initial?.eori||report.resolution?.proposal?.identification_number||'',reason:'',reviewed:false}));
 const [bound,setBound]=useState(report.review_fingerprint);
 const [dirty,setDirty]=useState(false);
 const stale=bound!==report.review_fingerprint,check=report.identity_check;
 const guard=useWorkWindowGuard({dirty:dirty&&!saved,pending:!!pending.current,busy,label:'Vežėjo patvirtinimas'});
 function change(k,v){setValues(x=>({...x,[k]:v}));setDirty(true);setSaved(false);}
 async function send(action='confirm'){
  if(disabled||busy||stale)return;
  if(!pending.current){if(!values.reviewed||!values.name.trim()||!values.reason.trim())return;
   pending.current={request_id:crypto.randomUUID(),action,expected_revision:report.decision_revision,
    expected_review_fingerprint:bound,reviewed:true,name:values.name.trim(),country:values.country.trim().toUpperCase(),eori:values.eori.trim().toUpperCase(),reason:values.reason.trim()};}
  setBusy(true);setError('');
  try{const r=await api(`/api/admin/order_drafts/${report.draft_id}/document_register/carrier/decision`,{method:'POST',headers:{'X-Document-Register-Action':'carrier_decision'},body:JSON.stringify(pending.current)});
   if(r.saved!==true||!r.receipt_sha256)throw new Error('Sprendimo kvitas nepatvirtintas.');
   pending.current=null;setSaved(true);setDirty(false);await onSaved?.();
  }catch(e){if(e.status===409){pending.current=null;setError('Šaltiniai arba kito darbuotojo sprendimas pasikeitė. Įvestis išsaugota ekrane; atnaujinkite patikrą ir palyginkite.');}else setError('Išsaugojimas nepatvirtintas. Kartokite tą pačią užklausą; įvestis palikta.');}
  finally{setBusy(false);}
 }
 return <section {...guard} aria-label="Vežėjo tapatybės patikra ir operatoriaus sprendimas" className="registry-card-notice">
  <h5>CMR spaudas ↔ oficialūs EORI rekvizitai</h5>
  <p role="status">{check.passed?'PASSED — EORI galioja, pavadinimas ir šalis sutampa.':reasons[check.reason]||'Reikia peržiūrėti vežėjo tapatybę.'}</p>
  {check.official&&<p>Oficialus atsakymas: {check.official.eori} · {check.official.published_details?.name||'pavadinimas nepateiktas'} · {check.official.published_details?.country||'šalis nepateikta'}.</p>}
  {!!check.warnings?.length&&<p>Adreso skirtumas arba neužpildyti jo laukai — informacinė pastaba, patikros nestabdo. Spaudo rekvizitai neperrašomi.</p>}
  {report.source_document&&<a href={`/api/admin/draft_documents/${report.source_document.document_id}/download#page=${report.source_document.page}`} target="_blank" rel="noopener noreferrer">Peržiūrėti CMR originalą · {report.source_document.page} psl.</a>}
  {report.state!=='matched'&&<fieldset disabled={disabled||busy||!!pending.current||stale}>
   <legend>Operatoriaus sprendimas pagal originalą</legend>
   <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(200px,1fr))',gap:12,marginBottom:12}}>
    <label style={{display:'grid',gap:4}}>Pavadinimas spaude <input value={values.name} onChange={e=>change('name',e.target.value)} maxLength={200}/></label>
    <span style={{display:'grid',gap:4,maxWidth:140}}>Šalis <PartyCodeChoice kind="country" label="Vežėjo šalis" value={values.country} onChange={v=>change('country',v)} disabled={disabled||busy||!!pending.current||stale}/></span>
    <label style={{display:'grid',gap:4}}>EORI <input value={values.eori} onChange={e=>change('eori',e.target.value)} maxLength={17}/></label>
   </div>
   <p><label style={{display:'grid',gap:4}}>Sprendimo pagrindimas <input value={values.reason} onChange={e=>change('reason',e.target.value)} maxLength={1000}/></label></p>
   <label><input type="checkbox" checked={values.reviewed} onChange={e=>change('reviewed',e.target.checked)}/> Peržiūrėjau originalą ir oficialios patikros rezultatą.</label>
  </fieldset>}
  {stale&&<p role="alert">Patikros šaltiniai pasikeitė; jūsų įvestis palikta. <button type="button" disabled={busy||!!pending.current} onClick={()=>{setBound(report.review_fingerprint);setValues(v=>({...v,reviewed:false}));}}>Sutikrinti su nauja patikra</button></p>}
  {report.state!=='matched'&&<button type="button" disabled={disabled||busy||stale||(!pending.current&&(!values.reviewed||values.reason.trim().length<3||!values.name.trim()||!/^[A-Z]{2}$/i.test(values.country)||!/^[A-Z]{2}[A-Z0-9]{1,15}$/i.test(values.eori)))} onClick={()=>send()}>{pending.current?'Pakartoti tą patį sprendimą':'Patvirtinti vežėją šiai bylai'}</button>}
  {report.operator_decision?.current&&report.operator_decision.request.action==='confirm'&&<button type="button" disabled={disabled||busy||stale||!values.reviewed||values.reason.trim().length<3} onClick={()=>send('revoke')}>Atšaukti patvirtinimą</button>}
  {error&&<p role="alert">{error}</p>}{saved&&<p role="status">Sprendimas išsaugotas. Originalai ir organizacijų registras nepakeisti.</p>}
  {report.operator_decision&&<p>Sprendimo istorija: versija {report.operator_decision.revision}, darbuotojas #{report.operator_decision.actor_id}, {report.operator_decision.at}. {report.operator_decision.current?'Aktualus kontekstas.':'Ankstesnis sprendimas dabartiniams šaltiniams netaikomas.'}</p>}
  {!!report.decision_history?.length&&<details><summary>Visi vežėjo sprendimai ({report.decision_history.length})</summary><ul>{report.decision_history.map(e=><li key={e.receipt_sha256}>#{e.revision} · {e.action==='confirm'?'Patvirtinta':'Atšaukta'} · {e.name} · {e.country} · {e.eori} · darbuotojas #{e.actor_id} · {e.at} · {e.reason}</li>)}</ul></details>}
  <p>Operatoriaus patvirtinimas nėra oficialios patikros PASSED ir nesuteikia leidimo siųsti deklaraciją.</p>
 </section>;
}
