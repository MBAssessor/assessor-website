import React,{useEffect,useState} from 'react';
import {apiGet} from './api';
import FieldDialog from './FieldDialog';
import {referenceLabel} from './referenceLabel';
import {paperField,setPaperValue} from './paperBlankModel';
import {paperValue,setLocalValue} from './exPaperData';
import {exUnitLookupDate,unitChoiceEnabled,normalizeExUnitCode,normalizeExUnitQuantity,exUnitRowState} from './exUnitModel';
import './ExUnitChoices.css';

// This is the native EX paper-unit reference. It does not bind a codelist to
// canonical supplementaryUnits, and does not create any DutiesAndTaxes nodes.
export default function ExUnitChoices({root,value,onChange,disabled=false,label='Mato vienetas'}){
 const [open,setOpen]=useState(false),[q,setQ]=useState(''),[offset,setOffset]=useState(0),[data,setData]=useState(null),[error,setError]=useState('');
 let day='',dateError='';try{day=exUnitLookupDate(root)}catch(e){dateError=e.message}
 useEffect(()=>{
  if(!open)return;
  if(disabled||!day){setData(null);return}
  const controller=new AbortController();setData(null);setError('');
  const timer=setTimeout(()=>apiGet('/api/reference-data/lists/23CMP?'+new URLSearchParams({q,on:day,include_expired:'false',offset:String(offset)}),{signal:controller.signal})
   .then(result=>{if(!controller.signal.aborted)setData(result)})
   .catch(e=>{if(!controller.signal.aborted)setError(e.message)}),150);
  return()=>{clearTimeout(timer);controller.abort()};
 },[open,disabled,day,q,offset]);
 const choose=row=>{if(disabled||!day||dateError||!unitChoiceEnabled(row,day))return;onChange(row.code);setOpen(false)};
 return <><button className="ex-unit-choice-trigger" type="button" disabled={disabled} aria-label={label+' – pasirinkti kodą'} title={label+' – pasirinkti kodą'} onClick={()=>{setQ('');setOffset(0);setOpen(true)}}>↓</button>
  {open&&<FieldDialog portal title={label+' – matavimo vienetai'} className="ex-unit-choices" onClose={()=>setOpen(false)}>
   <p>EX blanko vienetų žinynas 23CMP · galiojimo data {day||'nepatikslinta'}. Parenkamas vieneto kodas ir jo kvalifikatorius; kiekis nekeičiamas.</p>
   <form onSubmit={e=>e.preventDefault()}><label>Kodas arba pavadinimas <input autoFocus value={q} maxLength={150} onChange={e=>{setQ(e.target.value);setOffset(0)}}/></label></form>
   {(dateError||error)&&<p role="alert">{dateError||error}</p>}
   {!data&&!dateError&&!error&&<p role="status">Įkeliami matavimo vienetai…</p>}
   {data&&!dateError&&<><div className="ex-unit-choice-grid"><table aria-label="23CMP matavimo vienetai"><thead><tr><th>Kodas</th><th>Pavadinimas</th><th/></tr></thead><tbody>{data.items.map((row,i)=><tr key={row.code+'-'+i} aria-selected={row.code===value}><td>{row.code}</td><td>{referenceLabel(row.label)||'Aprašymo nėra'}</td><td><button type="button" disabled={disabled||!unitChoiceEnabled(row,day)} onClick={()=>choose(row)}>Pasirinkti {row.code}</button></td></tr>)}</tbody></table>{!data.items.length&&<p>Vienetų nerasta.</p>}</div><div className="ex-unit-choice-pages"><button type="button" disabled={!offset} onClick={()=>setOffset(v=>Math.max(0,v-50))}>Ankstesni</button><button type="button" disabled={!data.has_more} onClick={()=>setOffset(v=>v+50)}>Kiti</button><span>Versija {data.list?.version}</span></div></>}
  </FieldDialog>}
 </>;
}

// Drop-in replacement for the main paper unit input. Typed drafts are checked
// on blur/Enter; an invalid edit cannot overwrite the previously stored code.
export function ExUnitField({ctx,path,kind,label}){
 const key=kind==='41'?'supplementary_unit':'quantity_unit',node=paperField(ctx.spec,ctx.tree,path).node;
 const value=paperValue(node,key),[draft,setDraft]=useState(value),[error,setError]=useState('');
 const state=exUnitRowState(ctx.spec,ctx.tree,path,kind,{conditions:ctx.conditions||[],readOnly:ctx.readOnly});
 useEffect(()=>{setDraft(value);setError('')},[value,path,kind]);
 const commit=code=>{
  if(!state.editable)return;
  try{const normalized=normalizeExUnitCode(code);if(normalized!==value)ctx.onChange(setLocalValue(ctx.spec,ctx.tree,path,key,normalized));setDraft(normalized);setError('')}catch(e){setError(e.message)}
 };
 return <span className="ex-unit-field" title={error||state.reason||label}>
  <input aria-label={label} aria-invalid={Boolean(error)} value={draft} maxLength={Math.max(4,draft.length)} readOnly={!state.editable} onChange={e=>{setDraft(e.target.value);setError('')}} onBlur={()=>commit(draft)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();commit(draft)}if(e.key==='Escape'){setDraft(value);setError('')}if(e.key==='F3'){e.preventDefault();e.currentTarget.nextElementSibling?.click()}}}/>
  <ExUnitChoices root={ctx.tree} value={value} onChange={commit} disabled={!state.editable} label={label}/>
  {error&&<span className="ex-unit-field-error" role="alert">{error}</span>}
 </span>;
}

export function ExUnitQuantityField({ctx,path,kind='313',label}){
 const quantityPath=path+'/supplementaryUnits[1]';
 const value=kind==='41'?paperField(ctx.spec,ctx.tree,quantityPath).value:paperValue(paperField(ctx.spec,ctx.tree,path).node,'quantity');
 const [draft,setDraft]=useState(value),[error,setError]=useState('');
 const state=exUnitRowState(ctx.spec,ctx.tree,path,kind,{conditions:ctx.conditions||[],readOnly:ctx.readOnly});
 useEffect(()=>{setDraft(value);setError('')},[value,path,kind]);
 const commit=()=>{
  if(!state.editable)return;
  try{const normalized=normalizeExUnitQuantity(draft,{positive:kind==='41',label});if(normalized!==value)ctx.onChange(kind==='41'?setPaperValue(ctx.spec,ctx.tree,quantityPath,normalized):setLocalValue(ctx.spec,ctx.tree,path,'quantity',normalized));setDraft(normalized);setError('')}catch(e){setError(e.message)}
 };
 return <span className="ex-unit-field ex-unit-quantity" title={error||state.reason||label}><input aria-label={label} aria-invalid={Boolean(error)} inputMode="decimal" value={draft} maxLength={Math.max(24,draft.length)} readOnly={!state.editable} onChange={e=>{setDraft(e.target.value);setError('')}} onBlur={commit} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();commit()}if(e.key==='Escape'){setDraft(value);setError('')}}}/>{error&&<span className="ex-unit-field-error" role="alert">{error}</span>}</span>;
}
