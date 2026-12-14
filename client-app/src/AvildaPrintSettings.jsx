import React,{useState,useRef,useEffect} from 'react';
import {printScopeSummary} from './emJournalPrintScope.mjs';
import {defaultPrintSettings,validatePrintSettings,captureJournalTable,buildJournalPrint} from './emJournalPrint.mjs';

export default function AvildaPrintSettings({value,onChange,onCollect,busy=false,printScope,compact=false}){
 const p={...defaultPrintSettings(),...value},[html,setHtml]=useState(''),[error,setError]=useState('');const preview=useRef(null);
 const [progress,setProgress]=useState(null),[review,setReview]=useState(false),[actualTotal,setActualTotal]=useState(null);
 const scopeKey=JSON.stringify(printScope);const summary=printScope?printScopeSummary({...printScope,total:actualTotal??printScope.total}):null;
 const [collecting,setCollecting]=useState(false),[count,setCount]=useState(null);const control=useRef(null),generation=useRef(0);
 useEffect(()=>{setHtml('');setCount(null);setReview(false);setActualTotal(null);setError('');control.current?.abort();setCollecting(false);return()=>{generation.current++;control.current?.abort();};},[onCollect,scopeKey]);
 const change=(key,value)=>{onChange({...p,[key]:value});setHtml('');setCount(null);setError('');};
 function show(){try{setCount(null);setHtml(buildJournalPrint(captureJournalTable(document),validatePrintSettings(p)));setError('');}catch(e){setError(e.message);}}
 async function showAll(approved=false){
  if(collecting||busy||!onCollect||printScope&&printScope.total===null)return;
  if(summary?.warning&&!approved){setHtml('');setCount(null);setReview(true);return;}
  setReview(false);
  let options;try{options=validatePrintSettings({...p,paper:'A3'});}catch(e){setError(e.message);return;}
  const id=++generation.current;control.current=new AbortController();setCollecting(true);setProgress(null);setError('');setHtml('');setCount(null);
  try{const table=await onCollect(control.current.signal,(done,total)=>{if(id===generation.current)setProgress({done,total});},{allowLarge:approved});if(id!==generation.current)return;setHtml(buildJournalPrint(table,options));setCount(table.total);}
  catch(e){if(id===generation.current&&!control.current.signal.aborted){setError(e.message);if(Number.isSafeInteger(e.printTotal)){setActualTotal(e.printTotal);setReview(true);}}}
  finally{if(id===generation.current)setCollecting(false);}
 }
 const layout=<>
  <fieldset disabled={busy||collecting} className="avp-print-layout"><legend>Spausdinimo nustatymai</legend>
   <div className="avp-print-paper"><label>Lapo dydis:<select value={p.paper} onChange={e=>change('paper',e.target.value)}><option>A4</option><option value="A3">A3 · Web Assessor</option></select></label><label>Lapo orientacija:<select value={p.orientation} onChange={e=>change('orientation',e.target.value)}><option value="landscape">Horizontali</option><option value="portrait">Vertikali</option></select></label><label><input type="checkbox" checked={p.lines} onChange={e=>change('lines',e.target.checked)}/>Eilutės atskirtos linijomis</label></div>
   {['header','body'].map(prefix=><div className="avp-print-font" key={prefix}><label>{prefix==='header'?'Antraščių šriftas:':'Bendras šriftas:'}<select disabled value="Times New Roman" aria-label={`${prefix} šriftas`}><option>Times New Roman</option></select></label><input aria-label={`${prefix==='header'?'Antraščių':'Bendro'} šrifto dydis`} type="number" min={6} max={24} step={1} value={p[prefix+'_size']} onChange={e=>change(prefix+'_size',e.target.value===''?'':Number(e.target.value))}/><div className="avp-print-style" role="group" aria-label={`${prefix} stilius`}>{[['bold','B'],['italic','I'],['underline','U']].map(([key,label])=><button key={key} className={`avp-font-${label}`} type="button" aria-label={`${prefix} ${label}`} aria-pressed={p[prefix+'_'+key]} onClick={()=>change(prefix+'_'+key,!p[prefix+'_'+key])}>{label}</button>)}{[['left','Kairėje'],['center','Centre'],['right','Dešinėje']].map(([key,label])=><button key={key} type="button" title={label} aria-label={`${prefix} lygiavimas ${label}`} aria-pressed={p[prefix+'_align']===key} onClick={()=>change(prefix+'_align',key)}>≡</button>)}</div></div>)}
   <div className="avp-print-margins">{[['top','Viršutinė'],['bottom','Apatinė'],['left','Kairė'],['right','Dešinė']].map(([key,label])=><label key={key}>{label} paraštė, mm:<input type="number" min={0} max={50} step={1} value={p['margin_'+key]} onChange={e=>change('margin_'+key,e.target.value===''?'':Number(e.target.value))}/></label>)}</div>
  </fieldset>
  <fieldset disabled={busy||collecting} className="avp-print-headers"><legend>Spausdinimo antraštės</legend>
   <label><input type="checkbox" checked={p.show_datetime} onChange={e=>change('show_datetime',e.target.checked)}/>Data ir laikas</label>
   <div className="avp-print-page-number"><label><input type="checkbox" checked={p.page_numbers} onChange={e=>{onChange({...p,page_numbers:e.target.checked,margin_bottom:e.target.checked?Math.max(10,Number(p.margin_bottom)||0):p.margin_bottom});setHtml('');setCount(null);setError('');}}/>Puslapio numeris</label><select disabled aria-label="Puslapio numerio vieta"><option>Apačia centras</option></select></div>
   <label><input type="checkbox" checked={p.repeat_headers} onChange={e=>change('repeat_headers',e.target.checked)}/>Kartoti antraštes kiekviename lape</label>
   <label><input type="checkbox" checked={p.show_title} onChange={e=>change('show_title',e.target.checked)}/>Puslapio antraštė</label><input type="text" aria-label="Puslapio antraštės tekstas" maxLength={160} value={p.title} onChange={e=>change('title',e.target.value)}/>
  </fieldset>
  <p className="avp-print-todo">Numeriai „puslapis / iš viso“ pateikiami spausdinant arba PDF; apatinė paraštė bent 10 mm. Kartojami įjungti pavadinimas, data ir stulpelių antraštės. Naršyklės spausdinimo lange išjunkite jos papildomas antraštes ir poraštes. Numeravimui reikia Chrome / Edge 131 ar naujesnės versijos. TODO · Kitos numerio pozicijos, kiti šriftai ir neišskleistos Avildos parinktys.</p>
 </>;
 return <div className="avp-print avp-print-reference">
  {summary&&<section className="em-print-scope" aria-label="Spaudinio atranka"><strong>Aktyvi spaudinio atranka</strong><p>{summary.period}</p><p>Paieška: {summary.search} · Būsena: {summary.status} · Pranešimai: {summary.reading}</p><p>Atrinkta įrašų: {summary.total===null?'skaičiuojama…':summary.total}. Spausdinami visi atrinkti įrašai, ne vien atvertas puslapis.</p></section>}
  <p className="avp-print-status">Galite paruošti visus pagal aktyvų žurnalo filtrą atrinktus įrašus viename A3 spaudinyje. Taikomi žurnale matomi stulpeliai; profilio juodraščio filtras netaikomas, kol jo neišsaugojote ir nepritaikėte.</p>
  {compact?<details className="em-print-layout-details"><summary>Maketo ir antraščių parinktys</summary>{layout}</details>:layout}
  <div className="avp-print-current"><button type="button" disabled={busy||collecting||!onCollect||printScope&&printScope.total===null} onClick={()=>showAll()}>Visi pagal filtrą · A3</button><button type="button" disabled={busy||collecting} onClick={show}>Tik atvertas puslapis</button><p>Į spaudinį įtraukiami visi pagal pritaikytus filtrus atrinkti įrašai. Jei viso rinkinio paruošti nepavyksta, dalinis rezultatas nespausdinamas.</p></div>
  {review&&<section role="alert" className="em-print-volume-warning"><strong>Patikrinkite spaudinio apimtį</strong><p>Atrinkta įrašų: {summary?.total??actualTotal}. {summary&&!printScope.filters.date_from&&!printScope.filters.date_to?'Laikotarpis neapribotas. ':''}Didelis spaudinys gali užtrukti ir pareikalauti daug atminties. Patartina siaurinti laikotarpį ar kitus filtrus. Tikslų lapų skaičių parodo naršyklės spausdinimo peržiūra.</p><button type="button" disabled={busy} onClick={()=>setReview(false)}>Grįžti prie filtrų</button><button type="button" disabled={busy} onClick={()=>showAll(true)}>Suprantu apimtį – ruošti A3</button></section>}
  {collecting&&<p role="status">Renkami visi pagal filtrą atrinkti įrašai… {progress&&`${progress.done} iš ${progress.total}`}</p>}
  {count!==null&&<p role="status">Spaudiniui paruošta įrašų: {count}. Formatas: A3.</p>}
  {error&&<p role="alert">{error}</p>}
  {html&&<section aria-label="Spaudinio peržiūra"><iframe className="avp-print-preview" ref={preview} title="EM žurnalo spaudinys" sandbox="allow-same-origin allow-modals" srcDoc={html}/><button type="button" disabled={busy} onClick={()=>preview.current?.contentWindow.print()}>Spausdinti</button><button type="button" onClick={()=>setHtml('')}>Uždaryti spaudinio peržiūrą</button></section>}
 </div>;
}
