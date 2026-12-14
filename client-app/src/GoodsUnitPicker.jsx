import React, {useEffect, useState} from 'react';
import {api} from './api';
import FieldDialog from './FieldDialog';
import {referenceLabel} from './referenceLabel';
import {goodsUnitDay, loadGoodsUnitChoices} from './goodsUnitChoices';
import './GoodsReferencePicker.css';

export default function GoodsUnitPicker({value, code, country, disabled, label, onChange}) {
  const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[result,setResult]=useState(null),[error,setError]=useState('');
  const day=goodsUnitDay(),key=JSON.stringify([code,country,day]);
  useEffect(()=>{
    if (!open || disabled) return;
    const controller=new AbortController();setResult(null);setError('');
    loadGoodsUnitChoices(api,code,country,day,controller.signal).then(data=>{if(!controller.signal.aborted)setResult({key,data})}).catch(e=>{if(!controller.signal.aborted)setError(e.message||'Vienetų patikrinti nepavyko.');});
    return()=>controller.abort();
  },[open,disabled,key]);
  const current=result?.key===key?result.data:null;
  const items=(current?.items||[]).filter(row=>(row.code+' '+referenceLabel(row.label)).toLocaleLowerCase('lt').includes(query.toLocaleLowerCase('lt')));
  return <><button type="button" disabled={disabled} aria-label={label+' — pasirinkti iš kodatoriaus'} onClick={()=>{setQuery('');setOpen(true)}} style={{whiteSpace:'nowrap',minWidth:100}}>{value||'Pasirinkti'} ▾</button>
    <small style={{display:'block',maxWidth:160,marginTop:4}}>{!code?'Prekės kodas TODO':current?.items.some(row=>row.code===value)?`Susieta su ${code}`:`Patikrinti pagal ${code}`}</small>
    {open&&<FieldDialog portal className="goods-reference-picker" title="Vnt. — vienetų kodatorius" onClose={()=>setOpen(false)}>
      <p>Prekės kodas: {code||'TODO'} · data {day}. KN apskaitos vienetas, kodas tikrinamas 23CMP žinyne.</p>
      <label>Kodas arba pavadinimas <input autoFocus value={query} maxLength={150} onChange={e=>setQuery(e.target.value)}/></label>
      {error&&<p role="alert">{error}</p>}
      {!current&&!error&&<p role="status">Tikrinami vienetai…</p>}
      {current&&<><p>{current.notice} {current.sourceNotice} Žinyno versija: {current.version||'nenurodyta'}.</p><table><thead><tr><th>Kodas</th><th>Pavadinimas</th><th/></tr></thead><tbody>{items.map(row=><tr key={row.code}><td>{row.code}</td><td>{referenceLabel(row.label)}</td><td><button type="button" disabled={disabled} onClick={()=>{if(!disabled&&result?.key===key&&current.items.some(item=>item.code===row.code)){onChange(row.code);setOpen(false);}}}>Pasirinkti {row.code}</button></td></tr>)}</tbody></table>{!items.length&&!current.notice&&<p>Pagal paiešką vienetų nerasta.</p>}</>}
      <p>Parenkamas tik vieneto kodas. Kiekis neperskaičiuojamas — patikrinkite jo atitiktį pasirinktam vienetui. Papildomo deklaracijos kiekio taikymas tikrinamas atskirai. Žinyno kopija pati nepatvirtina deklaracijos parengties.</p>
    </FieldDialog>}
  </>;
}
