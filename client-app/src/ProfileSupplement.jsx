import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import GroupEditor from './GroupEditor';
import {paperField} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {profileSupplementRows} from './profileSupplementModel';
import './ProfileSupplement.css';

export default function ProfileSupplement({ctx,kind,onClose,renderField}){
 const [initial]=useState(ctx.tree),[draft,setDraft]=useState(ctx.tree),[group,setGroup]=useState(''),[error,setError]=useState('');
 const p=ctx.projection.p,transit=['TR','TIR'].includes(ctx.spec.record_type),rows=profileSupplementRows(ctx.spec,draft,p,kind),context={...ctx,tree:draft,onChange:setDraft,idPrefix:'profile-supplement-'};
 function apply(){try{const next=commitSupplementDraft(initial,ctx.tree,draft);if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}}
 return <FieldDialog title={kind==='item'?'Prekės papildomi duomenys':transit?'Bendri papildomi duomenys NTKS':'Bendri papildomi duomenys MDAS'} className={'supplement-dialog profile-supplement '+(kind==='item'?'profile-supplement-item':transit?'profile-supplement-transit':'profile-supplement-general')} onClose={onClose} footer={<>{!ctx.readOnly&&<button type="button" onClick={apply}>Pritaikyti</button>}<button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
 <div className="profile-supplement-body">{rows.map(r=><div className={'profile-supplement-row width-'+(r.width||'long')} key={r.path}><label>{r.label}</label>{r.group?<div className="profile-supplement-value"><input aria-label={r.label} value={(paperField(ctx.spec,draft,p.consignment).node?.children||[]).filter(n=>n.tag==='CountryOfRoutingOfConsignment').map(n=>n.children.find(c=>c.tag==='country')?.text||'').filter(Boolean).join(', ')} readOnly/><button type="button" disabled={!paperField(ctx.spec,draft,r.path).available} onClick={()=>setGroup(r.path)}>Sąrašas…</button></div>:<div className="profile-supplement-value">{renderField(context,r.path,r.label)}{r.groupPath&&<button type="button" disabled={!paperField(ctx.spec,draft,r.groupPath).available} onClick={()=>setGroup(r.groupPath)}>…</button>}</div>}</div>)}
 {!rows.length&&<p>Šiam pranešimui bendrų papildomų laukų nėra. Duomenis rasite „Visi duomenų elementai“.</p>}{error&&<p role="alert">{error}</p>}</div>
 {group&&<GroupEditor ctx={context} path={group} onClose={()=>setGroup('')} renderField={renderField}/>}
 </FieldDialog>;
}
