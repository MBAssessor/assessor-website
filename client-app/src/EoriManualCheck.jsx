import React,{useEffect,useState} from 'react';
import {apiGet,apiPost} from './api';
import {manualEoris,officialEoriLabel} from './eoriManualInput';
export default function EoriManualCheck(){
 const [text,setText]=useState(''),[caps,setCaps]=useState(null),[busy,setBusy]=useState(false),[result,setResult]=useState(null),[error,setError]=useState('');
 const [history,setHistory]=useState(null);
 useEffect(()=>{let alive=true;apiGet('/api/reference-data/eori/manual-capabilities').then(v=>{if(alive)setCaps(v)}).catch(()=>{if(alive)setError('Patikros galimybių gauti nepavyko.')});return()=>{alive=false}},[]);
 let values=[],inputError='';try{values=manualEoris(text)}catch(e){inputError=e.message}
 const signature=JSON.stringify(values),current=result?.signature===signature&&values.length?result.value:null;
 async function check(){if(busy)return;setError('');let numbers;try{numbers=manualEoris(text)}catch(e){setError(e.message);return}
  setBusy(true);setResult(null);try{const value=await apiPost('/api/reference-data/eori/manual-check',{numbers,consent:true},{headers:{'X-EORI-Action':'check'}});setResult({signature:JSON.stringify(numbers),value})}
  catch(e){setError(e.status===429?'Patikros kartojamos per greitai. Pabandykite vėliau.':'Patikra nepavyko. Tai nereiškia, kad numeris negalioja.')}finally{setBusy(false)}
 }
 async function showHistory(){setError('');try{setHistory((await apiGet('/api/reference-data/eori/checks')).items)}catch{setError('Ankstesnių patikrų gauti nepavyko.')}}
 async function showReceipt(id){setError('');try{const value=await apiGet('/api/reference-data/eori/checks/'+encodeURIComponent(id));const numbers=value.results.map(r=>r.eori);setText(numbers.join('\n'));setResult({signature:JSON.stringify(numbers),value:{...value,notice:'Ankstesnis oficialus atsakymas. Nauja užklausa Europos Komisijai neatlikta.'}})}catch{setError('Patikros atsakymo gauti nepavyko.')}}
 return <section aria-label="Savarankiška EORI patikra" style={{background:'#f0f0f0',color:'#111',border:'1px solid #a0a8a6',padding:14,margin:'10px 0'}}>
  <h3>EORI patikra</h3><p><strong>Informacinis įrankis.</strong> Išorinės sistemos sutrikimas neblokuoja deklaracijos pildymo ar išsaugojimo.</p><p>Įveskite numerį ir patikrinkite Europos Komisijoje. Organizacijos kortelės kurti nereikia.</p>
  <label>EORI numeriai (iki 10, po vieną eilutėje)<textarea aria-label="Tikrinami EORI numeriai" rows={3} maxLength={1024} value={text} onChange={e=>setText(e.target.value)} style={{display:'block',background:'#fff',color:'#111',width:'100%',maxWidth:600}}/></label>
  {text&&inputError&&<p role="status">{inputError}</p>}
  <p>Paspaudus mygtuką Europos Komisijai bus perduoti tik įvesti EORI numeriai. Patikra nekeičia jūsų registrų ar deklaracijų.</p>
  <button type="button" disabled={busy||!values.length||!caps?.live_enabled} onClick={check}>{busy?'Tikrinama…':'Patikrinti įvestus EORI Europos Komisijoje'}</button>
  {' '}<button type="button" disabled={busy} onClick={showHistory}>Mano patikrų istorija</button>
  {history&&<div aria-label="Mano EORI patikros">{!history.length&&<p>Ankstesnių patikrų nėra.</p>}{history.map(h=><p key={h.receipt_id}><button type="button" disabled={busy} onClick={()=>showReceipt(h.receipt_id)}>{h.results.map(r=>r.eori).join(', ')} · {new Date(h.retrieved_at).toLocaleString('lt-LT',{timeZone:'Europe/Vilnius'})}</button></p>)}</div>}
  {caps&&!caps.live_enabled&&<p role="status">Išorinė patikra šioje aplinkoje dar neįjungta.</p>}
  {error&&<p role="alert">{error}</p>}
  {current&&<div role="status"><p>{current.notice}</p>{current.results?.length>0&&<table><thead><tr><th>EORI</th><th>Patikra</th><th>Oficialus atsakymas</th><th>Viešas pavadinimas</th></tr></thead><tbody>{current.results.map(r=><tr key={r.eori}><td>{r.eori}</td><td>{r.tested?'TESTED':'NEPATIKRINTA'}{r.passed?' / PASSED':''}</td><td>{officialEoriLabel(r.provider_status_description)}</td><td>{r.published_details?.name||'Neskelbiamas'}</td></tr>)}</tbody></table>}
   {current.retrieved_at&&<p>Patikrinta: {new Date(current.retrieved_at).toLocaleString('lt-LT',{timeZone:'Europe/Vilnius'})} (Lietuvos laiku)</p>}
   {current.state==='official_response_received'&&<p><a href={'/api/reference-data/eori/checks/'+encodeURIComponent(current.receipt_id)+'/response.xml'}>Atsisiųsti originalų oficialų atsakymą (XML)</a></p>}
  </div>}
  {result&&!current&&<p role="status">Ankstesnis atsakymas netaikomas pakeistiems numeriams. Originalas liko patikros istorijoje.</p>}
  <p>Neprieinama paslauga nėra negaliojantis numeris. Ši patikra nepakeičia atstovavimo, AEO, REX ar muitinės leidimų patikrų.</p>
 </section>
}
