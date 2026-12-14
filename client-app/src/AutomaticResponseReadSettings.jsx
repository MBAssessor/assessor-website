import React, {useEffect,useRef,useState} from 'react';
import {chooseResponseReadSettings,parseResponseReadSettings,responseReadCycleStatusLabel,responseReadOriginLabel,responseReadOutcomeLabel,responseReadReasonLabel,responseReadStatusLabel,responseReadTime,settingsDraft,settingsUpdate} from './automaticResponseReadState.mjs';

const validId = value => Number.isSafeInteger(value) && value > 0;
const endpoint = requestId => `/api/admin/bap-cert-requests/${requestId}/response-read-settings`;

function Check({check}) {
  if (!check || typeof check !== 'object') return null;
  return <li>{responseReadOriginLabel(check.origin)} · {check.doc_id ? `DocID ${check.doc_id} · ` : ''}{Number.isSafeInteger(check.dataset_version) ? `v${check.dataset_version} · ` : ''}
    {responseReadOutcomeLabel(check.state)} · tikras tinklo patikrinimas: {responseReadTime(check.last_network_check_at)}
    {check.message_type ? ` · atsakymo tipas ${check.message_type}` : ''}{check.mrn ? ` · MRN ${check.mrn}` : ''}{check.error ? ` · klaida ${check.error}` : ''}
  </li>;
}

