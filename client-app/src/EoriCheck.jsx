import React,{useState} from 'react';
import {apiGet,apiPost} from './api';
const PAGE='https://ec.europa.eu/taxation_customs/dds2/eos/eori_validation.jsp?Lang=lt';
export default function EoriCheck({party,dirty=false}){
 const [open,setOpen]=useState(false),[caps,setCaps]=useState(null),[result,setResult]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const signature=JSON.stringify([party.id,party.version,party.eori]);
 async function show(){setOpen(v=>!v);if(open)return;setError('');try{setCaps(await apiGet('/api/reference-data/eori/capabilities'))}catch{setError('EORI patikros galimybių dabar gauti nepavyko.')}}
 async function check(){if(busy||dirty||!party.id||!caps?.live_enabled)return;setBusy(true);setError('');setResult(null);const bound=signature;
  try{const value=await apiPost('/api/reference-data/eori/check',{parties:[{party_id:party.id,expected_version:party.version,expected_eori:party.eori}],consent:true},{headers:{'X-EORI-Action':'check'}});setResult({signature:bound,value})}
  catch(e){setError(e.status===409?'Registro įrašas pasikeitė. Atnaujinkite kortelę prieš naują patikrą.':e.status===429?'Patikra jau vyksta arba kartojama per greitai. Pabandykite vėliau.':'EORI patikra nepavyko; tai nereiškia, kad numeris negalioja.')}
  finally{setBusy(false)}
 }
 const current=result?.signature===signature&&!dirty?result.value:null;
 return <section aria-label="Oficiali EORI patikra" className="registry-card-notice">
  <button type="button" onClick={show} aria-expanded={open}>EORI patikra Europos Komisijoje</button>
  {open&&<div><p>Informacinė patikra. Išorinės sistemos sutrikimas neblokuoja deklaracijos pildymo ar išsaugojimo.</p><p>Tikrinamas numeris: <strong>{party.eori||'Nenurodytas'}</strong>. Paspaudus patikros mygtuką, Europos Komisijai siunčiamas tik EORI numeris. Duomenys kortelėje ir deklaracijoje nekeičiami.</p>
   {dirty&&<p role="status">Pirmiausia išsaugokite arba atšaukite kortelės pakeitimus. Ankstesnis atsakymas pakeistam numeriui netaikomas.</p>}
   {caps&&!caps.live_enabled&&<p role="status">Išorinė patikra dar neįjungta. Tikri numeriai neišsiųsti.</p>}
   <button type="button" disabled={busy||dirty||!party.id||!party.eori||!caps?.live_enabled} onClick={check}>{busy?'Tikrinama…':'Patikrinti EORI — siųsti numerį Europos Komisijai'}</button>{' '}
   <a href={PAGE} target="_blank" rel="noopener noreferrer">Oficialus EORI patikros puslapis</a>
   {error&&<p role="alert">{error}</p>}
   {current&&<div role="status"><p>{current.notice}</p>{current.results?.map(r=><p key={r.eori}><strong>{r.tested?'TESTED':''}{r.passed?' / PASSED':''}</strong> · {r.eori}: {r.provider_status_description} (paslaugos kodas {r.provider_status_code}){r.published_details.name?' · '+r.published_details.name:''}</p>)}{current.retrieved_at&&<p>Gauta: {current.retrieved_at} · Atsakymo žyma: {current.receipt_id}</p>}</div>}
   {result&&!current&&<p role="status">Ankstesnis atsakymas neberodomas, nes pasikeitė kortelė arba numeris.</p>}
   <p>Galiojantis EORI gali būti pateiktas be viešo pavadinimo ar adreso. Ši patikra nepatvirtina AEO, REX, MT sutarties ar atstovavimo teisės.</p>
  </div>}
 </section>
}
