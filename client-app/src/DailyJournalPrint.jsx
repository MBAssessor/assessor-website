import React,{useState,useEffect,useRef} from 'react';
import {useWorkWindowActive} from './WorkWindowContext';
import AvildaPrintSettings from './AvildaPrintSettings';
import {validateFilters} from './emJournalFilterProfiles.mjs';
export default function DailyJournalPrint({filters,total,busy,value,onChange,onApply,onCollect,onClose}){
 const dialog=useRef(null),close=useRef(onClose),opener=useRef(null),focused=useRef(null);close.current=onClose;
 const active=useWorkWindowActive(),activeRef=useRef(active);activeRef.current=active;
 const [draft,setDraft]=useState({...filters}),[error,setError]=useState('');
 useEffect(()=>{setDraft({...filters});setError('');},[filters]);
 useEffect(()=>{if(!active)return;const root=dialog.current;if(!opener.current)opener.current=document.activeElement;if(focused.current?.isConnected)focused.current.focus();else root?.querySelector('input')?.focus();const key=e=>{if(!activeRef.current)return;if(e.key==='Escape'){e.preventDefault();close.current();}if(e.key==='Tab'&&root){const nodes=[...root.querySelectorAll('button,input,select,summary,[tabindex="0"]')].filter(n=>!n.disabled&&n.getClientRects().length);if(!nodes.length)return;const first=nodes[0],last=nodes[nodes.length-1];if(e.shiftKey&&(document.activeElement===first||!root.contains(document.activeElement))){e.preventDefault();last.focus();}else if(!e.shiftKey&&(document.activeElement===last||!root.contains(document.activeElement))){e.preventDefault();first.focus();}}};document.addEventListener('keydown',key);return()=>{document.removeEventListener('keydown',key);if(root?.contains(document.activeElement))focused.current=document.activeElement;if(activeRef.current&&opener.current?.isConnected)opener.current.focus();};},[active]);

 const changed=JSON.stringify(draft)!==JSON.stringify(filters);
 const field=(key,value)=>setDraft(current=>({...current,[key]:value}));
 return <div className="em-daily-print-backdrop"><section ref={dialog} role="dialog" aria-modal="true" aria-label="EM žurnalo spausdinimas" className="em-daily-print-dialog">
  <header><h2>EM žurnalo spausdinimas</h2><button type="button" onClick={onClose}>Uždaryti spausdinimą</button></header>
  <fieldset className="em-daily-print-filters"><legend>Laikotarpis ir filtrai</legend>
   <label>Nuo (UTC)<input type="date" value={draft.date_from} onInput={e=>field('date_from',e.currentTarget.value)} onChange={e=>field('date_from',e.target.value)}/></label>
   <label>Iki (UTC, imtinai)<input type="date" value={draft.date_to} onInput={e=>field('date_to',e.currentTarget.value)} onChange={e=>field('date_to',e.target.value)}/></label>
   <label>LRN / MRN<input value={draft.q} maxLength={200} onChange={e=>field('q',e.target.value)}/></label>
   <label>Proceso būsena<select value={draft.status} onChange={e=>field('status',e.target.value)}>{[['','Visos'],['draft','Juodraštis'],['validated','Patikrinta'],['frozen','Užfiksuota'],['submitted','Pateikta'],['accepted','Priimta'],['rejected','Atmesta'],['closed','Uždaryta']].map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>
   <label>Pranešimai<select value={draft.reading} onChange={e=>field('reading',e.target.value)}><option value="all">Visi</option><option value="unread">Neskaityti</option><option value="read">Skaityti</option></select></label>
   <button type="button" disabled={busy||!changed} onClick={()=>{try{onApply(validateFilters(draft));setError('');}catch{setError('Patikrinkite laikotarpį: pradžios data negali būti vėlesnė už pabaigos datą.');}}}>Taikyti spausdinimo filtrus</button>
  </fieldset>
  <p>Filtrai taikomi ir žurnalui. Profilis neperrašomas. Laikotarpis tikrinamas UTC; datos spaudinyje rodomos naršyklės vietos laiku.</p>
  {changed&&<p role="status">Yra nepritaikytų filtrų. Pirmiausia paspauskite „Taikyti spausdinimo filtrus“.</p>}
  {error&&<p role="alert">{error}</p>}
  <AvildaPrintSettings compact value={value} onChange={onChange} onCollect={onCollect} busy={busy||changed} printScope={{filters,total}}/>
 </section></div>;
}
