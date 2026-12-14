import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useAuth} from './auth';
import {api, apiGet} from './api';
import {createWorkingCopyController} from './workingCopyController';

const BASE = '/api/record-templates/working-copies';
const stableText = value => JSON.stringify(value, (_key, item) => item && typeof item === 'object' && !Array.isArray(item)
  ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item);
const payloadText = body => stableText({content: body.content, editor_state: body.editor_state});
const emptyState = {phase:'idle',dirty:false,busy:false,pending:false,uncertain:false,archivePending:false,closed:false,error:null,canRetry:false};

// The caller must hold controls while blocking, and apply onRestore(content,
// editorState, copy) exactly. The handshake below prevents saving the old blank
// between the GET response and React applying the restored model.
export function useWorkingCopyAutosave({formKey,profileId,mode,recordId=null,baseDatasetId=null,
  content,editorState,ready=false,enabled=false,readOnly=false,onRestore,onArchived}) {
  const {me,loading:authLoading}=useAuth();
  const actor=JSON.stringify([me?.id??null,me?.client_id??null,me?.role_name??null]);
  const scope=useMemo(()=>({actor}),[actor,formKey,profileId,mode,recordId,baseDatasetId,readOnly]);
  const body={expected_actor_id:me?.id,profile_id:profileId,mode,record_id:recordId??null,base_dataset_id:baseDatasetId??null,
    content,editor_state:editorState||{date_drafts:{}}};
  const serialized=stableText(body),model=payloadText(body);
  const canInspect=!authLoading&&me?.id!=null&&Boolean(profileId)&&Boolean(enabled||(readOnly&&recordId));
  const canWrite=canInspect&&enabled&&!readOnly;
  const latest=useRef(null);
  latest.current={scope,owner:scope,ready:ready&&canInspect,enabled:canWrite,body,onRestore,onArchived,model};
  const [observed,setObserved]=useState(null),[bootstrap,setBootstrap]=useState(null),[reload,setReload]=useState(0);
  const controller=useMemo(()=>createWorkingCopyController({
    current:()=>latest.current,
    send:({method,path,bodyText,kind})=>api(path,{method,body:bodyText,headers:{'X-Record-Form-Action':kind==='archive'?'working-copy-save':'working-copy'}}),
    changed:value=>setObserved({scope,value}),
    onArchived:result=>latest.current.onArchived?.(result),
  }),[scope]);
  const boot=bootstrap?.scope===scope?bootstrap:{scope,phase:'waiting',error:null};
  const actualState=observed?.scope===scope?observed.value:controller.state();
  const state=readOnly&&boot.copy?{...emptyState,phase:'saved',id:boot.copy.id,revision:boot.copy.revision,
    payloadSha256:boot.copy.payload_sha256,savedAt:boot.copy.saved_at}:actualState;
  useEffect(()=>{controller.setMounted(true);return()=>controller.setMounted(false);},[controller]);

  useEffect(()=>{
    if(!canInspect||!ready){setBootstrap({scope,phase:'waiting',error:null});return;}
    let alive=true;const abort=new AbortController(),opened=latest.current.model;
    const valid=()=>alive&&latest.current.scope===scope;
    setBootstrap({scope,phase:'loading',error:null});
    async function recover(){
      try{
        const query=new URLSearchParams({profile_id:profileId,mode});
        if(recordId!=null)query.set('record_id',String(recordId));
        const list=await apiGet(`${BASE}?${query}`,{signal:abort.signal});
        if(!valid())return;
        if(!Array.isArray(list?.items)||list.has_more||list.items.length>1)throw new Error('Nepavyko vienareikšmiškai nustatyti aktualaus juodraščio. Naujas juodraštis nekuriamas.');
        if(!list.items.length){setBootstrap({scope,phase:'ready',error:null});return;}
        const item=list.items[0];
        if(item.profile_id!==profileId||item.mode!==mode||(item.record_id??null)!==(recordId??null))throw new Error('Juodraščio kontekstas nesutampa su atvertu dokumentu.');
        const copy=await apiGet(`${BASE}/${encodeURIComponent(item.id)}`,{signal:abort.signal});
        if(!valid())return;
        if(copy.id!==item.id||copy.profile_id!==profileId||copy.mode!==mode||(copy.record_id??null)!==(recordId??null))
          throw new Error('Juodraščio kontekstas nesutampa su atvertu dokumentu.');
        const matchingBase=(copy.base_dataset_id??null)===(baseDatasetId??null)&&copy.status==='open'&&copy.source_current===true&&copy.can_restore===true;
        if(readOnly&&!matchingBase){setBootstrap({scope,phase:'ready',error:null});return;}
        if(!matchingBase)
          throw new Error('Juodraščio arba archyvo versija pasikeitė. Įvestis nepakeista; prieš tęsdami suderinkite duomenis.');
        const requestedSources={import_source:latest.current.body.content?.import_source??null,preparation_source:latest.current.body.content?.preparation_source??null};
        const storedSources={import_source:copy.content?.import_source??null,preparation_source:copy.content?.preparation_source??null};
        if(mode==='new'&&(requestedSources.import_source!==null||requestedSources.preparation_source!==null)&&stableText(requestedSources)!==stableText(storedSources))
          throw new Error('Jau pradėtas kitos kilmės juodraštis. Pirmiausia užbaikite jį; ši įvestis nepakeista.');
        if(latest.current.model!==opened||controller.state().dirty||controller.pending())throw new Error('Kol buvo tikrinamas juodraštis, pasikeitė įvestis. Ji neperrašyta; prieš tęsdami suderinkite duomenis.');
        if(!copy.content||!copy.editor_state||typeof latest.current.onRestore!=='function')throw new Error('Nepavyko saugiai atkurti juodraščio turinio. Įvestis nepakeista.');
        if(!readOnly){const restored=controller.restore(copy);if(restored.status!=='restored')throw new Error('Juodraščio atkūrimas šiuo metu negalimas.');}
        const expected=payloadText(copy);
        setBootstrap({scope,phase:'applying',expected,copy,applied:false,error:null});
        await latest.current.onRestore(copy.content,copy.editor_state,copy);
        if(valid())setBootstrap(value=>value?.scope===scope&&value.phase==='applying'?{...value,applied:true}:value);
      }catch(error){if(valid()&&error.name!=='AbortError')setBootstrap({scope,phase:'error',error});}
    }
    void recover();
    return()=>{alive=false;abort.abort();};
  },[controller,scope,canInspect,ready,profileId,mode,recordId,baseDatasetId,readOnly,reload]);

  useEffect(()=>{
    if(boot.phase==='applying'&&boot.applied&&model===boot.expected)setBootstrap({...boot,phase:'ready'});
  },[boot,model]);
  useEffect(()=>{
    if(canWrite&&ready&&boot.phase==='ready')controller.change();
  },[controller,canWrite,ready,boot.phase,serialized]);

  const blocking=canInspect&&(!ready||boot.phase!=='ready'||Boolean(state.archivePending));
  const enabledNow=canWrite&&ready&&boot.phase==='ready';
  const flush=useCallback(()=>latest.current.scope===scope&&enabledNow?controller.flush():Promise.resolve({status:'blocked'}),[scope,enabledNow,controller]);
  const archive=useCallback(()=>latest.current.scope===scope&&enabledNow?controller.archive():Promise.resolve({status:'blocked'}),[scope,enabledNow,controller]);
  const retry=useCallback(()=>latest.current.scope===scope&&enabledNow?controller.retry():Promise.resolve({status:'blocked'}),[scope,enabledNow,controller]);
  const restore=useCallback(()=>{
    if(latest.current.scope!==scope||controller.pending()||controller.state().dirty)return {status:'blocked'};
    setReload(value=>value+1);return {status:'checking'};
  },[controller,scope]);
  return {state,enabled:enabledNow,readOnly,unsynced:canWrite&&(state.dirty||boot.phase==='applying'),blocking,
    busy:state.busy||canInspect&&['loading','applying'].includes(boot.phase),pending:state.pending,
    error:boot.error||state.error,bootstrapPhase:boot.phase,flush,archive,retry,restore};
}

