import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {paperField} from './paperBlankModel';
import ExNativeDialog from './ExNativeDialog';
import FieldCodeChoices from './FieldCodeChoices';
import ExVehicleDescription,{useVehicleDescription} from './ExVehicleDescription.jsx';
import {VEHICLE_DESCRIPTION_TOKENS} from './exVehicleDescription';
import {vehicleDescriptionConditionsKeys,commitExVehicleDescriptionDraft} from './exGoodsDescription';
import {useAuth} from './auth';
import catalog from './exGoodsDescriptionForms.json';
import {SPECIALIST_FIELDS,SPECIALIST_GEOMETRY,descriptionContextProblem,specialistConditionsKey,commitExSpecialistDraft,exDescriptionState,descriptionEditState,applyExDescription,specialistDraft,applyExSpecialist} from './exGoodsDescription';
import './ExRecipients.css';
import './ExGoodsDescription.css';

const kindLabel=kind=>kind==='Vehicle'?'Transporto priemonės duomenys':'Ginklo duomenys';
const contextFor=(ctx,me)=>({tree:ctx.tree,spec:ctx.spec,path:ctx.projection.p.goods,recordId:ctx.recordId,userId:me?.id,clientId:ctx.clientId??ctx.client_id??me?.client_id});
function FullDescription({ctx,path,scale,onClose}){
 const {me}=useAuth(),[opened]=useState(()=>contextFor(ctx,me)),initial=opened.tree,[initialValue]=useState(()=>paperField(ctx.spec,ctx.tree,path+'/descriptionOfGoods[1]').value),[value,setValue]=useState(initialValue),[error,setError]=useState('');
 // Use the opened value for editability: clearing a prohibited existing value
 // must not disable Apply after the user removes its final character.
 const stale=Boolean(descriptionContextProblem(opened,contextFor(ctx,me))),condition=descriptionEditState(ctx.conditions||[],path+'/descriptionOfGoods[1]',initialValue),locked=ctx.readOnly||stale||condition.disabled;
 const apply=()=>{if(locked)return;try{const next=applyExDescription(ctx.spec,initial,ctx.tree,path,value,{readOnly:ctx.readOnly,conditions:ctx.conditions});if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}};
 return <ExNativeDialog title="31 · Visas prekės aprašymas" width={650} height={330} scale={scale} onClose={onClose} className="ex-description-full"><div className="ex-description-full-body"><textarea autoFocus aria-label="31 · Visas prekės aprašymas" value={value} readOnly={locked} onChange={e=>setValue(e.target.value)} onKeyDown={e=>{if(e.ctrlKey&&e.key==='Enter'){e.preventDefault();apply()}}}/><output>{Array.from(value).length} / 512 ženklų</output>{condition.reason&&<p>{condition.reason}</p>}{stale&&<p role="alert">Deklaracija arba prekė pasikeitė. Atverkite laukelį iš naujo.</p>}{error&&<p role="alert">{error}</p>}</div><footer><button type="button" disabled={locked} onClick={apply}>Pritaikyti</button><button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></footer></ExNativeDialog>;
}

