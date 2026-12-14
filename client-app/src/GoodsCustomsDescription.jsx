import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';
import {useAuth} from './auth';
import FieldDialog from './FieldDialog';
import {useWorkWindowActive,useWorkWindowGuard} from './WorkWindowContext';
import {customsDescriptionState,customsDescriptionTarget,customsDescriptionRequest,customsDescriptionReceipt,customsDescriptionFailure,customsDescriptionLength,customsDescriptionText,customsDescriptionLabels,customsDescriptionGeneration} from './goodsCustomsDescription.js';
import './GoodsCustomsDescription.css';

export function useGoodsCustomsDescriptions({draftId,contextKey:outerContextKey,registryRevision,goodsRevision,blocked=false}){
  const {me,loading}=useAuth(),owner=JSON.stringify([me?.id,me?.client_id]),openedOwner=useRef(null);
  if(openedOwner.current===null&&!loading&&me)openedOwner.current=owner;
  const contextKey=JSON.stringify([outerContextKey,owner]);
  const wrongOwner=loading||!me||openedOwner.current!==owner;
  const identity=useRef(draftId),context=useRef(contextKey),sequence=useRef(0),mounted=useRef(true),pending=useRef(null);
  const [state,setState]=useState(null),[loadedContext,setLoadedContext]=useState(null),[busy,setBusy]=useState(false),[request,setRequest]=useState(null),[error,setError]=useState(''),[blockedError,setBlockedError]=useState(false),[notice,setNotice]=useState('');
  const active=useWorkWindowActive();
  if(context.current!==contextKey){context.current=contextKey;sequence.current++;}
  const wrongDraft=identity.current!==draftId,base=`/api/admin/order_drafts/${identity.current}/document_register/goods/descriptions`;
  const contextCurrent=loadedContext===contextKey&&state?.registry_revision===registryRevision&&state?.goods_revision===goodsRevision;
  const unavailable=blocked||wrongDraft||wrongOwner||!contextCurrent||!state?.source_current||blockedError;
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;sequence.current++;};},[]);
  async function load(force=false){
    if(wrongDraft||wrongOwner||pending.current||(busy&&force!==true)||!Number.isSafeInteger(goodsRevision)||!Number.isSafeInteger(registryRevision))return;
    const token=++sequence.current,key=context.current;setBusy(true);setError('');
    try{const fresh=customsDescriptionState(await api(base),identity.current);if(mounted.current&&token===sequence.current){setState(fresh);setLoadedContext(key);setBlockedError(false);}}
    catch(cause){if(mounted.current&&token===sequence.current){setError(cause.message||'Aprašymų peržiūros gauti nepavyko.');setBlockedError(true);}}
    finally{if(mounted.current&&token===sequence.current)setBusy(false);}
  }
  useEffect(()=>{setBusy(false);if(!pending.current)load(true);},[contextKey,goodsRevision,registryRevision,loading]);
  useEffect(()=>{
    if(!active||busy||pending.current||blocked||!contextCurrent||!state?.targets.some(target=>target.status==='pending'||target.generation_pending))return;
    const timer=setTimeout(()=>load(),2500);return()=>clearTimeout(timer);
  },[active,busy,request,blocked,contextCurrent,state]);
  async function sendPending(){
    if(wrongDraft||wrongOwner||busy||!pending.current||blocked||!active)return false;
    let exact=pending.current;
    if(exact.attempted)exact=customsDescriptionFailure(exact,undefined,true);
    exact=Object.freeze({...exact,attempted:true});pending.current=exact;setRequest(exact);
    const token=++sequence.current,key=context.current;let acknowledged=false;setBusy(true);setError('');
    try{
      const response=await api(`${base}/${exact.action}`,{method:'POST',headers:{'X-Document-Register-Action':`descriptions_${exact.action}`},body:exact.body});
      if(!customsDescriptionReceipt(exact,response))throw new Error('Aprašymo veiksmo kvitas neatitinka užklausos. Išlaikyta ta pati užklausa.');
      acknowledged=true;customsDescriptionState(response,identity.current);
      const fresh=customsDescriptionState(await api(base),identity.current);
      if(!mounted.current||token!==sequence.current)return false;
      setState(fresh);setLoadedContext(key);setBlockedError(false);pending.current=null;setRequest(null);
      setNotice(exact.action==='confirm'?'Aprašymas deklaracijai išsaugotas ir patvirtintas. Originalas nepakeistas.':exact.action==='clarify'?'Operatoriaus faktas išsaugotas su istorija. Originalas nepakeistas; galima rengti naują DI peržiūros pasiūlymą.':'Aprašymo rengimas užregistruotas. Rezultatas bus parodytas peržiūrai.');return exact.action==='clarify'?fresh:true;
    }catch(cause){
      if(pending.current?.requestId===exact.requestId){pending.current=customsDescriptionFailure(exact,cause,acknowledged);setRequest(pending.current);}
      if(mounted.current&&token===sequence.current){setError(cause?.status===409?'Aprašymo arba šaltinių versija pasikeitė. Įvestis palikta; atnaujinkite aprašymų peržiūrą.':cause?.status===401||cause?.status===403?'Neturite teisių arba prisijungimo seansas pasibaigė.':cause?.status===422?'Patikrinkite aprašymą, jo ilgį ir peržiūros patvirtinimą.':'Veiksmo baigtis nepatvirtinta. Išlaikyta ta pati užklausa saugiam pakartojimui.');if(!pending.current)setBlockedError(true);}return false;
    }finally{if(mounted.current&&token===sequence.current)setBusy(false);}
  }
  async function act(target,action,description,reviewed){
    if(unavailable||busy||pending.current||!active)return false;
    try{pending.current=customsDescriptionRequest({state,target,action,description,reviewed,requestId:crypto.randomUUID()});setRequest(pending.current);}
    catch(cause){setError(cause.message);return false;}
    return sendPending();
  }
  useWorkWindowGuard({pending:!!request,busy:busy&&!!request,label:'DI aprašymai lietuviškai'});
  useEffect(()=>{const warn=event=>{if(pending.current){event.preventDefault();event.returnValue='';}};window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn);},[]);
  return {state,busy,request,error,notice,load,act,retry:sendPending,blocked:unavailable,contextCurrent,lockGoods:!!request};
}

