import React,{useEffect,useRef,useState} from 'react';
import {apiGet} from './api';
import FieldDialog from './FieldDialog';
import {invoiceCurrency,validFxDate} from './exchangeRateApplication.js';
import {previewFxContext} from './valuationFxContext.js';

// This edits provisional metadata. The save API independently verifies its quote.
export default function ExchangeRateApply({tree,spec,metadata,context,readOnly,busy,onApply}){
 const [pending,setPending]=useState(null),[day,setDay]=useState(''),[basis,setBasis]=useState('preparation_day'),[result,setResult]=useState(null),[loading,setLoading]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const live=useRef(null),active=useRef(true),request=useRef(0),selection=useRef(null);live.current={tree,spec,metadata,context,readOnly,busy};
 useEffect(()=>{active.current=true;return()=>{active.current=false;request.current++}},[]);
 const same=item=>active.current&&selection.current===item&&live.current.tree===item.tree&&live.current.spec===item.spec&&live.current.metadata===item.metadata&&live.current.context===item.context&&!live.current.readOnly;
 function close(){request.current++;selection.current=null;setPending(null);setResult(null);setLoading(false);setError('')}
 useEffect(()=>{if(readOnly)close()},[readOnly]);
 if(spec?.id!=='ex-ie515-3.10'||spec.mode!=='new_declaration')return null;
 const saved=metadata?.valuation_fx_context_v1;
 const makeSelection=(item,date,dateBasis)=>({state:'provisional',lookup_date:date,date_basis:dateBasis,currency:item.currency});
 const fetchQuote=(item,on)=>apiGet('/api/reference-data/exchange-rate?currency='+encodeURIComponent(item.currency)+(on?'&on='+encodeURIComponent(on):''));
 async function lookup(item,on=null){
  if(!same(item)||live.current.busy||loading)return;
  const serial=++request.current;setLoading(true);setError('');setResult(null);
  try{
   const response=await fetchQuote(item,on);
   if(!active.current||serial!==request.current||selection.current!==item)return;
   if(!same(item))throw Error('Blankas arba jo versija pasikeitė. Atverkite pasirinkimą iš naujo.');
   const chosen=on===null?response.server_date:on;
   if(!validFxDate(chosen))throw Error('Nepatvirtinta datos pradinė reikšmė. Pasirinkite datą.');
   setDay(chosen);
   const value=previewFxContext(item.tree,makeSelection(item,chosen,item.basis),response);
   setResult(value);setNotice(value.quote?'':response.notice||'Kursas nepatvirtintas; galima išsaugoti tik preliminarią datą.');
  }catch(e){if(active.current&&serial===request.current&&selection.current===item)setError(e.message)}
  finally{if(active.current&&serial===request.current&&selection.current===item)setLoading(false)}
 }
 function open(){
  if(readOnly||busy||loading||pending)return;setNotice('');setError('');
  const currency=invoiceCurrency(tree);if(!currency){setError('Pirmiausia nurodykite vieną sąskaitos valiutą.');return}
  const dateBasis=saved?.date_basis||'preparation_day',item={tree,spec,metadata,context,currency,basis:dateBasis};
  selection.current=item;setPending(item);setBasis(dateBasis);setDay('');setResult(null);lookup(item,saved?.lookup_date||null);
 }
 async function apply(){
  if(!pending||!result||!same(pending)||busy||loading){setError('Blankas pasikeitė. Atverkite pasirinkimą iš naujo.');return}
  const item=pending,preview=result,serial=++request.current;setLoading(true);setError('');
  try{
   const response=await fetchQuote(item,day);
   if(!active.current||serial!==request.current||selection.current!==item)return;
   if(!same(item)||live.current.busy)throw Error('Blankas pasikeitė. Atverkite pasirinkimą iš naujo.');
   const fresh=previewFxContext(item.tree,makeSelection(item,day,basis),response);
   if(JSON.stringify(fresh.quote)!==JSON.stringify(preview.quote)){setResult(fresh);throw Error('Žinyno duomenys pasikeitė. Peržiūrėkite ir patvirtinkite naują rezultatą.')}
   const outcome=onApply(fresh,item);if(!outcome?.ok)throw Error(outcome?.error||'Konteksto nepavyko pritaikyti.');
   close();setNotice(outcome.changed?'Preliminarus kontekstas pakeistas neišsaugotame blanke. Išsaugant serveris kursą patikrins dar kartą.':'Preliminarus kontekstas jau sutampa.');
  }catch(e){if(active.current&&serial===request.current&&selection.current===item)setError(e.message)}
  finally{if(active.current&&serial===request.current&&selection.current===item)setLoading(false)}
 }
 const stale=pending&&!same(pending);
 return <div className="exchange-rate-apply" aria-label="Preliminari kurso data ir šaltinis">
  {saved&&<p>Preliminari data: {saved.lookup_date} ({saved.date_basis==='preparation_day'?'parengimo diena':'numatomas prekių pateikimas'}), {saved.currency}. {saved.quote?('Išsaugotas kurso šaltinis: '+saved.quote.rate+'; patikrinta '+saved.quote.checked_at+'. Prieš skaičiuojant reikia naujos patikros.'):'Kursas nepatvirtintas.'}</p>}
  {!readOnly&&<button type="button" disabled={busy||loading||Boolean(pending)||!metadata} onClick={open}>22 Σ · Kurso data ir šaltinis</button>}
  {notice&&<p role="status">{notice}</p>}{!pending&&error&&<p role="alert">{error}</p>}
  {pending&&<FieldDialog title="Preliminari kurso data ir šaltinis" closeLabel="Nutraukti" onClose={close}>
   <p>Sąskaitos valiuta: <strong>{pending.currency}</strong>. Ši data nėra faktinio muitinės priėmimo patvirtinimas. Kontekstas nesuteikia galutinio skaičiavimo rezultato.</p>
   <label>Datos paskirtis <select value={basis} disabled={loading||busy||stale} onChange={e=>setBasis(e.target.value)}><option value="preparation_day">Parengimo diena</option><option value="expected_goods_presentation">Numatoma prekių pateikimo diena</option></select></label>{' '}
   <label>Kurso data <input type="date" value={day} disabled={loading||busy||stale} onChange={e=>{request.current++;setDay(e.target.value);setResult(null);setError('');setNotice('')}}/></label>{' '}
   <button type="button" disabled={loading||busy||stale||!validFxDate(day)} onClick={()=>lookup(pending,day)}>Tikrinti kursą</button>
   {loading&&<p role="status">Tikrinamas kursas…</p>}{stale&&<p role="alert">Blankas pasikeitė. Nutraukite ir pasirinkite iš naujo.</p>}{error&&<p role="alert">{error}</p>}
   {result?.quote&&<><p>{result.quote.rate} {pending.currency} vienetų už 1 EUR. Galioja {result.quote.valid_from}–{result.quote.valid_to}.</p>
    <p>Šaltinis: {result.quote.source.rule?'EUR tapatumo taisyklė':<a href={result.quote.source.url} target="_blank" rel="noreferrer">Lietuvos muitinė</a>}. Patikrinta {result.quote.checked_at}.</p>
    <details><summary>Kilmės duomenys</summary><p>Versija: {result.quote.version}</p>{result.quote.source.sha256&&<p>SHA-256: {result.quote.source.sha256}</p>}</details></>}
   {result&&!result.quote&&<p>Kursas nepatvirtintas. Bus išsaugota tik preliminari data ir jos paskirtis.</p>}
   <button type="button" disabled={!result||loading||busy||stale} onClick={apply}>Pritaikyti preliminarų kontekstą</button>
  </FieldDialog>}
 </div>;
}