export function ExGoodsSpecialist({ctx,path,kind,index=0,scale=1.25,onClose}){
 const {me}=useAuth(),[opened]=useState(()=>contextFor(ctx,me)),initial=opened.tree,[working,setWorking]=useState(ctx.tree),[draft,setDraft]=useState(()=>specialistDraft(ctx.spec,ctx.tree,path,kind,index)),[error,setError]=useState('');
 const [openedConditionsKey]=useState(()=>specialistConditionsKey(ctx.conditions,path,kind)),conditionsChanged=openedConditionsKey!==specialistConditionsKey(ctx.conditions,path,kind);
 const serialGrid=useRef(null),serialFocus=useRef(null),[selectedSerial,setSelectedSerial]=useState(0);
 const stale=Boolean(descriptionContextProblem(opened,contextFor(ctx,me)))||conditionsChanged,locked=ctx.readOnly||stale,state=exDescriptionState(opened.spec,working,path,catalog),form=state.forms.find(f=>f.kind===kind),geometry=SPECIALIST_GEOMETRY[kind],base=path+'/'+kind+'['+(draft.index+1)+']';
 const options={readOnly:ctx.readOnly,conditions:ctx.conditions||[]},groupCondition=descriptionEditState(options.conditions,base,form.count>draft.index?'1':'');
 const [openedVehicleKeys]=useState(()=>vehicleDescriptionConditionsKeys(ctx.conditions,path));
 const descriptionCondition=descriptionEditState(options.conditions,path+'/descriptionOfGoods[1]',state.description),descriptionChanged=openedVehicleKeys.description!==vehicleDescriptionConditionsKeys(ctx.conditions,path).description;
 const vehicle=useVehicleDescription({enabled:kind==='Vehicle',ctx,path,fields:draft.fields,description:state.description,locked:locked||draft.remove,ownerKey:JSON.stringify([ctx.recordId,me?.id,ctx.clientId??ctx.client_id??me?.client_id])});
 const replaceDescription=kind==='Vehicle'&&!draft.remove&&vehicle.replaceDescription;
 const applyLocked=locked||(replaceDescription&&(vehicle.invalid||descriptionChanged||descriptionCondition.disabled));
 useEffect(()=>{if(serialFocus.current===null)return;serialGrid.current?.querySelector(`[data-serial="${serialFocus.current}"] input`)?.focus();serialFocus.current=null},[draft.serials]);
 const change=(tag,value)=>{setDraft(d=>({...d,fields:{...d.fields,[tag]:value}}));setError('')};
 const flush=()=>ctx.readOnly?working:applyExSpecialist(ctx.spec,working,working,path,draft,catalog,options);
 function select(nextIndex){try{if(stale)return;const next=flush();setWorking(next);setDraft(specialistDraft(ctx.spec,next,path,kind,nextIndex));setError('')}catch(e){setError(e.message)}}
 function addCard(){try{if(locked||!form.active||groupCondition.prohibited)return;const next=flush(),count=exDescriptionState(ctx.spec,next,path,catalog).forms.find(f=>f.kind===kind).count;setWorking(next);setDraft(specialistDraft(ctx.spec,next,path,kind,count));setError('')}catch(e){setError(e.message)}}
 function addSerial(){if(locked||draft.remove||groupCondition.prohibited||draft.serials.length>=999)return;serialFocus.current=draft.serials.length;setSelectedSerial(draft.serials.length);setDraft(d=>({...d,serials:[...d.serials,{sourceIndex:null,number:''}]}))}
 function removeSerial(i){if(locked||draft.remove)return;setDraft(d=>({...d,serials:d.serials.filter((_,j)=>i!==j)}));setSelectedSerial(Math.max(0,i-1))}
 const apply=()=>{if(applyLocked)return;try{const next=kind==='Vehicle'?commitExVehicleDescriptionDraft(opened,contextFor(ctx,me),draft,catalog,openedVehicleKeys,{...options,replaceDescription,description:vehicle.output}):commitExSpecialistDraft(initial,ctx.tree,flush(),path,kind,openedConditionsKey,options);if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}};
 function input(tag,label){
  const field=paperField(ctx.spec,working,base+'/'+tag+'[1]'),value=draft.fields[tag],condition=descriptionEditState(options.conditions,base+'/'+tag+'[1]',value),disabled=locked||draft.remove||condition.disabled;
  const code=Boolean(field.schema?.codelist),numeric=field.schema?.facets?.base==='integer';
  const token=kind==='Vehicle'?VEHICLE_DESCRIPTION_TOKENS.find(item=>item.field===tag):null,knownLabel=vehicle.labels[tag];
  return <div className={'ex-specialist-field'+(code?' ex-specialist-code':'')} key={tag}><label htmlFor={'specialist-'+kind+'-'+tag}>{label}</label><div><input id={'specialist-'+kind+'-'+tag} aria-label={label} title={condition.reason||label} value={value} readOnly={disabled} inputMode={numeric?'numeric':undefined} onChange={e=>change(tag,e.target.value)} onKeyDown={e=>{if(e.key==='F3'&&code&&!disabled&&!condition.prohibited){e.preventDefault();e.currentTarget.parentElement.querySelector('.customs-code-trigger button')?.click()}}}/>{code&&!disabled&&!condition.prohibited&&<FieldCodeChoices portal schema={field.schema} spec={ctx.spec} root={working} goods={state.node} value={value} onChange={v=>change(tag,v)}/>} {token&&code&&<span className="ex-vehicle-code-label">{knownLabel?.code===value?knownLabel.label:value?'Pavadinimas nepatvirtintas':''}</span>}{token&&['vinNumber','engineNumber'].includes(tag)&&<small>{Array.from(value).length}</small>}</div>{token&&<button className="ex-vehicle-copy-row" type="button" aria-label={'Kopijuoti '+label+' į aprašymą'} title={'Kopijuoti '+label+' pagal ['+token.token+']'} disabled={locked||draft.remove||vehicle.automatic} onClick={()=>vehicle.copy(token.token)}>L{Number(token.token.slice(1))}</button>}</div>;
 }
 return <ExNativeDialog title={kindLabel(kind)} {...geometry} scale={scale} onClose={onClose} className={'ex-specialist-dialog ex-specialist-'+kind.toLowerCase()}><div className="ex-specialist-body" onKeyDown={e=>{if(e.ctrlKey&&e.key==='Enter'){e.preventDefault();apply()}}}>
  <div className="ex-specialist-heading"><label>Prekės Nr. <input value={state.number} readOnly/></label><label>Prekės kodas <input value={state.code} readOnly/></label></div>
  {kind==='Gun'&&<div className="ex-specialist-navigation"><label>Kortelė <select aria-label="Ginklo kortelė" value={draft.index} disabled={stale||draft.remove} onChange={e=>select(Number(e.target.value))}>{Array.from({length:Math.max(form.count,draft.index+1)},(_,i)=><option key={i} value={i}>{i<form.count?`${i+1} iš ${form.count}`:'Nauja kortelė'}</option>)}</select></label><button type="button" onClick={addCard} disabled={locked||!form.active||groupCondition.prohibited||form.count>=form.max}>Nauja</button></div>}
  {kind==='Vehicle'?<ExVehicleDescription model={vehicle} original={state.description} locked={locked||draft.remove} descriptionLocked={descriptionCondition.disabled||descriptionChanged} descriptionReason={descriptionChanged?'Pasikeitė 31 laukelio taikymo sąlygos. Norėdami pakeisti aprašymą, atverkite kortelę iš naujo.':descriptionCondition.reason}/>:<label className="ex-specialist-caption"><span>Prekės aprašymas</span><textarea aria-label="Prekės aprašymas kortelėje" value={state.description} readOnly/></label>}
  {!form.active&&form.count>0&&<p className="ex-specialist-notice">Pagal dabartinį prekės kodą ši kortelė neparenkama. Anksčiau įvesti duomenys išsaugoti.</p>}
  {draft.remove?<p role="status">Paspaudus „Pritaikyti“ ši kortelė bus pašalinta iš prekės. Kitų kortelių duomenys išliks. <button type="button" onClick={()=>setDraft(d=>({...d,remove:false}))}>Palikti kortelę</button></p>:<><div className="ex-specialist-fields">{SPECIALIST_FIELDS[kind].map(([tag,label])=>input(tag,label))}</div>
  {kind==='Gun'&&<section className="ex-specialist-serials"><div><strong>Serijos Nr.</strong><button type="button" disabled={locked||groupCondition.prohibited||draft.serials.length>=999} onClick={addSerial}>＋</button><button type="button" disabled={locked||!draft.serials.length} onClick={()=>removeSerial(selectedSerial)}>−</button><span>{draft.serials.length} / 999</span></div><div ref={serialGrid} className="ex-specialist-serial-grid"><table aria-label="Ginklo serijos numeriai"><thead><tr><th>Eil.</th><th>Serijos Nr.</th></tr></thead><tbody>{draft.serials.map((row,i)=>{const condition=descriptionEditState(options.conditions,base+'/SerialNumber['+((row.sourceIndex??i)+1)+']/number[1]',row.number);return <tr key={row.sourceIndex===null?'new-'+i:row.sourceIndex} data-serial={i} tabIndex={0} aria-selected={selectedSerial===i} onFocus={()=>setSelectedSerial(i)} onKeyDown={e=>{if(e.target!==e.currentTarget)return;if(['Enter','F2'].includes(e.key)){e.preventDefault();e.currentTarget.querySelector('input')?.focus()}if(e.key==='Insert'){e.preventDefault();addSerial()}if(e.key==='Delete'){e.preventDefault();removeSerial(i)}}}><td>{i+1}</td><td><input aria-label={'Serijos numeris '+(i+1)} value={row.number} readOnly={locked||condition.disabled} title={condition.reason||'Serijos numeris'} onChange={e=>setDraft(d=>({...d,serials:d.serials.map((r,j)=>i===j?{...r,number:e.target.value}:r)}))}/></td></tr>})}</tbody></table></div></section>}</>}
  {groupCondition.reason&&<p>{groupCondition.reason}</p>}{stale&&<p role="alert">{conditionsChanged?'Pasikeitė šios prekės kortelės taikymo sąlygos.':'Deklaracija, prekė arba naudotojo aplinka pasikeitė.'} Atverkite kortelę iš naujo; nepatvirtinti pakeitimai nebus įrašyti.</p>}{error&&<p role="alert">{error}</p>}
 </div><footer>{form.count>draft.index&&!draft.remove&&<button type="button" disabled={locked} onClick={()=>setDraft(d=>({...d,remove:true}))}>Pašalinti kortelę</button>}<span/><button type="button" disabled={applyLocked} onClick={apply}>Pritaikyti</button><button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></footer></ExNativeDialog>;
}