export function GoodsDescriptionToolbar({descriptions,dirty}){
  return <div className="goods-description-toolbar">
    <button type="button" onClick={descriptions.load} disabled={descriptions.busy||!!descriptions.request}>Atnaujinti DI aprašymų būsenas</button>
    {dirty&&<p>Yra neišsaugotų darbo eilučių. Pirmiausia jas išsaugokite; DI ir patvirtinimas remiasi išsaugota versija.</p>}
    {!descriptions.contextCurrent&&descriptions.state&&<p>Aprašymų kontekstas neatitinka darbo registro. Atnaujinkite prekių registrą ir aprašymų peržiūrą.</p>}
    {descriptions.error&&<p role="alert">{descriptions.error}</p>}{descriptions.notice&&<p role="status">{descriptions.notice}</p>}
    {descriptions.request&&<p role="alert">Ankstesnio aprašymo veiksmo baigtis dar nepatvirtinta. <button type="button" disabled={descriptions.busy||dirty} onClick={descriptions.retry}>Pakartoti tą patį aprašymo veiksmą</button></p>}
  </div>;
}

export default function GoodsCustomsDescription({descriptions,lineId,lineIds,sources=[],label='Prekės aprašymas'}){
  const [open,setOpen]=useState(false),[text,setText]=useState(''),[reviewed,setReviewed]=useState(false),[edited,setEdited]=useState(false),[localError,setLocalError]=useState('');
  const [wingForm,setWingForm]=useState(''),[factNote,setFactNote]=useState(''),[factSource,setFactSource]=useState(''),[factReviewed,setFactReviewed]=useState(false),[factEdited,setFactEdited]=useState(false),[qualifierDisposition,setQualifierDisposition]=useState('');
  const target=customsDescriptionTarget(descriptions.state,{lineId,lineIds}),active=useWorkWindowActive();
  const initialContext=useRef(null),identity=useRef(null);
  const maxLength=descriptions.state?.max_length||280,count=customsDescriptionLength(text);
  const pending=!!descriptions.request,ownPending=descriptions.request?.targetId===target?.target_id;
  const changedContext=open&&initialContext.current!==target?.context_sha256;
  useEffect(()=>{if(changedContext)setReviewed(false);},[changedContext]);
  const disabled=descriptions.blocked||descriptions.busy||pending||!active||changedContext;
  let valid=false,validationError="";try{customsDescriptionText(text,maxLength);valid=true;}catch(error){validationError=error.message;}
  const trusted=target?.status==='confirmed'&&target.approved?.current!==false&&descriptions.contextCurrent&&!descriptions.blocked;
  const display=trusted?target.approved.description_lt:target?.proposal?.current!==false?target?.proposal?.description_lt:'';
  const generation=customsDescriptionGeneration(descriptions.state,target);
  const status=target?(descriptions.contextCurrent?(target.status==='confirmed'&&!trusted?'Aktualumą reikia patikrinti':['pending','deferred'].includes(target.status)?generation.label:customsDescriptionLabels[target.status]):'Aktualumą reikia patikrinti'):'Nėra išsaugoto tikslo';
  function show(){
    if(!target)return;
    initialContext.current=target.context_sha256;identity.current=target.target_id;
    setQualifierDisposition(target.operator_fact_review?.current?target.operator_fact_review.qualifier_disposition||'':'');
    setWingForm(target.operator_fact_review?.current?target.operator_fact_review.wing_form:'');setFactNote(target.operator_fact_review?.current?target.operator_fact_review.note:'');setFactSource(target.operator_fact_review?.current?target.operator_fact_review.source_reference:'');setFactReviewed(false);setFactEdited(false);
    setText(target.approved?.description_lt||target.proposal?.description_lt||'');setReviewed(false);setEdited(false);setLocalError('');setOpen(true);
  }
  function close(){
    if(pending){setLocalError('Pirmiausia užbaikite arba saugiai pakartokite nepatvirtintą aprašymo veiksmą.');return;}
    if((edited||factEdited)&&!window.confirm('Uždaryti nepatvirtinto aprašymo taisymą? Išsaugotas originalas ir ankstesnis patvirtinimas liks nepakeisti.'))return;
    setEdited(false);setOpen(false);
  }
  async function confirm(){
    if(!target||disabled||identity.current!==target.target_id)return;
    const success=await descriptions.act(target,'confirm',text,reviewed);if(success){setEdited(false);setReviewed(false);}
  }
  async function clarify(){
    if(!target||disabled||identity.current!==target.target_id)return;
    const facts={wing_form:wingForm,note:factNote,source_reference:factSource};if(qualifierDisposition)facts.qualifier_disposition=qualifierDisposition;
    const result=await descriptions.act(target,'clarify',facts,factReviewed);
    if(result){const fresh=result.targets?.find(row=>row.target_id===target.target_id);if(fresh)initialContext.current=fresh.context_sha256;setFactEdited(false);setFactReviewed(false);setReviewed(false);}
  }
  function useProposal(){setText(target.proposal.description_lt);setReviewed(false);setEdited(true);setLocalError('');}
  useWorkWindowGuard({dirty:open&&(edited||reviewed||factEdited||factReviewed),pending:open&&ownPending,label:'Aprašymas deklaracijai'});
  useEffect(()=>{const warn=event=>{if(open&&(edited||reviewed||factEdited||factReviewed)){event.preventDefault();event.returnValue='';}};window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn);},[open,edited,reviewed,factEdited,factReviewed]);
  return <div className="goods-customs-description-cell">
    <strong className={trusted?'goods-description-confirmed':''}>{status}</strong>
    {generation.label&&status!==generation.label&&<p role="status">{generation.label}</p>}
    {display&&<p className="goods-description-excerpt" title={display}>{display}</p>}
    <button type="button" disabled={!target||descriptions.busy} onClick={show} aria-label={`${label} — peržiūrėti DI aprašymą LT`}>Peržiūrėti</button>
    {open&&<FieldDialog portal className="goods-description-dialog" title={`${label} — DI aprašymas LT`} onClose={close}>
      <p>Originalas išlieka. Šiame aprašymų sraute į deklaraciją keliaus tik atskirai patvirtintas aktualus aprašymas.</p>
      {(changedContext||!target||identity.current!==target.target_id)&&<p role="alert">Pasikeitė šio tikslo kontekstas. Jūsų tekstas paliktas palyginimui; uždarykite peržiūrą išsaugoję reikalingas pataisas ir atverkite aktualų tikslą iš naujo.</p>}
      <div className="goods-description-columns"><section><h4>Originalus aprašymas</h4><p className="goods-description-text">{target?.original_description||'Šaltinis nepasiekiamas — TODO'}</p>
        {!!sources.length&&<ul>{sources.filter(source=>Number.isSafeInteger(source.document_id)&&source.document_id>0).map((source,index)=><li key={`${source.document_id}:${source.page}:${index}`}><a href={`/api/admin/draft_documents/${source.document_id}/download${Number.isSafeInteger(source.page)&&source.page>0?'#page='+source.page:''}`} target="_blank" rel="noopener noreferrer">Originalas {source.document_id}{source.page?` · ${source.page} psl.`:''}</a></li>)}</ul>}
      </section><section><h4>DI pasiūlymas</h4><p className="goods-description-text">{target?.proposal?.description_lt||'Pasiūlymo dar nėra.'}</p>
        {target?.proposal?.current===false&&<p role="alert">Ankstesnio pasiūlymo šaltiniai pasikeitę.</p>}
        {!!target?.proposal?.uncertainties?.length&&<><strong>Reikia patikslinti</strong><ul>{target.proposal.uncertainties.map((value,index)=><li key={index}>{value}</li>)}</ul></>}
        {target?.proposal?.identity&&<details><summary>Modelio ir pasiūlymo kilmė</summary><pre>{JSON.stringify(target.proposal.identity,null,2)}</pre></details>}
        {generation.label&&<p role="status">{generation.label}. {generation.detail}</p>}
        <button type="button" disabled={disabled||!generation.canGenerate} onClick={()=>descriptions.act(target,'generate')}>{generation.waiting?'Laukia DI vykdytojo':target?.deferral?.retry_exhausted?'Pakartoti DI rengimą':'Parengti DI pasiūlymą'}</button>
        <button type="button" disabled={disabled||!target?.proposal?.description_lt||target?.proposal?.current===false} onClick={useProposal}>Naudoti pasiūlymą taisymui</button>
      </section></div>
      {target?.target_kind==='line'&&/\bwings\b/i.test(target.original_description||'')&&<section className="goods-description-operator-facts">
        <h4>Operatoriaus patikslinta prekės forma</h4>
        <p>Originalo nekeičia. Patikslinimas turi atskirą darbuotojo, šaltinio ir versijų istoriją. Žyma „not classified“ nenustato, ar prekė yra sveiki sparneliai, jų dalys ar be kaulų. Jos netraukimą į LT tekstą reikia patvirtinti atskirai.</p>
        {target.operator_fact_review&&<p>Istorija: {target.operator_fact_review.wing_form==='parts'?'Sparnelių dalys':'Sveiki sparneliai'} · darbuotojas {target.operator_fact_review.actor_id} · {target.operator_fact_review.current?'aktualus':'šaltiniai pasikeitę — reikia peržiūrėti iš naujo'} · {target.operator_fact_review.source_reference}{target.operator_fact_review.qualifier_disposition==='omit_supplier_label'?' · Tiekėjo žymos netraukimas patvirtintas atskirai':''}</p>}
        <label>Prekės forma<select aria-label="Operatoriaus patikslinta prekės forma" value={wingForm} disabled={disabled} onChange={event=>{setWingForm(event.target.value);setFactReviewed(false);setFactEdited(true);}}><option value="">Pasirinkite pagal patvirtintą informaciją</option><option value="parts">Sparnelių dalys</option><option value="whole">Sveiki sparneliai</option></select></label>
        {/not\s+classified\s*\.?$/i.test(target.original_description||'')&&<label>Tiekėjo žyma „not classified“<select aria-label="Tiekėjo žymos netraukimas į LT aprašymą" value={qualifierDisposition} disabled={disabled} onChange={event=>{setQualifierDisposition(event.target.value);setFactReviewed(false);setFactEdited(true);}}><option value="">Sprendimo nėra — lieka TODO, tik dalinė peržiūra</option><option value="omit_supplier_label">Tiekėjo žymos į LT aprašymą netraukti; originalas lieka</option></select></label>}
        <label>Patikslinimo šaltinis<input aria-label="Prekės formos patikslinimo šaltinis" value={factSource} maxLength={500} disabled={disabled} onChange={event=>{setFactSource(event.target.value);setFactReviewed(false);setFactEdited(true);}}/></label>
        <label>Patikslinimo pagrindas<textarea aria-label="Prekės formos patikslinimo pagrindas" value={factNote} maxLength={500} disabled={disabled} onChange={event=>{setFactNote(event.target.value);setFactReviewed(false);setFactEdited(true);}}/></label>
        <label><input type="checkbox" checked={factReviewed} disabled={disabled} onChange={event=>setFactReviewed(event.target.checked)}/> Patvirtinu prekės formą ir tik aiškiai pasirinktą tiekėjo žymos netraukimą. Tai nėra žymos reikšmės ar prekės klasifikacijos nustatymas.</label>
        <button type="button" disabled={disabled||!wingForm||!factReviewed||factSource.trim().length<8||factNote.trim().length<8} onClick={clarify}>Išsaugoti prekės formos patikslinimą</button>
      </section>}
      {target?.operator_fact_review?.current&&target.operator_fact_review.qualifier_disposition==='omit_supplier_label'&&<p role="status">Operatorius patvirtino tik tiekėjo žymos „{target.operator_fact_review.qualifier_omission?.text}“ netraukimą į LT aprašymą. Originalas ir sprendimo istorija išsaugoti; prekės kodas ar kiti faktai tuo nenustatomi.</p>}
      {target?.partial_preview_only&&<p role="alert">Tai tik dalinis žinomų faktų aprašymo bandymas. Originalo „not classified“ lieka TODO; galutinis aprašymas negali būti patvirtintas ar perkeltas į deklaraciją.</p>}
      {target?.approved&&<details><summary>Anksčiau išsaugotas žmogaus aprašymas{trusted?' — aktualus':''}</summary><p className="goods-description-text">{target.approved.description_lt}</p><p>Darbuotojas: {String(target.approved.actor_id??'nenurodyta')} · {String(target.approved.recorded_at??'')}</p>{target.approved.current===false&&<p>Šaltiniai pasikeitę — reikia patvirtinti iš naujo.</p>}</details>}
      <label className="goods-description-final-label">Aprašymas deklaracijai<textarea aria-label="Aprašymas deklaracijai" value={text} onChange={event=>{setText(event.target.value);setReviewed(false);setEdited(true);}} disabled={pending||descriptions.busy||changedContext}/></label>
      <p className={count>maxLength?'goods-description-over-limit':''} aria-live="polite">{count} / {maxLength} ženklų · skaičiuojama po Unicode NFC normalizavimo. Tekstas automatiškai nenukerpamas.</p>
      <p>Leidžiami lietuviški ir lotyniški rašmenys, paprastos kabutės ir %. Daugybai naudokite x. Netinkami simboliai nekeičiami automatiškai.</p>
      {text&&!valid&&<p role="alert">{validationError}</p>}
      <label className="goods-description-reviewed"><input type="checkbox" checked={reviewed} disabled={disabled||!valid} onChange={event=>setReviewed(event.target.checked)}/> Peržiūrėjau originalą ir patvirtinu, kad tekstas lietuviškai tiksliai aprašo šią prekę arba grupę.</label>
      {(localError||descriptions.error)&&<p role="alert">{localError||descriptions.error}</p>}
      {descriptions.notice&&<p role="status">{descriptions.notice}</p>}
      {descriptions.blocked&&<p>Pirmiausia išsaugokite aktualias darbo eilutes ir atnaujinkite aprašymų peržiūrą.</p>}
      <div className="goods-description-actions"><button type="button" disabled={disabled||!valid||!reviewed||target?.partial_preview_only} onClick={confirm}>Išsaugoti ir patvirtinti aprašymą</button>
        {ownPending&&<button type="button" disabled={descriptions.busy||descriptions.blocked} onClick={descriptions.retry}>Pakartoti tą patį aprašymo veiksmą</button>}
        <button type="button" disabled={descriptions.busy||pending} onClick={descriptions.load}>Atnaujinti būseną</button></div>
    </FieldDialog>}
  </div>;
}
