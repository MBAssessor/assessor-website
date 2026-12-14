import React,{useEffect,useRef,useState} from 'react';
import {apiPost} from './api';
import FieldDialog from './FieldDialog';
import {referenceLabel} from './referenceLabel';
import {goodsUnitDay} from './goodsUnitChoices';
import {useAuth} from './auth';
import {exOriginRegionState,exRegionContext,exRegionResponse,exRegionSelectionAllowed,EX_REGION_PATH} from './exOriginRegion';

export default function ExOriginRegion({ctx,path,fieldId,label,onChange,tabIndex,disabled=false}){
 const [opened,setOpened]=useState(null),[q,setQ]=useState(''),[offset,setOffset]=useState(0),[result,setResult]=useState(null),[error,setError]=useState('');
 const {me}=useAuth(),day=goodsUnitDay(),state=exOriginRegionState(ctx.spec,ctx.tree,path,ctx.readOnly),context=exRegionContext({...ctx,userId:me?.id,clientId:ctx.clientId??me?.client_id},path,day),current=useRef(context);current.current=context;
 const editable=state.editable&&!disabled,stale=Boolean(opened&&opened!==context);
 const requestKey=JSON.stringify([opened,q,offset,day]);
 useEffect(()=>{
  if(!opened||stale||!editable)return;
  const controller=new AbortController();setResult(null);setError('');
  apiPost('/api/reference-data/field-choices',{profile_id:ctx.spec.id,path:EX_REGION_PATH,on:day,q,offset},{signal:controller.signal})
   .then(data=>{if(!controller.signal.aborted)setResult({key:requestKey,data:exRegionResponse(data,day)})})
   .catch(e=>{if(!controller.signal.aborted)setError(e.message)});
  return()=>controller.abort();
 },[opened,stale,editable,requestKey,ctx.spec.id]);
 const data=result?.key===requestKey?result.data:null;
 const open=()=>{if(editable){setQ('');setOffset(0);setResult(null);setOpened(context)}};
 return <div id={fieldId} data-paper-path={path} className={'sad-field'+(!editable?' sad-field-disabled':'')}>
  <input id={fieldId+'-input'} aria-label={label} aria-required={state.required} value={state.value} readOnly disabled={!editable} title={state.notice} tabIndex={tabIndex} onDoubleClick={open} onKeyDown={e=>{if(e.key==='Enter'||e.key==='F4'){e.preventDefault();open()}}}/>
  {editable&&<button type="button" aria-label="34b · Pasirinkti kilmės regioną iš 7LT" title={state.notice} style={{padding:0,minWidth:12}} onClick={open}>▾</button>}
  <span className="sad-sr-only">{state.notice}</span>
  {opened&&<FieldDialog portal title="34b · Kilmės regionas — 7LT" onClose={()=>setOpened(null)}>
   <p>{state.notice}</p><p>Galiojimo data {day}. Esama reikšmė {state.value||'TODO'}. Pasirinkimas pakeičia šį blanką; išsaugojimą vykdo esamas automatinis išsaugojimas / žalia disketė.</p>
   {stale||!editable?<p role="alert">Pasikeitė prekė, kilmė arba blanko aplinka. Uždarykite žinyną ir atverkite iš naujo.</p>:<>
    <label>Kodas arba apskritis <input value={q} onChange={e=>{setQ(e.target.value);setOffset(0)}} maxLength={150}/></label>
    {error&&<p role="alert">{error}</p>}{!data&&!error&&<p role="status">Įkeliamas 7LT žinynas…</p>}
    {data&&<><p>{data.notice} Versija {data.version??'nenurodyta'}.</p><table><thead><tr><th>Kodas</th><th>Apskritis</th><th/></tr></thead><tbody>{data.items.map(r=><tr key={r.code}><td>{r.code}</td><td>{referenceLabel(r.label)}</td><td><button type="button" onClick={()=>{if(editable&&exRegionSelectionAllowed(opened,current.current,r.code,data,day)){onChange(r.code);setOpened(null)}}}>Pasirinkti {r.code}</button></td></tr>)}</tbody></table><button type="button" disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-50))}>Ankstesni</button><button type="button" disabled={!data.has_more} onClick={()=>setOffset(offset+50)}>Kiti</button></>}
    <p><button type="button" onClick={()=>{if(editable&&opened===current.current){onChange('');setOpened(null)}}}>Išvalyti — palikti TODO</button></p>
   </>}
  </FieldDialog>}
 </div>;
}
