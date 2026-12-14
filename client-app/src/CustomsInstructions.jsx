import React,{useEffect,useRef,useState} from 'react';
import {apiGet,apiPost} from './api';

const topics={identification:'Deklaracija ir procedūra',documents:'Dokumentai ir leidimai',traders:'Dalyviai',valuation:'Vertė ir pristatymas',dates:'Datos',locations:'Šalys ir vietos',offices:'Muitinės įstaigos',goods:'Prekės',transport:'Transportas',statistics:'Statistika',guarantee:'Garantijos',security:'Saugos duomenys',unmapped:'TODO — susiejimas'};
const sources={confirmed_declaration_context:'patvirtintas deklaravimo kontekstas',dated_procedure_codelist:'procedūrų kodatorius',confirmed_document_register:'dokumentų registras',original_document:'originalas',authorisation_registry:'leidimų registras',invoice_party_roles:'INV nurodyti dalyvių vaidmenys',confirmed_organisation_registry:'organizacijų registras',operator_profile:'operatoriaus profilis',invoice:'INV',confirmed_valuation_inputs:'patvirtinti vertės skaičiavimo duomenys',dated_exchange_rate:'datuotas kursas',authoritative_customs_event:'muitinės įvykis',confirmed_presentation_event:'patvirtintas pateikimo faktas',transport_document:'transporto dokumentas',client_email:'kliento laiškas',confirmed_location_registry:'vietų registras',client_order:'užsakymas',dated_office_codelist:'įstaigų kodatorius',packing_list:'pakavimo lapas',certificate:'sertifikatas',confirmed_goods_registry:'prekių registras',carrier_email:'vežėjo laiškas',vehicle_registration:'transporto registracijos dokumentas',confirmed_transaction:'patvirtintas sandorio pobūdis',confirmed_guarantee_registry:'garantijų registras',confirmed_security_context:'patvirtintas saugos kontekstas'};

