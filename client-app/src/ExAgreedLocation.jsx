import React,{useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {agreedLocationMark,commitAgreedLocationMark,AGREED_LOCATION_TOOLTIP} from './exAgreedLocation';
import './ExAgreedLocation.css';

// Inline checkbox changes the parent's draft immediately: no hidden modal draft
// can be omitted by the main Save action. The form's Cancel discards that draft.
export default function ExAgreedLocation({ctx}){
 const live=useRef(ctx);live.current=ctx;
 const [error,setError]=useState('');
 let value=false,stateError='';
 try{value=agreedLocationMark(ctx.spec,ctx.tree)}catch(e){stateError=e.message}
 const change=checked=>{
  const current=live.current;
  try{
   const next=commitAgreedLocationMark(current.spec,ctx.tree,current.tree,checked,{readOnly:current.readOnly});
   if(next!==current.tree)current.onChange(next);
   setError('');
  }catch(e){setError(e.message)}
 };
 return <>
  <label className="ex-agreed-location" title={stateError||AGREED_LOCATION_TOOLTIP}>
   <input type="checkbox" aria-label="30 · Suderinta (vietinė blanko žyma)" aria-invalid={Boolean(stateError)} tabIndex={-1} checked={value} disabled={Boolean(ctx.readOnly||stateError)} onChange={event=>change(event.target.checked)}/>
   <span>suder.</span>
  </label>
  {error&&<FieldDialog portal title="30 · Vietinė blanko žyma" onClose={()=>setError('')}><p role="alert">{error}</p></FieldDialog>}
 </>;
}
