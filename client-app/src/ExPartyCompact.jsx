import {useDiscardConfirmation} from './DiscardChangesDialog';
import React,{useEffect,useRef,useState} from 'react';
import {useWorkWindow} from './WorkWindowContext';
import {useAuth} from './auth';
import FieldDialog from './FieldDialog';
import PartyCard from './PartyCard';
import {PartyCodeChoice} from './PartyCardChoices.jsx';
import {exPartyValues,exPartyContact,changeExPartyDetail,commitExPartyCard,exPartyContextProblem,exPartyDetailState} from './exPartyEditing';
import './ExPartyCompact.css';

const context=(ctx,me,path,principal)=>({...ctx,path,principal,userId:me?.id,clientId:ctx.clientId??me?.client_id});
export function ExPartyFullCard({ctx,path,number,principal=false,onClose}){
 const {me}=useAuth(),current=context(ctx,me,path,principal),[opened]=useState(()=>current),[initial]=useState(()=>exPartyValues(ctx,path,principal));
 const [guard,setGuard]=useState({dirty:false,busy:false}),problem=exPartyContextProblem(opened,current);
 const next=useRef(null),latest=useRef(current);latest.current=current;
 const {requestClose:close,confirmation}=useDiscardConfirmation({...guard,onClose});
 return <FieldDialog portal title={number+' · Pilni rekvizitai'} className="customs-party-dialog ex-party-full-card" onClose={close} footer={null}>
  {confirmation}{problem&&!ctx.readOnly&&<p role="alert">{problem}</p>}
  <PartyCard localOnly readOnly={ctx.readOnly||Boolean(problem)} initialValues={initial} onGuard={setGuard} onCancel={onClose} saveLabel="Pritaikyti blanke"
   beforeSave={party=>{next.current=commitExPartyCard(opened,latest.current,party)}} saveRequest={async()=>({})}
   onSaved={()=>{const changed=next.current;if(!changed)return;const changedContext=exPartyContextProblem(opened,latest.current);if(changedContext)throw new Error(changedContext);latest.current.onChange(changed);onClose()}}/>
 </FieldDialog>;
}

// Avilda expands the existing address cell in-place (321 x 81 logical px),
// with no heading or duplicate archive summary. Changes are draft edits.
export default function ExPartyCompact({ctx,path,number,principal=false,contactsOnly=false,onClose,onFullCard}){
 const {me}=useAuth();
 const workWindow=useWorkWindow(),windowActiveRef=useRef(workWindow.active);windowActiveRef.current=workWindow.active;
 const ref=useRef(null),[choiceOpen,setChoiceOpen]=useState(false),[error,setError]=useState(''),data=exPartyValues(ctx,path,principal),contact=exPartyContact(data);
 const clientId=ctx.clientId??me?.client_id,userId=me?.id;
 const initialIdentity=useRef({path,eori:data.eori,recordId:ctx.recordId,spec:ctx.spec,clientId,userId});
 useEffect(()=>{if(!workWindow.active)return;ref.current?.querySelector('input:not([readonly]):not(:disabled)')?.focus();const outside=event=>{if(!windowActiveRef.current)return;const root=workWindow.rootRef.current;if(root&&!root.contains(event.target))return;if(!ref.current?.contains(event.target)&&!(root||document).querySelector('dialog[open]'))onClose(false)};document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside)},[workWindow.active,workWindow.rootRef]);
 useEffect(()=>{const i=initialIdentity.current;if(i.path!==path||i.eori!==data.eori||i.recordId!==ctx.recordId||i.spec!==ctx.spec||i.clientId!==clientId||i.userId!==userId)onClose(false)},[path,data.eori,ctx.recordId,ctx.spec,clientId,userId]);
 const fieldState=key=>exPartyDetailState(ctx,path,key,{principal});
 function change(key,value){try{const next=changeExPartyDetail(ctx,path,key,value,{principal});setError('');ctx.onChange(next)}catch(e){setError(e.message)}}
 const input=(key,label,value,style)=><input key={key} style={style} aria-label={number+' · '+label} title={label} value={value||''} maxLength={{street:200,country:2,postcode:35,city:100,representative_name:200,representative_position:100,representative_phone:50,representative_email:256}[key]} readOnly={fieldState(key).disabled} aria-disabled={fieldState(key).disabled} onChange={e=>change(key,e.target.value)}/>;
 return <div ref={ref} className={'ex-party-compact'+(principal?' ex-principal-address':'')+(contactsOnly?' ex-principal-contact':'')} role="region" aria-label={number+' · '+(contactsOnly?'Atstovo kontaktai':'Išskleisti rekvizitai')}
  onBlur={e=>{if(!windowActiveRef.current||(workWindow.rootRef.current&&e.relatedTarget&&!workWindow.rootRef.current.contains(e.relatedTarget)))return;if(!choiceOpen&&e.relatedTarget&&!e.currentTarget.contains(e.relatedTarget)&&!e.relatedTarget.closest('dialog'))onClose(false)}}
  onKeyDown={e=>{if(!windowActiveRef.current)return;if(e.key==='Escape'&&!choiceOpen){e.preventDefault();e.stopPropagation();onClose(true)}if(e.key==='F4'){e.preventDefault();e.stopPropagation();onFullCard()}}}>
  {contactsOnly?<><span className="ex-contact-name-label">Pavadinimas / vardas, pavardė</span>{input('representative_name','Kontaktinis asmuo',contact.name,{left:160,top:0,width:300,height:20})}<span className="ex-contact-position-label">Pareigos</span>{input('representative_position','Pareigos',contact.position,{left:160,top:22,width:300,height:20})}<span className="ex-contact-phone-label">Telefonas / el. paštas</span>{input('representative_phone','Telefonas',contact.phone,{left:160,top:44,width:120,height:20})}{input('representative_email','El. paštas',contact.email,{left:280,top:44,width:200,height:20})}</>:<>
   {input('street','Gatvė ir numeris',data.street,{left:0,top:0,width:'100%',height:19})}
   <div className="ex-party-country"><PartyCodeChoice kind="country" label={number+' · Šalis'} value={data.country||''} onChange={v=>change('country',v)} disabled={fieldState('country').disabled} onOpenChange={setChoiceOpen}/></div>
   {input('postcode','Pašto kodas',data.postcode,{left:40,top:19,width:72,height:20})}{input('city','Miestas',data.city,{left:112,top:19,width:'calc(100% - 112px)',height:20})}
   {!principal&&<>{input('representative_name','Kontaktinis asmuo',contact.name,{left:0,top:39,width:'100%',height:20})}{input('representative_phone','Telefonas',contact.phone,{left:0,top:59,width:120,height:20})}{input('representative_email','El. paštas',contact.email,{left:121,top:59,width:'calc(100% - 121px)',height:20})}</>}
  </>}
  <button type="button" className="ex-party-more" title="Pilni rekvizitai (F4)" aria-label={number+' · Atverti pilną kortelę'} onClick={onFullCard}>…</button>
  {error&&<div className="ex-party-edit-error" role="alert">{error}</div>}
 </div>;
}
