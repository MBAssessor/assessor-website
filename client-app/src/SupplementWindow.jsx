import React,{useEffect,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import GroupEditor from './GroupEditor';
import PartyPicker from './PartyPicker';
import {useAuth} from './auth';
import {useDiscardConfirmation} from './DiscardChangesDialog';
import {principalValue,paperValue} from './exPaperData';
import {captureMdasContext,mdasContextProblem,commitMdasDraft,changeMdasField,changeMdasLocalValue,setMdasCarrier,mdasCarrierPicker,mdasFieldState,MDAS_CARRIER_EORI} from './exMdas';
import {paperField,paperPaths,replacePaperNode} from './paperBlankModel';
import {supplementRows,commitSupplementDraft,supplementDocuments,documentKinds,documentParent} from './supplementLayout';
import './SupplementWindow.css';

export function SupplementWindow({kind,ctx,item,renderField,renderFields,onClose}){
 const {me}=useAuth();
 const context={...ctx,kind,item,clientId:ctx.clientId??me?.client_id,userId:me?.id};
 const p=paperPaths(ctx.spec,item),cultureKey='culture_license_item_number';
 const [dangerous,setDangerous]=useState(false),[culture,setCulture]=useState(()=>paperValue(paperField(ctx.spec,ctx.tree,p.goods).node,cultureKey));
 const [opened]=useState(()=>captureMdasContext(context)),[draft,setDraft]=useState(ctx.tree),[error,setError]=useState(''),[routes,setRoutes]=useState(false),body=useRef(null),latest=useRef(context);latest.current=context;
 const problem=mdasContextProblem(opened,context,{view:true}),blocked=Boolean(problem),dirty=JSON.stringify(draft)!==JSON.stringify(opened.tree)||culture!==paperValue(paperField(ctx.spec,opened.tree,p.goods).node,cultureKey);
 const {requestClose:close,confirmation}=useDiscardConfirmation({dirty,onClose});
 useEffect(()=>{if(body.current)body.current.inert=blocked},[blocked]);
 const ex=ctx.spec.id==='ex-ie515-3.10',rows=supplementRows(ctx.spec,kind,item);
 function update(next){try{const issue=mdasContextProblem(opened,latest.current);if(issue)throw new Error(issue);setDraft(next);setError('')}catch(e){setError(e.message)}}
 const draftCtx={...context,tree:draft,readOnly:ctx.readOnly||blocked,onChange:update,idPrefix:'mdas-',goods:paperField(ctx.spec,draft,p.goods).node};
 draftCtx.changeField=(path,value)=>{try{update(changeMdasField(draftCtx,path,value))}catch(e){setError(e.message)}};
 const routeParent=paperField(ctx.spec,draft,p.consignment);
 const routeCodes=routeParent.node?.children.filter(n=>n.tag==='CountryOfRoutingOfConsignment').map(n=>n.children.find(c=>c.tag==='country')?.text||'').filter(Boolean).join(', ')||'';
 function apply(){try{const candidate=ex&&kind==='item'&&culture!==paperValue(paperField(ctx.spec,draft,p.goods).node,cultureKey)?changeMdasLocalValue(draftCtx,cultureKey,culture):draft;const next=commitMdasDraft(opened,latest.current,candidate);if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}}
 const dangerousRows=paperField(ctx.spec,draft,p.goods).node?.children.filter(n=>n.tag==='DangerousGoods')||[];
 const dangerousCodes=dangerousRows.map(n=>n.children.find(c=>c.tag==='unNumber')?.text||'—').join(', ');
 function rowControl(row){
  if(row.security){const value=paperField(ctx.spec,draft,row.path).value;return <div className="supplement-security" role="group" aria-label={row.label}><label><input type="radio" checked={value==='2'} disabled readOnly/>Taip</label><label><input type="radio" checked={value==='0'} disabled readOnly/>Ne</label>{value&&!['0','2'].includes(value)&&<span>{value}</span>}</div>}
  if(row.localKey)return <div className="supplement-local"><input id={'mdas-'+row.path+'-input'} aria-label={row.label} aria-describedby="mdas-culture-note" value={culture} maxLength={5} readOnly={draftCtx.readOnly} onChange={e=>{setCulture(e.target.value);setError('')}}/><small id="mdas-culture-note">Saugoma blanke; dokumento eilutė pildoma 44 laukelyje.</small></div>;
  if(row.cus)return <div className="supplement-codes">{renderField(draftCtx,row.path,row.label)}<button type="button" title={dangerousCodes||'JT pavojingų krovinių kodų sąrašas'} onClick={()=>setDangerous(true)}>UNDG sąrašas ({dangerousRows.length})</button><span className="supplement-undg-summary" title={dangerousCodes}>{dangerousCodes}</span></div>;
  if(row.group)return <div className="supplement-route"><input aria-label={row.label} value={routeCodes} readOnly/><button type="button" onClick={()=>setRoutes(true)}>Sąrašas.</button></div>;
  return renderField({...draftCtx,readOnly:draftCtx.readOnly||Boolean(row.readOnly)},row.path,row.label);
 }
 function carrier(row){
  let picker;try{picker=mdasCarrierPicker(draftCtx)}catch(e){return <p role="alert">{e.message}</p>}
  const state=mdasFieldState(draftCtx,MDAS_CARRIER_EORI),party=principalValue(ctx.spec,draft);
  const pick=n=>{try{update(setMdasCarrier(draftCtx,n.registry_snapshot))}catch(e){setError(e.message)}};
  return <fieldset className="supplement-carrier" key={row.path}><legend>Vežėjas</legend><div className="supplement-row width-medium"><label htmlFor={'mdas-'+row.path+'-input'}>{row.label}</label><div className="supplement-carrier-choice">{renderField(draftCtx,row.path,row.label)}<PartyPicker {...picker} kinds={['lt','foreign']} showIdentity={false} readOnly={draftCtx.readOnly||!state.editable||state.prohibited} contextKey={JSON.stringify([context.recordId,context.spec.id,context.userId,context.clientId,kind,item,party,context.conditions,context.readOnly,problem])} onChange={pick}/></div></div></fieldset>;
 }
 return <><FieldDialog title={kind==='item'?'Prekės papildomi duomenys MDAS sistemai':'Bendri papildomi duomenys MDAS'} className={'supplement-dialog supplement-'+(kind==='item'?'item':ex?'ex':'im')+(ex&&kind==='item'?' supplement-ex-item':'')} onClose={close} footer={<>{!ctx.readOnly&&<button type="button" disabled={blocked} onClick={apply}>Pritaikyti</button>}<button type="button" onClick={close}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
  <div ref={body} className="supplement-body">
   {ctx.readOnly&&<p role="status">Tik peržiūra. Kodų ir datos pasirinkimai įjungiami pagrindiniame blanke paspaudus „Tęsti pildymą“.</p>}
   {rows.filter(row=>!row.secondary).map(row=>row.carrier?carrier(row):<div className={'supplement-row width-'+(row.width||'long')+(row.shared?' supplement-shared':'')} key={row.path}><label htmlFor={'mdas-'+row.path+'-input'}>{row.label}</label>{rowControl(row)}</div>)}
   {kind==='item'&&<p className="supplement-note">{ex?'Saugumo ir S29 reikšmės rodomos iš bendros deklaracijos dalies. Bendro komercinio numerio pakeitimas taikomas visai siuntai. 15a ir 17a šalys keičiamos tik pasirinktai prekei; bendros šalių reikšmės neištrinamos.':'Prekės lygmens šalys pildomos pagal pasirinkto pranešimo taisykles. Bendros siuntos reikšmės šiame lange automatiškai nekeičiamos.'}</p>}
  </div>
  {(problem||error)&&<p className="document-draft-error" role="alert">{problem||error}</p>}
  {dangerous&&<GroupEditor restrictToPath confirmDiscard transformField={changeMdasField} validateDraft={next=>{const issue=mdasContextProblem(opened,latest.current);if(issue)throw new Error(issue);return commitMdasDraft(captureMdasContext(draftCtx),draftCtx,next)}} ctx={{...draftCtx,changeField:undefined}} path={p.goods+'/DangerousGoods'} onClose={()=>setDangerous(false)} renderField={renderField}/> }
  {routes&&<GroupEditor restrictToPath ctx={{...draftCtx,changeField:undefined}} path={p.consignment+'/CountryOfRoutingOfConsignment'} onClose={()=>setRoutes(false)} renderField={renderField}/>}
 </FieldDialog>{confirmation}</>;
}

export {default as SupplementDocuments} from './DocumentListEditor';
