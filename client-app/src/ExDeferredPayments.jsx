import React,{useEffect,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {deferredRows,commitDeferredInline,commitDeferredList,deferredRegistrySource,deferredRegistryRow} from './exDeferredPayments';
import {useAuth} from './auth';
import {apiGet} from './api';
import {partyReferenceLookupUrl} from './partyCardChoices';
import {useDiscardConfirmation} from './DiscardChangesDialog';
import PartyCodeChoice from './PartyCardChoices.jsx';

const columns=[['guarantee_type','Rūšis',3],['document_number','Atidėjimo dokumento Nr.',35],['access_code','Prisijungimo kodas (PK)',100],['amount','Garantijos suma, EUR',24]];
export function ExDeferredInline({ctx,onList}){
 const {me}=useAuth(),current={tree:ctx.tree,spec:ctx.spec,recordId:ctx.recordId,clientId:ctx.clientId??me?.client_id,userId:me?.id,readOnly:ctx.readOnly};
 const [opened,setOpened]=useState(null),[draft,setDraft]=useState(null),[error,setError]=useState('');
 const host=useRef(null),skipFocus=useRef(false),closed=useRef(false),row=deferredRows(ctx.tree)[0];
 const show=()=>{if(skipFocus.current){skipFocus.current=false;return}if(opened)return;closed.current=false;setOpened(current);setDraft(Object.fromEntries(columns.slice(1).map(([k])=>[k,row?.[k]||''])));setError('')};
 const close=restore=>{closed.current=true;setOpened(null);setDraft(null);setError('');if(restore){skipFocus.current=true;host.current?.querySelector('input')?.focus()}};
 const commit=restore=>{if(closed.current)return true;try{if(!ctx.readOnly)ctx.onChange(commitDeferredInline(opened,current,draft));close(restore);return true}catch(e){setError(e.message);return false}};
 return <span ref={host} className="ex-deferred-inline" onBlur={e=>{if(opened&&!e.currentTarget.contains(e.relatedTarget))commit(false)}} onKeyDown={e=>{if(!opened)return;if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close(true)}else if(e.key==='Enter'){e.preventDefault();e.stopPropagation();commit(true)}else if(e.key==='F4'){e.preventDefault();if(commit(false))onList()}}}>
  <input aria-label="48 · Mokėjimo atidėjimas" title="48 · Mokėjimo atidėjimas; F4 – sąrašas" aria-expanded={Boolean(opened)} value={row?.document_number||''} readOnly onFocus={show} onClick={show}/>
  {opened&&<span className="ex-deferred-inline-edit" role="region" aria-label="48 · išskleisti rekvizitai"><span className="ex-deferred-inline-fields">{columns.slice(1).map(([k,label,limit],i)=><label key={k} title={label} style={{top:i*20}}>{['Atidėjimo dok. Nr.','Prisijungimo kod.','Garantijos suma'][i]}<input autoFocus={i===0} aria-label={'48 · '+label} value={draft[k]} aria-invalid={Boolean(error)} maxLength={limit} autoComplete={k==='access_code'?'off':undefined} readOnly={ctx.readOnly} onChange={e=>setDraft({...draft,[k]:e.target.value})}/></label>)}<span className="ex-deferred-inline-eur">EUR</span></span>{error&&<span className="ex-deferred-inline-error" role="alert">{error}</span>}</span>}
 </span>;
}
export default function ExDeferredPayments({ctx,onClose}){
 const {me}=useAuth(),current={tree:ctx.tree,spec:ctx.spec,recordId:ctx.recordId,clientId:ctx.clientId??me?.client_id,userId:me?.id,readOnly:ctx.readOnly};
 const [opened]=useState(current),[registry,setRegistry]=useState(false),[catalog,setCatalog]=useState(null),[lookupError,setLookupError]=useState('');
 const [day]=useState(()=>{const now=new Date();return new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,10)});
 const [initial]=useState(ctx.tree),[rows,setRows]=useState(()=>deferredRows(ctx.tree)),[error,setError]=useState('');
 const [openedRows]=useState(()=>JSON.stringify(rows));
 const change=(index,key,text)=>setRows(current=>current.map((r,i)=>i===index?{...r,[key]:text}:r));
 const add=()=>setRows([...rows,{sequence:'',...Object.fromEntries(columns.map(([k])=>[k,'']))}]);
 const apply=()=>{try{ctx.onChange(commitDeferredList(opened,current,rows));onClose()}catch(e){setError(e.message)}};
 useEffect(()=>{if(!registry)return;const controller=new AbortController();setCatalog(null);setLookupError('');(async()=>{let items=[],offset=0,result;do{result=await apiGet(partyReferenceLookupUrl('guarantee',{day,offset}),{signal:controller.signal});if(result.list?.id!=='47LT'||result.on!==day||!Array.isArray(result.items)||offset>=1000)throw new Error('Netinkamas garantijos rūšių žinynas.');items.push(...result.items);offset+=50;}while(result.has_more);if(!controller.signal.aborted)setCatalog({...result,items});})().catch(e=>{if(!controller.signal.aborted)setLookupError(e.message)});return()=>controller.abort()},[registry,day]);
 let source={name:'',guarantees:[]},sourceError='';try{source=deferredRegistrySource(ctx.spec,ctx.tree)}catch(e){sourceError=e.message}
 const stale=ctx.tree!==initial||['recordId','clientId','userId'].some(k=>opened[k]!==current[k])||opened.spec.id!==current.spec.id;
 const reason=r=>{try{deferredRegistryRow(r,catalog,day);return ''}catch(e){return e.message}};
 const choose=(r,index)=>{try{if(ctx.readOnly||stale||rows.length>=1000||sourceError||JSON.stringify(source.guarantees[index])!==JSON.stringify(r))throw new Error('Pasikeitė blanko aplinka. Atverkite sąrašą iš naujo.');setRows(old=>[...old,deferredRegistryRow(r,catalog,day)]);setRegistry(false);setError('')}catch(e){setLookupError(e.message)}};
 const {requestClose,confirmation}=useDiscardConfirmation({dirty:!ctx.readOnly&&openedRows!==JSON.stringify(rows),onClose,onSave:ctx.readOnly?undefined:apply,message:'Mokėjimo atidėjimo rekvizitai pakeisti. Išsaugoti pakeitimus blanke, atmesti juos ar tęsti redagavimą?'});
 return <><FieldDialog portal title="48 · Mokėjimo atidėjimas" className="ex-paper-list ex-deferred-list" onClose={requestClose} footer={<>{!ctx.readOnly&&<button type="button" onClick={apply}>Pritaikyti</button>}<button type="button" onClick={requestClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
  {error&&<p role="alert">{error}</p>}
  <p>48 laukelio rekvizitai išsaugomi šiame blanke. Lietuvos EX pranešime atidėto mokėjimo grupė neteikiama (R967LT).</p>
  {ctx.tree.children.some(n=>n.tag==='DeferredPayments')&&<p role="alert">Juodraštyje yra atidėto mokėjimo muitinės grupė. Ją rasite užpildymo patikroje; ši kortelė jos nekeičia.</p>}
  <div className="ex-paper-list-tools">{!ctx.readOnly&&<><button type="button" disabled={rows.length>=1000} onClick={add}>Pridėti eilutę</button><button type="button" disabled={stale||rows.length>=1000} onClick={()=>setRegistry(true)}>Garantija iš 14 laukelio registro</button></>}<span>Įrašų: {rows.length}</span></div>
  <div className="ex-paper-list-scroll"><table><thead><tr><th>Nr.</th>{columns.map(([k,label])=><th key={k}>{label}</th>)}{!ctx.readOnly&&<th/>}</tr></thead><tbody>{rows.map((row,i)=><tr key={i}><td>{row.sequence||i+1}</td>{columns.map(([key,label,limit])=><td key={key}>{key==='guarantee_type'?<PartyCodeChoice kind="guarantee" label={`${label} · ${i+1}`} value={row[key]} disabled={ctx.readOnly} onChange={v=>change(i,key,v)}/>:<input aria-label={`${label} · ${i+1}`} maxLength={limit} value={row[key]} autoComplete={key==='access_code'?'off':undefined} readOnly={ctx.readOnly} onChange={e=>change(i,key,e.target.value)}/>}</td>)}{!ctx.readOnly&&<td><button type="button" aria-label={`Pašalinti eilutę ${i+1}`} onClick={()=>setRows(rows.filter((_,j)=>j!==i))}>×</button></td>}</tr>)}</tbody></table></div>
 </FieldDialog>{registry&&<FieldDialog portal title="48 · Garantijos iš 14 laukelio" onClose={()=>setRegistry(false)} className="ex-paper-list"><p>{source.name||'14 laukelio registro įrašas nepasirinktas.'} · Naudojama blanke išsaugota registro kopija. Garantijos rezervacija neatliekama.</p>{(sourceError||lookupError)&&<p role="alert">{sourceError||lookupError}</p>}{stale&&<p role="alert">Pasikeitė blanko aplinka. Atverkite sąrašą iš naujo.</p>}{!catalog&&!lookupError&&<p role="status">Įkeliamas 47LT žinynas…</p>}<table><thead><tr><th>Rūšis</th><th>Deklaracijos rūšis</th><th>GRN / dokumento Nr.</th><th>Poliso / garantijos Nr.</th><th>Pastaba</th><th/></tr></thead><tbody>{source.guarantees.map((r,i)=><tr key={i}><td>{r.code}</td><td>{r.declaration_type||'—'}</td><td>{r.number}</td><td>{r.policy_number||''}</td><td>{r.note}</td><td><button type="button" aria-label={`Pasirinkti garantiją ${i+1}`} title={catalog?reason(r):'Įkeliamas žinynas'} disabled={ctx.readOnly||stale||!catalog||Boolean(sourceError)||Boolean(reason(r))} onClick={()=>choose(r,i)}>Pasirinkti</button>{catalog&&reason(r)&&<small>{reason(r)}</small>}</td></tr>)}</tbody></table>{!source.guarantees.length&&<p>Šio subjekto kopijoje garantijų nėra. Papildykite registro kortelę ir iš naujo pasirinkite subjektą į 14 laukelį.</p>}</FieldDialog>}{confirmation}</>;
}