// Native three-line area; XML remains one full description. F4/↗ is an explicit
// web full-text editor. Focus opens only the classifier-selected native card.
export default function ExGoodsDescription({ctx,scale=1.25,modalOpen=false}){
 const {me}=useAuth(),path=ctx.projection.p.goods,[opened,setOpened]=useState(null),[error,setError]=useState(''),[overflow,setOverflow]=useState(false),area=useRef(null),skipFocus=useRef(false),restoreFrame=useRef(null),latest=useRef(null);
 latest.current={...contextFor(ctx,me),readOnly:ctx.readOnly,modalOpen,opened};
 let state=null,displayError=error;try{state=exDescriptionState(ctx.spec,ctx.tree,path,catalog)}catch(e){if(!displayError)displayError=e.message}
 const value=state?.description||'',condition=descriptionEditState(ctx.conditions||[],path+'/descriptionOfGoods[1]',value),locked=ctx.readOnly||!state||condition.disabled;
 useLayoutEffect(()=>{const element=area.current;if(!element)return;const measure=()=>setOverflow(element.scrollHeight>element.clientHeight+1||element.scrollWidth>element.clientWidth+1);measure();const observer=new ResizeObserver(measure);observer.observe(element);return()=>observer.disconnect()},[value]);
 useEffect(()=>()=>{if(restoreFrame.current!==null)cancelAnimationFrame(restoreFrame.current);skipFocus.current=false},[]);
 const close=()=>{
  const closed=opened;if(!closed)return;
  if(restoreFrame.current!==null)cancelAnimationFrame(restoreFrame.current);
  skipFocus.current=closed.opener===area.current;setOpened(null);
  restoreFrame.current=requestAnimationFrame(()=>{
   restoreFrame.current=null;const current=latest.current;
   // Apply may legitimately replace the tree. Restore only within the same
   // record, goods and viewer, after the dialog cleanup has completed.
   const sameContext=['spec','path','recordId','userId','clientId','readOnly'].every(key=>closed.context[key]===current[key]);
   try{if(sameContext&&!current.opened&&!current.modalOpen&&!document.querySelector('dialog[open]')&&closed.opener?.isConnected&&area.current?.parentElement?.contains(closed.opener)){
    skipFocus.current=closed.opener===area.current;closed.opener.focus();
   }}finally{skipFocus.current=false}
  });
 };
 function openSpecial(kind){if(!state||modalOpen||document.querySelector('dialog[open]'))return;try{specialistDraft(ctx.spec,ctx.tree,path,kind);setError('');setOpened({kind,path,opener:document.activeElement,context:latest.current})}catch(e){setError(e.message)}}
 function focus(){if(skipFocus.current){skipFocus.current=false;return}if(state?.match.kind)openSpecial(state.match.kind)}
 function full(){if(!state||modalOpen||document.querySelector('dialog[open]'))return;setError('');setOpened({kind:'description',path,opener:document.activeElement,context:latest.current})}
 return <div className="ex-description-field"><textarea ref={area} aria-label="31 · Prekės aprašymas" title={displayError||condition.reason||value||'31 · Prekės aprašymas (F4 – visas tekstas)'} value={value} rows={3} readOnly={locked} onFocus={focus} onChange={e=>{try{const next=applyExDescription(ctx.spec,ctx.tree,ctx.tree,path,e.target.value,{readOnly:ctx.readOnly,conditions:ctx.conditions,allowDraftWhitespace:true});setError('');ctx.onChange(next)}catch(e){setError(e.message)}}} onKeyDown={e=>{if(e.key==='F4'){e.preventDefault();full()}}}/><div className="ex-description-tools"><button type="button" aria-label="31 · Atverti visą prekės aprašymą" title={overflow?'Ne visas tekstas telpa trijose eilutėse. Atverti visą aprašymą (F4)':'Visas aprašymas (F4)'} onClick={full}>{overflow?'…':'↗'}</button>{state?.forms.filter(f=>f.active||f.count).map(f=><button key={f.kind} type="button" title={kindLabel(f.kind)} aria-label={kindLabel(f.kind)} onClick={()=>openSpecial(f.kind)}>{f.kind==='Vehicle'?'TP':'G'}</button>)}</div>{displayError&&<span className="ex-description-error" role="alert">{displayError}{ctx.open&&<button type="button" onClick={()=>ctx.open(path)}>Visi prekės duomenys</button>}</span>}{opened?.kind==='description'?<FullDescription ctx={ctx} path={opened.path} scale={scale} onClose={close}/>:opened&&<ExGoodsSpecialist ctx={ctx} path={opened.path} kind={opened.kind} scale={scale} onClose={close}/>}</div>;
}