export default function CustomsInstructions({spec,tree}){
 const [index,setIndex]=useState(null),[dataset,setDataset]=useState(''),[day,setDay]=useState(''),[query,setQuery]=useState(''),[result,setResult]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const latest=useRef({});latest.current={spec,tree,dataset,day};
 useEffect(()=>{setDataset('');setDay('');setResult(null);setError('')},[spec.id]);
 useEffect(()=>{setResult(null)},[tree,dataset,day]);
 useEffect(()=>{let active=true;apiGet('/api/record-templates/forms/instructions').then(v=>{if(active)setIndex(v)}).catch(()=>{if(active)setError('Bendro instrukcijų sąrašo nepavyko įkelti. Deklaracijos duomenys nepakeisti.')});return()=>{active=false}},[]);
 const catalog=spec.instruction_catalog;
 if(!catalog)return null;
 const candidates=catalog.dataset_candidates||[];
 const rows=(catalog.fields||[]).filter(f=>[f.label,f.path,f.de,topics[f.topic]].join(' ').toLowerCase().includes(query.toLowerCase()));
 async function check(){
  const opened=latest.current;setBusy(true);setError('');
  try{const v=await apiPost('/api/record-templates/forms/instructions/check',{profile_id:spec.id,dataset,declaration_date:day,declaration:tree});if(Object.keys(opened).every(k=>latest.current[k]===opened[k]))setResult(v)}
  catch(e){if(latest.current.spec===opened.spec&&latest.current.tree===opened.tree)setError(e.message||'Patikra nepavyko; duomenys nepakeisti.')}
  finally{setBusy(false)}
 }
 return <details className="customs-instructions" style={{padding:10,border:'1px solid #9aa8b1',background:'#f4f4f4',color:'#202a30',margin:'8px 0'}}>
  <summary>Visų procedūrų pildymo instrukcijos ir šaltiniai</summary>
  <p>Rodyklė: 2026-11-02. Ši forma: {spec.label}. Susieti {catalog.field_count} laukai. Tai bendras pagrindas esamoms ir naujoms formoms.</p>
  <p role="status">Teisinių redakcijų patvirtinimas — TODO. Esamos patikros veikia; ši rodyklė nesuteikia leidimo siųsti deklaraciją ir nekeičia įvestų duomenų.</p>
  {error&&<p role="alert">{error}</p>}
  <details><summary>Visos procedūros ir šablonų susiejimas ({index?.datasets?.length||0})</summary>
   {index?<table><thead><tr><th>Duomenų rinkinys</th><th>Paskirtis</th><th>Formos susiejimas</th></tr></thead><tbody>{index.datasets.map(d=><tr key={d.id}><td>{d.id}</td><td>{d.label}</td><td>{d.bound_profiles.length?'Prijungta navigacija; teisinės sąlygos TODO':'TODO — tikslus formos susiejimas'}</td></tr>)}</tbody></table>:<p>Sąrašas įkeliamas…</p>}
  </details>
  {candidates.length>0?<div style={{display:'flex',gap:12,flexWrap:'wrap',alignItems:'end',margin:'10px 0'}}>
   <label>Duomenų rinkinys <select aria-label="Instrukcijų duomenų rinkinys" value={dataset} onChange={e=>setDataset(e.target.value)}><option value="">Pasirinkite kontekstui</option>{candidates.map(d=><option key={d} value={d}>{d} — {index?.datasets.find(v=>v.id===d)?.label||'Pildymo instrukcijos'}</option>)}</select></label>
   <label>Deklaracijos data <input aria-label="Instrukcijų deklaracijos data" type="date" value={day} onChange={e=>setDay(e.target.value)}/></label>
   <button type="button" disabled={!dataset||!day||busy} onClick={check}>{busy?'Tikrinama…':'Patikrinti instrukcijų kontekstą'}</button>
  </div>:<p>TODO — šiam pranešimui konkretus rodyklės duomenų rinkinys dar nesusietas; kito tipo taisyklės jam nepriskiriamos.</p>}
  {result?.context_conflicts?.length>0?<p role="alert">Pasirinktas instrukcijų kontekstas nesutampa su deklaracijos procedūra. Deklaracija nepakeista; pasirinkimą reikia sutikrinti.</p>:result&&<p role="status">Kontekstas patikrintas. {result.task_count} esamų patikrų peržiūros užduočių. Teisinės sąlygos dar nepatvirtintos; niekas neišsaugota ir neišsiųsta.</p>}
  <details><summary>Instrukcijų skyriai</summary>{catalog.groups?.map((g,i)=><p key={i}><strong>{g.label}</strong><br/>{g.instruction_excerpt.join(' · ')}<br/>TODO — pirminio teisės akto patikra.</p>)}</details>
  <label>Ieškoti lauko ir šaltinio <input aria-label="Instrukcijų laukų paieška" value={query} onChange={e=>setQuery(e.target.value)}/></label>
  <p>Rasta {rows.length}; rodoma iki 30 laukų. Paieška nekeičia formos.</p>
  <div style={{overflowX:'auto'}}><table><thead><tr><th>Laukas</th><th>Instrukcijų grupė</th><th>Kur ieškoti</th><th>Susiejimas</th></tr></thead><tbody>{rows.slice(0,30).map(f=><tr key={f.path}><td>{f.label}<small style={{display:'block'}}>{f.de||f.path}</small></td><td>{topics[f.topic]}</td><td>{f.source_kinds.map(v=>sources[v]||v).join(' → ')||'TODO'}</td><td>{f.system_managed?'Formuoja sistema':f.source_plan_status==='TODO'?'TODO — šaltinių planas':'Paieškos gairės; automatinis perkėlimas atskirai'}</td></tr>)}</tbody></table></div>
  <details><summary>Oficialūs šaltiniai ir atnaujinimų tvarka</summary>
   <p>Pokytis aptinkamas → tikrinama redakcija ir taikymo data → keičiama taisyklė bei testai → patvirtinamas naujas etalonas. Nepasiekiamas šaltinis nėra „nepasikeitė“.</p>
   <p>Šaltinių pokyčiai registruojami peržiūrai. Veikiančios taisyklės automatiškai neperrašomos.</p>
   {index?.official_links?.filter(v=>v.includes('/portal/lt/legalAct/')||v.includes('CELEX:')).map(v=><p key={v}><a href={v} target="_blank" rel="noreferrer">{v}</a></p>)}
  </details>
 </details>;
}
