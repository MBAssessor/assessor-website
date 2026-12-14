import React,{useEffect,useMemo,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import FieldCodeChoices from './FieldCodeChoices';
import {apiPost} from './api';
import {useAuth} from './auth';
import {paperField} from './paperBlankModel';
import {bdTypeValues,bdGoods,procedurePath,typePaths,readBrowserBdPreferences,writeBdPreferences} from './bdTypeModel';
import {EX_BD_GROUPS as groups,EX_UNSUPPORTED_FLAGS,bdContextProblem,bdDraftChanged,previewExBdType,commitExBdType,exBdModeChoices} from './exNativeProfile';
import ExNativeProfileSummary from './ExNativeProfileSummary';
import './BDTypeDialog.css';

export default function BDTypeDialog({ctx,item,onClose}){
 const {me}=useAuth(),[original]=useState(()=>bdTypeValues(ctx.spec,ctx.tree,item)),[values,setValues]=useState(original);
 const context={spec:ctx.spec,tree:ctx.tree,item,recordId:ctx.recordId,clientId:me?.client_id,userId:me?.id,readOnly:ctx.readOnly,conditions:ctx.conditions};
 const [opened]=useState(context),current=useRef(context);current.current=context;
 const contextProblem=bdContextProblem(opened,context);
 const [prefs]=useState(()=>readBrowserBdPreferences(me?.client_id,me?.id));
 const [ask,setAsk]=useState(prefs.ask),[saveDefaults,setSaveDefaults]=useState(false),[allGoods,setAllGoods]=useState(false);
 const [checked,setChecked]=useState(null),[error,setError]=useState(''),[prefError,setPrefError]=useState(''),[discard,setDiscard]=useState(false),[mode,setMode]=useState(''),[modes,setModes]=useState(null);
 const proposal=useMemo(()=>{try{return {tree:previewExBdType(opened.spec,opened.tree,values,{item:opened.item,allGoods,readOnly:ctx.readOnly,conditions:ctx.conditions||[]}),error:''}}catch(e){return {tree:opened.tree,error:e.message}}},[opened,values,allGoods,ctx.readOnly,ctx.conditions]);
 const preview=proposal.tree,blockedEdit=Boolean(contextProblem||proposal.error);
 const report=checked?.tree===preview?checked.report:null;
 const dirty=bdDraftChanged(original,values,opened.tree,preview)||ask!==prefs.ask||saveDefaults;
 const goods=bdGoods(preview),count=goods.length;
 const mixed=new Set(bdGoods(opened.tree).map((_,i)=>{const v=bdTypeValues(opened.spec,opened.tree,i+1);return v.requestedProcedure+'/'+v.previousProcedure})).size>1;
 useEffect(()=>{let active=true;setChecked(null);setError('');if(blockedEdit)return;const timer=setTimeout(()=>apiPost('/api/record-templates/forms/check',{profile_id:opened.spec.id,request_id:crypto.randomUUID(),declaration:preview}).then(r=>{if(active)setChecked({tree:preview,report:r})}).catch(e=>{if(active)setError(e.message)}),250);return()=>{active=false;clearTimeout(timer)}},[preview,opened.spec.id,blockedEdit]);
 useEffect(()=>{if(!mode||contextProblem)return;let active=true;setModes(null);apiPost('/api/reference-data/field-choices',{profile_id:opened.spec.id,path:paperField(opened.spec,preview,typePaths.additionalDeclarationType).schema.path}).then(r=>{if(active)setModes(r)}).catch(e=>{if(active)setModes({error:e.message})});return()=>{active=false}},[mode,opened,contextProblem]);
 function close(){if(dirty&&!ctx.readOnly)setDiscard(true);else onClose();}
 function apply(ignorePreferences=false){
  let next;try{next=commitExBdType(opened,current.current,values,{allGoods})}catch(e){setError(e.message);return;}
  if(saveDefaults&&!ignorePreferences&&(!report||typeIssues.length||unavailableTypeLists.length||!/^\d{2}$/.test(values.requestedProcedure)||!/^\d{2}$/.test(values.previousProcedure)||!values.declarationType||!values.additionalDeclarationType)){setPrefError('Parametrams reikia užpildyto ir patikrinto tipų bei procedūros derinio. Dalinį juodraštį galima pritaikyti tik blanke.');return;}
  if(!ignorePreferences)try{writeBdPreferences(window.localStorage,me?.client_id,me?.id,{ask,defaults:saveDefaults?values:prefs.defaults})}catch{setPrefError('Nepavyko išsaugoti šios naršyklės parametrų. Blanko duomenis galite pritaikyti atskirai.');return;}
  if(next!==current.current.tree)ctx.onChange(next);onClose();
 }
 const field=(key,label)=>{const path=typePaths[key]||procedurePath(opened.item,key),f=paperField(opened.spec,preview,path);return <span className="bd-code"><input aria-label={label} maxLength={key==='additionalDeclarationType'?1:2} value={values[key]} readOnly={Boolean(contextProblem)} onChange={e=>setValues(v=>({...v,[key]:e.target.value.toUpperCase()}))}/>{!contextProblem&&<FieldCodeChoices schema={f.schema} spec={opened.spec} root={preview} goods={goods[opened.item-1]} value={values[key]} onChange={v=>setValues(old=>({...old,[key]:v}))}/>}</span>};
 const typeIssues=report?.issues.filter(i=>/\/(declarationType|additionalDeclarationType)(\[1\])?$|\/Procedure\[1\]\//.test(i.path))||[];
 const unavailableTypeLists=(report?.classifier_checks?.unavailable_lists||[]).filter(code=>['426COM','17CMP','446COM','445COM','30LT','20LT'].includes(code));
 const blocked=report?.field_conditions.filter(c=>c.status==='prohibited'&&/modeOfTransportAtBorder|inlandModeOfTransport|\/security\[/.test(c.path))||[];
 return <FieldDialog portal title="BD rinkinio tipas" className="bd-type-dialog" onClose={close} footer={<><button type="button" onClick={()=>apply()} disabled={blockedEdit}>Tęsti</button><button type="button" onClick={close}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
  <div className="bd-type-body">
   <div className="bd-top-row"><label>BD rinkinys: <input className="bd-set" aria-label="BD rinkinys" value="EK" readOnly title="Eksportas / reeksportas · EX / IE515"/></label><span>Rūšis: <button type="button" disabled title="Šiam blankui taikomi papildomi prekių lapai">Bis (su papild. lapais)</button></span></div>
   <div className="bd-top-row"><label>Procedūra (L37): {field('requestedProcedure','BD · Prašoma procedūra')}{field('previousProcedure','BD · Ankstesnė procedūra')}</label><button type="button" disabled title="Muitinio sandėliavimo blanko tipas šiame EX lange nepasirenkamas">Snd (muit. sandėliav.)</button></div>
   <div className="bd-top-row"><label>1 Deklaracija: {field('declarationType','BD · Deklaracijos tipas')}{field('additionalDeclarationType','BD · Papildomas deklaracijos tipas')}</label></div>
   <div className="bd-procedure-scope"><span>37 laukelis · prekė {item} iš {count}</span>{count>1&&<label><input type="checkbox" checked={allGoods} disabled={Boolean(contextProblem)} onChange={e=>setAllGoods(e.target.checked)}/>Taikyti procedūrą visoms {count} prekėms</label>}{mixed&&<small>Prekių procedūros skiriasi. Kitų prekių reikšmės keičiamos tik pažymėjus taikymą visoms.</small>}</div>
   {contextProblem&&<p role="alert">{contextProblem}</p>}{proposal.error&&<p role="alert">{proposal.error}</p>}
   <div className="bd-options">{EX_UNSUPPORTED_FLAGS.filter(flag=>flag.id!=='recapitulative').map(flag=><label key={flag.id} title={flag.reason}><input type="checkbox" disabled/>{flag.label}</label>)}
    <label title="Pasirenkamas konkretus palaikomas B, C, E arba F papildomas deklaracijos tipas."><input type="checkbox" checked={groups.simplified.includes(values.additionalDeclarationType)} disabled={Boolean(contextProblem)} onChange={()=>setMode(groups.simplified.includes(values.additionalDeclarationType)?'standard':'simplified')}/>Supaprastinta procedūra</label>
    {EX_UNSUPPORTED_FLAGS.filter(flag=>flag.id==='recapitulative').map(flag=><label key={flag.id} title={flag.reason}><input type="checkbox" disabled/>{flag.label}</label>)}
    <label title="Įgaliotojo gavėjo parinktis šio EX pranešimo schemai netaikoma"><input type="checkbox" disabled/>Įtraukti į įgalioto gavėjo apskaitos registrą</label>
   </div>
   <label className="bd-procedure-scope" title="EX 3.10 papildomas deklaracijos tipas Z. Avildos apibendrintos deklaracijos U parinktis yra atskira."><input type="checkbox" checked={groups.eidr.includes(values.additionalDeclarationType)} disabled={Boolean(contextProblem)} onChange={()=>setMode(groups.eidr.includes(values.additionalDeclarationType)?'standard':'eidr')}/>Papildoma deklaracija po įrašymo į deklaranto apskaitą (EIDR)</label>
   <ExNativeProfileSummary/>
   <details className="bd-result"><summary>Pasirinkimo patikra {report?`(${typeIssues.length})`:'…'}</summary>{error&&<p role="alert">Patikra nepavyko: {error}</p>}{!report&&!error&&<p role="status">Tikrinamas tipų ir procedūrų derinys…</p>}{report&&<>{typeIssues.length?typeIssues.map((i,n)=><p key={n}>{i.path.replace('Declaration/GoodsShipment[1]/','')} · {i.message}</p>):<p>{unavailableTypeLists.length?'Derinys nepatikrintas: neprieinami žinynai '+unavailableTypeLists.join(', '):'Šių laukų derinio klaidų nerasta. Kitus blanko duomenis tikrinkite bendroje patikroje.'}</p>}{blocked.map((c,n)=><p key={n}>{c.label}: {c.reason}</p>)}<p>Užpildytos reikšmės nešalinamos. Neužpildyti draudžiami laukai taps neaktyvūs; netinkamus įrašytus duomenis galima išvalyti.</p></>}</details>
   <label className="bd-ask"><input type="checkbox" checked={ask} disabled={Boolean(contextProblem)} onChange={e=>setAsk(e.target.checked)}/>Kuriant naują BD, kiekvieną kartą klausti BD tipo</label>
   <div className="bd-parameters"><label><input type="checkbox" checked={saveDefaults} disabled={Boolean(contextProblem)} onChange={e=>setSaveDefaults(e.target.checked)}/>Išsaugoti nustatymus kaip parametrus</label><small>Šio naudotojo ir kliento aplinkai šioje naršyklėje. Taikomi naujam tuščiam EX blankui.</small></div>
   {prefError&&<p role="alert">{prefError} <button type="button" onClick={()=>apply(true)}>Pritaikyti tik blanke</button></p>}
  </div>
  {discard&&<FieldDialog portal className="bd-type-subdialog" title="Nepritaikyti BD tipo pakeitimai" onClose={()=>setDiscard(false)} footer={<><button type="button" onClick={onClose}>Atmesti pakeitimus</button><button type="button" onClick={()=>setDiscard(false)}>Grįžti į pildymą</button></>}><p>Uždarius langą jo pakeitimai nebus pritaikyti blankui.</p></FieldDialog>}
  {mode&&<FieldDialog portal className="bd-type-subdialog" title="Papildomo deklaracijos tipo pasirinkimas" onClose={()=>setMode('')}>
   {!modes?<p role="status">Įkeliami galiojantys kodai…</p>:modes.error?<p role="alert">{modes.error}</p>:<>{exBdModeChoices(mode,modes.items).map(r=><p key={r.code}><button type="button" disabled={Boolean(contextProblem)} onClick={()=>{if(bdContextProblem(opened,current.current))return;setValues(v=>({...v,additionalDeclarationType:r.code}));setMode('')}}>Pasirinkti {r.code}</button> {r.label}</p>)}{!exBdModeChoices(mode,modes.items).length&&<p>Galiojančių šio pasirinkimo kodų žinyne nerasta.</p>}</>}
  </FieldDialog>}
 </FieldDialog>;
}
