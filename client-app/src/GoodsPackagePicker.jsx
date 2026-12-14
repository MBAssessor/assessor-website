import React, {useEffect,useState} from 'react';
import {api} from './api';
import FieldDialog from './FieldDialog';
import {referenceLabel} from './referenceLabel';
import {goodsUnitDay} from './goodsUnitChoices';
import {packageChoices} from './packageChoices';
import './GoodsReferencePicker.css';

export default function GoodsPackagePicker({value,disabled,label,onChange}) {
 const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[offset,setOffset]=useState(0),[result,setResult]=useState(null),[error,setError]=useState('');
 const day=goodsUnitDay(),key=JSON.stringify([query,offset,day]);
 useEffect(()=>{
  if(!open||disabled)return;
  const controller=new AbortController();setResult(null);setError('');
  api('/api/reference-data/lists/437COM?'+new URLSearchParams({q:query,on:day,include_expired:'false',offset:String(offset)}),{signal:controller.signal})
   .then(data=>{if(controller.signal.aborted)return;const items=packageChoices(data,day);setResult({key,data,items});})
   .catch(e=>{if(!controller.signal.aborted)setError(e.message||'Pakuočių kodatoriaus patikrinti nepavyko.');});
  return()=>controller.abort();
 },[open,disabled,key]);
 const current=result?.key===key?result:null;
 return <><button type="button" disabled={disabled} aria-label={label+' — pasirinkti iš kodatoriaus'} onClick={()=>{setQuery('');setOffset(0);setOpen(true)}} style={{minWidth:110,whiteSpace:'nowrap'}}>{value||'Pasirinkti'} ▾</button>
  {open&&<FieldDialog portal className="goods-reference-picker" title="Pakuotės rūšis — kodatorius" onClose={()=>setOpen(false)}>
   <p>Deklaracijos pakuočių rūšių žinynas 437COM · galiojimo data {day}. Pasirinkimas nekeičia pakuočių skaičiaus ar ženklinimo.</p>
   <label>Kodas arba pavadinimas <input autoFocus value={query} maxLength={150} onChange={e=>{setQuery(e.target.value);setOffset(0)}}/></label>
   {error&&<p role="alert">{error}</p>}{!current&&!error&&<p role="status">Įkeliamas pakuočių kodatorius…</p>}
   {current&&<><table><thead><tr><th>Kodas</th><th>Pavadinimas</th><th/></tr></thead><tbody>{current.items.map(row=><tr key={row.code}><td>{row.code}</td><td>{referenceLabel(row.label)}</td><td><button type="button" disabled={disabled} onClick={()=>{if(!disabled&&current.key===key){onChange(row.code);setOpen(false);}}}>Pasirinkti {row.code}</button></td></tr>)}</tbody></table>
    {!current.items.length&&<p>Kodų nerasta. Nežinoma pakuotė lieka TODO.</p>}
    <button type="button" disabled={!offset} onClick={()=>setOffset(v=>Math.max(0,v-50))}>Ankstesni</button><button type="button" disabled={!current.data.has_more} onClick={()=>setOffset(v=>v+50)}>Kiti</button>
    <p>Žinyno versija {current.data.list.version||'nenurodyta'} · atnaujinta {current.data.list.last_change||'nenurodyta'}. Tai vietinė žinyno kopija; kodas nėra automatinis siuntos patvirtinimas.</p></>}
  </FieldDialog>}
 </>;
}
