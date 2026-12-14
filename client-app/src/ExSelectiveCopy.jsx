import React,{useEffect,useMemo,useRef,useState,useContext} from 'react';
import {createPortal} from 'react-dom';
import {useAuth} from './auth';
import {ExDateDraftContext} from './ExDateField';
import catalog from './exAdditionalProcedureCodes.json';
import {additionalProcedureDate} from './exAdditionalProcedures';
import {exCopyActions,exCopySections,exCopyLimits,exCopyDefaults,exCopyContextProblem,planExSelectiveCopy,applyExSelectiveCopy,EX_COPY_PENDING_DATE_REASON} from './exSelectiveCopy';
import './ExSelectiveCopy.css';
import {exCopyPreferenceScope,readBrowserExCopyPreference,saveBrowserExCopyPreference} from './exCopyPreferences';

const today=()=>{const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')};
const labels={type:'Dokumento kodas',number:'Numeris',goods:'Prekės numeris dokumente',quantity:'Kiekis',unit:'Mato vnt.',packages:'Pakuočių skaičius',packageType:'Pakuotės rūšis',national:'Nacionalinis požymis',community1:'Bendrijos požymis 1',community2:'Bendrijos požymis 2',sequence:'Eilė',code:'Kodas'};
function display(value){if(value===''||value==null)return '—';if(typeof value==='boolean')return value?'Taip':'Ne';if(typeof value==='string')return value;if(Array.isArray(value))return value.length?value.map(r=>Object.entries(r).filter(([,v])=>v).map(([k,v])=>labels[k]+': '+v).join(' · ')).join('\n'):'Tuščias sąrašas';return Object.entries(value).map(([key,v])=>labels[key]+': '+(v||'—')).join('\n')}
export default function ExSelectiveCopy({ctx,initialMode=2,onClose}){
 const {me,loading}=useAuth();
 const preferenceScope=loading?null:exCopyPreferenceScope(ctx,me),[openedPreferenceScope]=useState(()=>JSON.stringify(preferenceScope));
 const dateStore=useContext(ExDateDraftContext),pendingDates=Object.keys(dateStore?.drafts||{}).length>0;
 const dialog=useRef(null),[initial]=useState(ctx.tree),[path]=useState(ctx.projection.p.goods),[mode,setMode]=useState(initialMode),[sections,setSections]=useState(()=>readBrowserExCopyPreference(preferenceScope,initialMode).sections),[reviewedPlan,setReviewedPlan]=useState(null),[error,setError]=useState(''),[preferenceMessage,setPreferenceMessage]=useState('');
 const context={spec:ctx.spec,tree:ctx.tree,path:ctx.projection.p.goods,recordId:ctx.recordId,clientId:me?.client_id,userId:me?.id,readOnly:ctx.readOnly},[opened]=useState(context),contextProblem=exCopyContextProblem(opened,context)||(openedPreferenceScope!==JSON.stringify(preferenceScope)?'Pasikeitė parinkčių aplinka. Atverkite kopijavimą iš naujo.':''),locked=Boolean(contextProblem)||pendingDates;
 const result=useMemo(()=>{try{if(pendingDates)throw new Error(EX_COPY_PENDING_DATE_REASON);const date=sections.includes('D372')?additionalProcedureDate(opened.spec,initial,today()):null;return {date,plan:planExSelectiveCopy(opened.spec,initial,path,mode,{sections,catalog,date,conditions:ctx.conditions||[],pendingDates})}}catch(e){return {error:e.message}}},[opened,initial,path,mode,sections,ctx.conditions,pendingDates]);
 useEffect(()=>{const d=dialog.current,opener=document.activeElement;d.showModal();return()=>{d.close();if(opener?.isConnected)opener.focus()}},[]);
 function changeMode(value){setMode(value);setSections(readBrowserExCopyPreference(preferenceScope,value).sections);setReviewedPlan(null);setError('');setPreferenceMessage('')}
 function select(id,enabled){setSections(current=>enabled?[...current,id]:current.filter(s=>s!==id));setReviewedPlan(null);setError('');setPreferenceMessage('')}
 function savePreference(){if(locked)return;const saved=saveBrowserExCopyPreference(preferenceScope,mode,sections);setPreferenceMessage(saved.status==='saved'?'Parinktys išsaugotos šio naudotojo ir kliento aplinkai šioje naršyklėje.':'Parinkčių išsaugoti nepavyko. Dabartinį pasirinkimą galite naudoti šiam veiksmui.')}
 function standardFields(){setSections(exCopyDefaults(mode));setReviewedPlan(null);setError('');setPreferenceMessage('Pasirinkti standartiniai laukai. Norėdami juos prisiminti, išsaugokite parinktis.')}
 function apply(){if(locked||!reviewed||!result.plan)return;try{const next=applyExSelectiveCopy(ctx.spec,initial,ctx.tree,path,ctx.projection.p.goods,mode,{sections,catalog,date:result.date,conditions:ctx.conditions||[],pendingDates,readOnly:ctx.readOnly,openedContext:opened,currentContext:context});if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}}
 const plan=result.plan,reviewed=Boolean(plan&&reviewedPlan===plan);
 return createPortal(<dialog ref={dialog} className="customs-dialog ex-selective-copy" aria-label="Prekių laukų kopijavimas pagal šabloną" onCancel={e=>{e.preventDefault();e.stopPropagation();onClose()}} onKeyDown={e=>{if(e.key==='Escape')e.stopPropagation()}}>
  <header><strong>Prekių laukų kopijavimas pagal šabloną</strong><button type="button" aria-label="Uždaryti kopijavimo langą" onClick={onClose}>×</button></header>
  <label>Veiksmas <select aria-label="Kopijavimo veiksmas" value={mode} disabled={locked} onChange={e=>changeMode(Number(e.target.value))}>{exCopyActions.map(action=><option key={action.mode} value={action.mode}>{action.label}</option>)}</select></label>
  <fieldset><legend>Perkelti pasirinktus laukus</legend>{exCopySections.map(section=>{const available=mode===6?section.all:section.template;return <label key={section.id}><input type="checkbox" checked={sections.includes(section.id)} disabled={locked||!available} onChange={e=>select(section.id,e.target.checked)}/>{section.label}{!available&&' — „visoms“ išjungta'}</label>})}</fieldset>
  <div className="ex-copy-preferences"><button type="button" disabled={locked} onClick={savePreference}>Išsaugoti kopijavimo parinktis</button> <button type="button" disabled={locked} onClick={standardFields}>Pasirinkti standartinius laukus</button><p>Šablono ir „visoms“ parinktys saugomos atskirai šio naudotojo ir kliento aplinkai šioje naršyklėje. Parinkčių išsaugojimas blanko duomenų nekeičia.</p>{preferenceMessage&&<p role="status">{preferenceMessage}</p>}</div>
  {plan&&<p>Šaltinis: prekė <b>{plan.source.number}</b>. Gavėjos ({plan.targets.length}): {plan.targets.map(t=>t.number).join(', ')||'nėra'}.</p>}
  {contextProblem&&<p role="alert">{contextProblem}</p>}
  {(error||result.error)&&<p role="alert">{error||result.error}</p>}
  {plan&&<><div className="ex-selective-copy-preview"><table aria-label="Kopijavimo pakeitimų peržiūra"><thead><tr><th>Prekė</th><th>Laukas</th><th>Dabar</th><th>Po pritaikymo</th></tr></thead><tbody>{plan.changes.map((change,index)=><tr key={index}><td>{change.target}</td><td>{change.label}</td><td><pre>{display(change.before)}</pre></td><td><pre>{display(change.after)}</pre></td></tr>)}</tbody></table>{!plan.changes.length&&<p>Pakeitimų nėra.</p>}</div>{plan.warnings.map((warning,index)=><p className="ex-selective-copy-notice" key={index}>{warning}</p>)}</>}
  <details><summary>Kopijavimo apimtis ir išsaugomi duomenys</summary><ul>{exCopyLimits.map(text=><li key={text}>{text}</li>)}</ul><p>Šioje peržiūroje matomi ir išvalomi laukai, kai šaltinio reikšmė tuščia. Galutinė deklaracijos validacija atliekama įprasta patikros komanda.</p></details>
  <footer><label><input type="checkbox" checked={reviewed} disabled={locked||!plan?.changes.length} onChange={e=>setReviewedPlan(e.target.checked?plan:null)}/>Peržiūrėjau visų gavėjų pakeitimus ir išvalomas reikšmes.</label><div><button type="button" disabled={locked||!reviewed||!plan?.changes.length} onClick={apply}>Pritaikyti pakeitimus</button><button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></div></footer>
 </dialog>,document.body);
}