export function WorkingCopyPanel({autosave}) {
  if(!autosave)return null;
  const {state,error,blocking,bootstrapPhase,readOnly}=autosave;
  let message=readOnly?(state.phase==='saved'?'Atvertas aktualus išsaugotas juodraštis':'Atverta archyvo versija'):
    state.phase==='saved'?'Juodraštis išsaugotas automatiškai':state.phase==='archived'?'Įrašyta į archyvą':
    state.phase==='uncertain'?'Išsaugojimo baigtis nežinoma. Pirmiausia pakartokite tą patį prašymą.':
    state.phase==='conflict'?'Juodraštis pasikeitė kitame lange. Jūsų įvestis neperrašyta.':
    state.phase==='unauthorized'?'Seansas pasibaigė arba nepakanka teisių. Įvestis neišsiųsta iš naujo.':
    state.busy?'Išsaugoma…':state.dirty?'Yra dar neišsaugotos įvesties.':'Juodraštis paruoštas pildyti.';
  if(blocking&&['waiting','loading'].includes(bootstrapPhase))message='Tikrinamas aktualus juodraštis…';
  if(bootstrapPhase==='applying')message='Atkuriamas išsaugotas juodraštis…';
  return <section className="working-copy-status" aria-label="Juodraščio išsaugojimas">
    <p role="status">{message}{state.savedAt&&state.phase==='saved'?` · ${new Date(state.savedAt).toLocaleString('lt-LT')}`:''}</p>
    {error&&<p role="alert">{error.message||String(error)}</p>}
    {state.canRetry&&<button type="button" disabled={!autosave.enabled||state.busy} onClick={autosave.retry}>Pakartoti tą patį išsaugojimą</button>}
    {bootstrapPhase==='error'&&!state.dirty&&!state.pending&&<button type="button" onClick={autosave.restore}>Patikrinti juodraštį dar kartą</button>}
  </section>;
}
