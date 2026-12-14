import React,{useEffect,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {apiGet} from './api';
import {referenceLabel} from './referenceLabel';
import {partyStatusOptions,partyReferenceChoiceEnabled,partyReferenceLookupUrl,partyChoiceCanApply} from './partyCardChoices';
import './PartyCardChoices.css';

// Registry metadata choices. None of these controls changes customs participant
// roles, canonical declaration fields, or the separate AEO certificate number.
export default function PartyCodeChoice({kind,value='',onChange,disabled=false,label,onOpenChange}){
 const [open,setOpen]=useState(false),[q,setQ]=useState(''),[offset,setOffset]=useState(0),[data,setData]=useState(null),[error,setError]=useState('');
 const [day]=useState(()=>{const now=new Date();return new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,10)});
 const current=useRef({disabled,value,onChange,onOpenChange});current.current={disabled,value,onChange,onOpenChange};
 const opened=useRef(null),country=kind==='country';
 const show=()=>{if(disabled)return;opened.current=value;setQ('');setOffset(0);setData(null);setError('');current.current.onOpenChange?.(true);setOpen(true)};
 const close=()=>{setOpen(false);opened.current=null;current.current.onOpenChange?.(false)};
 useEffect(()=>()=>{if(opened.current!==null)current.current.onOpenChange?.(false)},[]);
 const stale=open&&opened.current!==value;
 const guarantee=kind==='guarantee',choiceTitle=country?'Šalies pasirinkimas':guarantee?'Garantijos rūšies pasirinkimas':'AEO tipo pasirinkimas',searchLabel=country?'Ieškoti šalies':guarantee?'Ieškoti garantijos rūšies':'Ieškoti AEO tipo';
 useEffect(()=>{
  if(!open||kind==='status'||disabled||stale)return;
  const controller=new AbortController();setData(null);setError('');
  const timer=setTimeout(()=>apiGet(partyReferenceLookupUrl(kind,{q,day,offset}),{signal:controller.signal})
   .then(result=>{if(!controller.signal.aborted)setData(result)})
   .catch(e=>{if(!controller.signal.aborted)setError(e.message)}),150);
  return()=>{clearTimeout(timer);controller.abort()};
 },[open,kind,disabled,stale,q,day,offset]);
 const choose=row=>{
  if(!partyChoiceCanApply({kind,row,data,day,initialValue:opened.current,currentValue:current.current.value,disabled:current.current.disabled}))return;
  current.current.onChange(row.code);close();
 };
 if(kind==='status')return <select className="party-status-choice" aria-label={label} value={value} disabled={disabled} onChange={e=>{if(!current.current.disabled)current.current.onChange(e.target.value)}}>{partyStatusOptions(value).map(row=><option key={row.code} value={row.code}>{row.label}</option>)}</select>;
 return <span className={'party-card-code-choice party-card-code-'+kind}>
  <input aria-label={label} value={value} maxLength={Math.max(country?2:guarantee?3:35,value.length)} readOnly={disabled} onChange={e=>{if(!current.current.disabled)current.current.onChange(country?e.target.value.toUpperCase():e.target.value)}} onKeyDown={e=>{if(e.key==='F3'&&!e.ctrlKey&&!e.altKey&&!e.metaKey){e.preventDefault();show()}}}/>
  <button type="button" className="party-card-choice-trigger" aria-label={label+' – pasirinkti'} title={label+' – pasirinkti (F3)'} disabled={disabled} onClick={show}>↓</button>
  {open&&<FieldDialog portal title={choiceTitle} className="party-card-choice-dialog" onClose={close}>
   <label className="party-card-choice-search">{country?'Kodas arba šalies pavadinimas':'Kodas arba pavadinimas'}<input autoFocus aria-label={searchLabel} value={q} maxLength={150} onChange={e=>{setQ(e.target.value);setOffset(0)}}/></label>
   {stale&&<p role="alert">Reikšmė pasikeitė. Uždarykite pasirinkimą ir atverkite jį iš naujo.</p>}
   {error&&<p role="alert">Žinyno nepavyko gauti. {error}</p>}
   {!data&&!error&&!disabled&&!stale&&<p role="status">Įkeliamas žinynas…</p>}
   <div className="party-card-choice-grid"><table aria-label={country?'Šalių sąrašas':guarantee?'Garantijos rūšys':'AEO tipai'}><thead><tr><th>Kodas</th><th>Pavadinimas</th><th/></tr></thead><tbody>{(data?.items||[]).map((row,i)=><tr key={row.code+'-'+i} aria-selected={row.code===value} onDoubleClick={()=>choose(row)}><td>{row.code}</td><td>{referenceLabel(row.label)||'Aprašymo nėra'}</td><td><button type="button" disabled={disabled||stale||!partyReferenceChoiceEnabled(kind,row,day,data?.list?.id)} onClick={()=>choose(row)}>Pasirinkti {row.code}</button></td></tr>)}</tbody></table></div>
   {data&&!data.items.length&&<p>Įrašų pagal šią paiešką nerasta.</p>}
   {data&&<div className="party-card-choice-pages"><button type="button" disabled={!offset||disabled||stale} onClick={()=>setOffset(n=>Math.max(0,n-50))}>Ankstesni</button><button type="button" disabled={!data.has_more||disabled||stale} onClick={()=>setOffset(n=>n+50)}>Kiti</button></div>}
   <p className="party-card-choice-note">Dabartinis įrašas keičiamas tik pasirinkus reikšmę. Uždarius jis lieka nepakeistas.</p>
  </FieldDialog>}
 </span>;
}
export {PartyCodeChoice};