export default function AutomaticResponseReadSettings({requestId}) {
  const [settings,setSettings]=useState(null),[draft,setDraft]=useState(null),[loading,setLoading]=useState(false),[saving,setSaving]=useState(false);
  const [error,setError]=useState(''),[conflict,setConflict]=useState(false),[notice,setNotice]=useState(''),[notification,setNotification]=useState(null);
  const generation=useRef(0),snapshot=useRef(null),saveLatch=useRef(false),saveController=useRef(null),refresh=useRef(null),notificationId=useRef(null);

  useEffect(()=>{
    const own=++generation.current;let active=true,ongoing=null,controller=null,explicitRefresh=false;
    snapshot.current=null;notificationId.current=null;saveLatch.current=false;
    setSettings(null);setDraft(null);setLoading(validId(requestId));setSaving(false);setError('');setConflict(false);setNotice('');setNotification(null);
    saveController.current?.abort();saveController.current=null;
    if (!validId(requestId)) return ()=>{active=false;generation.current++};
    const load=async (resetDraft=false)=>{
      if (resetDraft) {if (explicitRefresh) return;explicitRefresh=true;setLoading(true);}
      if (ongoing) {
        if (!resetDraft) return ongoing;
        try { await ongoing; } catch { /* A fresh explicit GET still follows. */ }
      }
      if (!active || generation.current!==own) {explicitRefresh=false;return;}
      const ownController=new AbortController();controller=ownController;
      const work=(async()=>{
        try {
          const r=await fetch(endpoint(requestId),{method:'GET',credentials:'include',redirect:'error',cache:'no-store',signal:ownController.signal});
          const body=await r.json().catch(()=>null);
          if (!r.ok) throw new Error(r.status===403?'Neturite teisės matyti šio TEST leidimo.':'Nepavyko gauti automatinės patikros būsenos.');
          const current=parseResponseReadSettings(body);
          if (!active || generation.current!==own || chooseResponseReadSettings(snapshot.current,current)!==current) return;
          snapshot.current=current;setSettings(current);
          setDraft(previous=>resetDraft || !previous?.dirty ? settingsDraft(current) : previous);
          if (resetDraft) {setConflict(false);setNotice('Būsena atnaujinta iš serverio.');}
          if (current.notification?.id!==notificationId.current) {
            notificationId.current=current.notification?.id||null;
            setNotification(current.notification);
          }
          setError('');
        } catch (e) {
          if (active && generation.current===own && e.name!=='AbortError') setError(e.message);
        } finally {
          if (active && generation.current===own) setLoading(false);
        }
      })();
      ongoing=work;
      try { await work; } finally { if (ongoing===work) ongoing=null;if (resetDraft) explicitRefresh=false; }
    };
    refresh.current=load;
    load();const timer=setInterval(()=>load(),10000);
    return ()=>{active=false;generation.current++;clearInterval(timer);controller?.abort();saveController.current?.abort();refresh.current=null};
  },[requestId]);

  const save=async()=>{
    if (saveLatch.current || !validId(requestId) || !settings || !draft || conflict) return;
    let payload;
    try { payload=settingsUpdate(draft); } catch (e) {setError(e.message);return;}
    saveLatch.current=true;setSaving(true);setError('');setNotice('');
    const own=generation.current,controller=new AbortController();saveController.current=controller;
    try {
      const r=await fetch(endpoint(requestId),{method:'PUT',credentials:'include',redirect:'error',cache:'no-store',signal:controller.signal,
        headers:{'Content-Type':'application/json','X-Bap-Action':'test-login'},body:JSON.stringify(payload)});
      const body=await r.json().catch(()=>null);
      if (generation.current!==own) return;
      if (r.status===409) {setConflict(true);setError('Nustatymai pasikeitė kitur. Atnaujinkite būseną iš serverio ir iš naujo pasirinkite veiksmą.');return;}
      if (!r.ok) {setError(r.status===403?'Neturite teisės keisti šio TEST leidimo.':r.status===422?'Patikrinkite intervalą ir leidimo sąlygas.':'Nustatymų išsaugoti nepavyko.');return;}
      const current=parseResponseReadSettings(body);
      if (current.revision<=payload.expected_revision) throw new Error('Serveris nepatvirtino naujos nustatymų versijos.');
      snapshot.current=current;setSettings(current);setDraft(settingsDraft(current));setConflict(false);
      setNotice('Nustatymai išsaugoti. Tai nėra muitinės atsakymo patvirtinimas.');
      if (current.notification?.id!==notificationId.current) {notificationId.current=current.notification?.id||null;setNotification(current.notification);}
    } catch (e) {if (generation.current===own && e.name!=='AbortError') setError(e.message);}
    finally {if (generation.current===own) {saveLatch.current=false;setSaving(false);saveController.current=null;}}
  };

  let validation='';
  if (draft) {try {settingsUpdate(draft);} catch (e) {validation=e.message;}}
  const saveDisabled=!draft?.dirty || !!validation || saving || conflict || !settings;
  const checks=Array.isArray(settings?.recent_checks)?settings.recent_checks:[];
  const cycle=settings?.cycle;
  const nextCycle=cycle?.next_start_at||settings?.next_check_at;
  return <section aria-label="Automatinė TEST atsakymų patikra" style={{marginTop:16,padding:14,border:'1px solid #94a3b8',borderRadius:8,background:'#f8fafc',color:'#17212b'}}>
    <h5>Automatinė TEST atsakymų patikra</h5>
    <p>Tikrinami 50 paskutinių išsiųstų deklaracijų atsakymai. Senesnės laukiančios deklaracijos papildomai tikrinamos eilės principu. Tikrinama paeiliui; intervalas taikomas ciklų pradžiai. Deklaracijos pakartotinai nesiunčiamos.</p>
    {!validId(requestId) ? <p role="status">Nėra šiam klientui serverio parinktos TEST pasirašymo tapatybės.</p> : <>
      {!settings && loading && <p role="status">Gaunami nustatymai…</p>}
      {settings && <>
        <p role="status">Operatoriaus leidimas: {settings.enabled?'įjungtas':'išjungtas'}. Serverio automatika: {settings.runtime_enabled?'įjungta':'išjungta'}.</p>
        {!settings.runtime_enabled && <p>Serveryje automatinis tikrinimas išjungtas; išsaugotas leidimas patikrų nepradeda.</p>}
        <p>Būsena: {responseReadStatusLabel(settings.status)}{settings.reason?` · ${responseReadReasonLabel(settings.reason)}`:''}</p>
        {settings.authorization_expires_at && <p>Leidimas galioja iki {responseReadTime(settings.authorization_expires_at)}.</p>}
        {nextCycle && <p>Kito ciklo pradžia ne anksčiau kaip {responseReadTime(nextCycle)}.</p>}
        {cycle && <div style={{marginTop:10,padding:10,border:'1px solid #cbd5e1',borderRadius:6}}>
          <p>Ciklo būsena: {responseReadCycleStatusLabel(cycle.status)}. {cycle.status==='ACTIVE'?'Dabartinis':'Paskutinis'} ciklas pradėtas {responseReadTime(cycle.started_at)}.</p>
          <p>Naujausių išsiųstų deklaracijų lange: {cycle.primary_count}; iš jų tikrintinų: {cycle.primary_eligible_count}. Papildomai senesnių laukiančių: {cycle.older_count}.</p>
          <p>Ciklo eiga: apdorota {cycle.processed_count} iš {cycle.total_count}; tinklo patikrų {cycle.read_count}; praleista {cycle.skipped_count}. Tinklo patikra nėra deklaracijos priėmimas.</p>
          {cycle.active_submission_id!==null && cycle.status==='ACTIVE' && <p role="status">Šiuo metu tikrinamas vienas dokumentas.</p>}
          {cycle.completed_at && <p>Ciklas baigtas {responseReadTime(cycle.completed_at)}.</p>}
          {cycle.retry_after && <p>Kitas bandymas galimas ne anksčiau kaip {responseReadTime(cycle.retry_after)}.</p>}
        </div>}
        <p>Paskutinis tikras muitinės tinklo patikrinimas: {responseReadTime(settings.last_network_check_at)}.</p>
        <p>Paskutinis bandymas (galėjo nepasiekti muitinės): {responseReadTime(settings.last_attempt_at)}.</p>
        {settings.inflight && <p role="status">Vieno dokumento atsakymo patikra vykdoma.</p>}
        {settings.consecutive_failures>0 && <p>Nesėkmingi bandymai iš eilės: {settings.consecutive_failures}.</p>}
        {settings.latest_read && <p>Paskutinis rezultatas: {responseReadOriginLabel(settings.latest_read.origin)} · {responseReadOutcomeLabel(settings.latest_read.state)} · tikras tinklo patikrinimas: {responseReadTime(settings.latest_read.last_network_check_at)}. Tai savaime nereiškia deklaracijos priėmimo.</p>}
        <details><summary>Paskutinės atsakymų patikros ({checks.length})</summary>
          {checks.length?<ul>{checks.map((check,index)=><Check key={check.read_intent_ref||`${check.submission_id}-${index}`} check={check}/>)}</ul>:<p>Patikrų dar nėra.</p>}
        </details>
      </>}
      {draft && <div style={{marginTop:12}}>
        <label><input type="checkbox" checked={draft.enabled} disabled={saving || conflict} onChange={e=>setDraft(old=>({...old,enabled:e.target.checked,dirty:true}))}/> Įjungti periodinį atsakymų tikrinimą</label>
        <div><label>Intervalas sekundėmis (60–3600) <input type="number" min="60" max="3600" step="1" value={draft.interval} disabled={saving || conflict} onChange={e=>setDraft(old=>({...old,interval:e.target.value,dirty:true}))}/></label></div>
        {validation && <p role="alert">{validation}</p>}
        <button type="button" disabled={saveDisabled} onClick={save}>Išsaugoti nustatymus</button>
      </div>}
      <button type="button" disabled={loading || saving} onClick={()=>refresh.current?.(true)}>Atnaujinti būseną iš serverio</button>
      {conflict && <p role="alert">Konfliktas: prieš kitą keitimą atnaujinkite būseną iš serverio.</p>}
      {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
      {notification && <p role={notification.level==='error'?'alert':'status'}>Pranešimas {responseReadTime(notification.at)}: {notification.message}</p>}
    </>}
  </section>;
}
