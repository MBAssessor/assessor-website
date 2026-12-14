import React, {useEffect,useState} from 'react';
import {api} from './api';
import FieldDialog from './FieldDialog';
import {referenceLabel} from './referenceLabel';
import {goodsUnitDay} from './goodsUnitChoices';
import './GoodsReferencePicker.css';

export default function GoodsCurrencyPicker({value,disabled,label,onChange}) {
  const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[offset,setOffset]=useState(0),[result,setResult]=useState(null),[error,setError]=useState('');
  const day=goodsUnitDay(),key=JSON.stringify([query,offset,day]);
  useEffect(()=>{
    if(!open||disabled)return;
    const controller=new AbortController();setResult(null);setError('');
    api('/api/reference-data/lists/18LT?'+new URLSearchParams({q:query,on:day,include_expired:'false',offset:String(offset)}),{signal:controller.signal})
      .then(data=>{if(controller.signal.aborted)return;if(data.list?.id!=='18LT'||data.on!==day||!Array.isArray(data.items)||typeof data.has_more!=='boolean')throw new Error('Valiutų žinyno atsakymas nepatvirtintas.');setResult({key,data});})
      .catch(e=>{if(!controller.signal.aborted)setError(e.message||'Valiutų patikrinti nepavyko.');});
    return()=>controller.abort();
  },[open,disabled,key]);
  const current=result?.key===key?result.data:null;
  const items=(current?.items||[]).filter(row=>/^[A-Z]{3}$/.test(row.code)&&(!row.valid_from||row.valid_from<=day)&&(!row.valid_to||row.valid_to>=day));
  return <><button type="button" disabled={disabled} aria-label={label+' — pasirinkti iš kodatoriaus'} onClick={()=>{setQuery('');setOffset(0);setOpen(true)}} style={{minWidth:100,whiteSpace:'nowrap'}}>{value||'Pasirinkti'} ▾</button>
    {open&&<FieldDialog portal className="goods-reference-picker" title="Valiuta — kodatorius" onClose={()=>setOpen(false)}>
      <p>Deklaracijos sąskaitos valiutų žinynas 18LT · data {day}.</p>
      <label>Kodas arba pavadinimas <input autoFocus value={query} maxLength={150} onChange={e=>{setQuery(e.target.value);setOffset(0)}}/></label>
      {error&&<p role="alert">{error}</p>}{!current&&!error&&<p role="status">Įkeliamos valiutos…</p>}
      {current&&<><table><thead><tr><th>Kodas</th><th>Pavadinimas</th><th/></tr></thead><tbody>{items.map(row=><tr key={row.code}><td>{row.code}</td><td>{referenceLabel(row.label)}</td><td><button type="button" disabled={disabled} onClick={()=>{if(!disabled&&result?.key===key&&items.some(item=>item.code===row.code)){onChange(row.code);setOpen(false);}}}>Pasirinkti {row.code}</button></td></tr>)}</tbody></table>
      {!items.length&&<p>Valiutų nerasta.</p>}<button type="button" disabled={!offset} onClick={()=>setOffset(v=>Math.max(0,v-50))}>Ankstesni</button><button type="button" disabled={!current.has_more} onClick={()=>setOffset(v=>v+50)}>Kiti</button><p>Žinyno versija: {current.list.version||'nenurodyta'}. Sumos ir valiutų kursai automatiškai neperskaičiuojami.</p></>}
    </FieldDialog>}
  </>;
}
