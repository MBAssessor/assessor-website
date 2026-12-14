import React,{useEffect,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {focusCustomsField} from './focusCustomsField';
export default function ExportCarrierWindow({path,node,readOnly,children}){
 const [open,setOpen]=useState(false),[target,setTarget]=useState('');const anchor=useRef(null);
 const carrier=node.children.find(n=>n.tag==='Carrier');
 const eori=carrier?.children.find(n=>n.tag==='identificationNumber')?.text;
 useEffect(()=>{const form=anchor.current?.closest('.customs-form');const navigate=e=>{if(e.detail===path||e.detail?.startsWith(path+'[')){setTarget(e.detail);setOpen(true)}};form?.addEventListener('customs-field-navigation',navigate);return()=>form?.removeEventListener('customs-field-navigation',navigate)},[path]);
 useEffect(()=>{if(!open||!target)return;const id=requestAnimationFrame(()=>focusCustomsField(anchor.current?.closest('.customs-form'),target));return()=>cancelAnimationFrame(id)},[open,target]);
 return <div ref={anchor}>
 <button type="button" aria-haspopup="dialog" onClick={()=>{setTarget('');setOpen(true)}}>Vežėjas (MDAS B.)</button>
 <p>{eori||'Vežėjas neužpildytas'}</p>
 {open&&<FieldDialog className="export-carrier-dialog" title="Vežėjas – papildomi MDAS duomenys" onClose={()=>setOpen(false)}>
 <p>{readOnly?'Duomenų peržiūra.':'Uždarius langą duomenys lieka atvertame blanke. Juos išsaugosite mygtuku „Išsaugoti juodraštį“.'}</p>
 {children}
 </FieldDialog>}
 </div>;
}
