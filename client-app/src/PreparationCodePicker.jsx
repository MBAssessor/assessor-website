import React,{useEffect,useState} from 'react';
import {api} from './api';
import FieldDialog from './FieldDialog';
import {referenceLabel} from './referenceLabel';
import {goodsUnitDay} from './goodsUnitChoices';
import {preparationCodeBindings,preparationCodeContext,preparationCodePrerequisite,preparationCodeResponse} from './preparationCodeChoices';
import './GoodsReferencePicker.css';

export default function PreparationCodePicker({bindingKey,value,disabled=false,label,onChange,context={},day=goodsUnitDay()}){
 const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[offset,setOffset]=useState(0),[result,setResult]=useState(null),[error,setError]=useState('');
 const binding=preparationCodeBindings[bindingKey],ctx=preparationCodeContext(context),prerequisite=preparationCodePrerequisite(bindingKey,ctx);
 const contextKey=JSON.stringify(ctx),key=JSON.stringify([bindingKey,contextKey,query,offset,day]);
 useEffect(()=>{setOffset(0)},[bindingKey,contextKey,day]);
 useEffect(()=>{
  if(!open||disabled||!binding||prerequisite)return;
  const controller=new AbortController();setResult(null);setError('');
  api('/api/reference-data/field-choices',{method:'POST',signal:controller.signal,
   body:JSON.stringify({profile_id:'ex-ie515-3.10',path:binding.path,...ctx,q:query,offset,on:day})})
   .then(data=>{if(!controller.signal.aborted)setResult({key,data:preparationCodeResponse(data,bindingKey,day)});})
   .catch(e=>{if(!controller.signal.aborted)setError(e.message||'Kodatoriaus gauti nepavyko.');});
  return()=>controller.abort();
 },[open,disabled,key,prerequisite]);
 const current=result?.key===key?result.data:null;
 return <><button type="button" disabled={disabled||!binding} aria-label={label+' — pasirinkti iš kodatoriaus'} aria-haspopup="dialog" onClick={()=>{setQuery('');setOffset(0);setOpen(true)}} style={{minWidth:100,whiteSpace:'nowrap'}}>{value||'Pasirinkti'} ▾</button>
  {open&&<FieldDialog portal className="goods-reference-picker" title={label+' — kodatorius'} onClose={()=>setOpen(false)}>
   <p>Žinynas {binding?.list} · galiojimo data {day}. Esama reikšmė: {value||'TODO'}.</p>
   <p>Pasirinkimas pakeičia tik šį redaguojamą lauką. Išsaugojimą ir patvirtinimą atlikite atskirai.</p>
   {prerequisite?<p role="status">{prerequisite}</p>:<>
    <label>Kodas arba pavadinimas <input autoFocus value={query} maxLength={150} onChange={e=>{setQuery(e.target.value);setOffset(0)}} /></label>
    {error&&<p role="alert">{error}</p>}
    {!current&&!error&&<p role="status">Įkeliamas kodatorius…</p>}
    {current&&<><p>{current.notice}</p>{current.available?<>
     <table><thead><tr><th>Kodas</th><th>Pavadinimas</th><th>Veiksmas</th></tr></thead><tbody>{current.items.map((row,index)=><tr key={row.code+'-'+index} aria-selected={row.code===value}><td>{row.code}</td><td>{referenceLabel(row.label)}</td><td><button type="button" disabled={disabled} onClick={()=>{if(!disabled&&!prerequisite&&result?.key===key){onChange(row.code);setOpen(false)}}}>Pasirinkti {row.code}</button></td></tr>)}</tbody></table>
     {!current.items.length&&<p>Kodų nerasta. Esama reikšmė išlieka; nežinomas kodas — TODO.</p>}
     <button type="button" disabled={!offset} onClick={()=>setOffset(v=>Math.max(0,v-50))}>Ankstesni kodai</button>{' '}<button type="button" disabled={!current.has_more} onClick={()=>setOffset(v=>v+50)}>Kiti kodai</button>
    </>:null}<p>Žinyno versija {current.version??'nenurodyta'}. Vietinė žinyno kopija nėra automatinis konkrečios siuntos patvirtinimas.</p></>}
   </>}
   <p><button type="button" disabled={disabled} onClick={()=>{if(!disabled){onChange('');setOpen(false)}}}>Išvalyti lauką — palikti TODO</button></p>
  </FieldDialog>}
 </>;
}
