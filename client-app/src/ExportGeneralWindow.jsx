import React,{useEffect,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {focusCustomsField} from './focusCustomsField';
import {isExportGeneralTarget} from './exportHeaderLayout';

// All edits still target the original declaration tree through FormFields.
export default function ExportGeneralWindow({blocks,readOnly,issues=[],children}){
 const [open,setOpen]=useState(false),[target,setTarget]=useState(''),[revision,setRevision]=useState(0);
 const anchor=useRef(null);
 const carrier=blocks.find(b=>b.area==='carrier')?.node.children.find(n=>n.tag==='Carrier');
 const eori=carrier?.children.find(n=>n.tag==='identificationNumber')?.text;
 const issueCount=issues.filter(issue=>isExportGeneralTarget(blocks,issue.path)).length;
 useEffect(()=>{
  const form=anchor.current?.closest('.customs-form');
  const navigate=event=>{
   if(isExportGeneralTarget(blocks,event.detail)){
    setTarget(event.detail);setRevision(value=>value+1);setOpen(true);
   }
  };
  form?.addEventListener('customs-field-navigation',navigate);
  return()=>form?.removeEventListener('customs-field-navigation',navigate);
 },[blocks]);
 useEffect(()=>{
  if(!open||!target)return;
  const frame=requestAnimationFrame(()=>focusCustomsField(anchor.current?.closest('.customs-form'),target));
  return()=>cancelAnimationFrame(frame);
 },[open,target,revision]);
 return <div ref={anchor}>
  <button type="button" aria-haspopup="dialog" onClick={()=>{setTarget('');setOpen(true)}}>MDAS B. – bendri papildomi duomenys{issueCount?' · Pastabų: '+issueCount:''}</button>
  {blocks.some(b=>b.tags.includes('Carrier'))&&<p>Vežėjas: {eori||'neužpildyta'}</p>}
  {open&&<FieldDialog className="export-general-dialog" title="Bendri papildomi duomenys MDAS" onClose={()=>setOpen(false)}>
   <p>{readOnly?'Duomenų peržiūra.':'Uždarius langą pakeitimai lieka atvertame blanke. Juos išsaugosite pagrindiniu deklaracijos išsaugojimo mygtuku.'}</p>
   {children}
  </FieldDialog>}
 </div>;
}
