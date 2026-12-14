import React,{useEffect,useRef,useState} from 'react';
import {apiPost} from './api';
import {displayedPayload,noticeOwner,validateNoticeBatch} from './startupNoticeProtocol';
import './InstructionStartupNotices.css';

export default function InstructionStartupNotices({me}){
 const owner=noticeOwner(me),canUse=['admin','manager'].includes(me.role_name);
 const [batch,setBatch]=useState(null),[recorded,setRecorded]=useState(false),[error,setError]=useState(''),[retry,setRetry]=useState(0),[closed,setClosed]=useState(false);
 const delivery=useRef(crypto.randomUUID()),latest=useRef(owner);latest.current=owner;
 useEffect(()=>{
  if(!canUse||!owner)return;
  let active=true,started=false;
  async function start(){
   if(document.visibilityState!=='visible'||started)return;started=true;setError('');
   try{const value=await apiPost('/api/instruction-notices/claim',{delivery_id:delivery.current,expected_actor_id:me.id,expected_client_id:me.client_id});if(active&&latest.current===owner)setBatch(validateNoticeBatch(value,me,delivery.current))}
   catch{if(active&&latest.current===owner)setError('Naujienų patikra laikinai nepavyko. Darbą galite tęsti.');}
  }
  start();document.addEventListener('visibilitychange',start);
  return()=>{active=false;document.removeEventListener('visibilitychange',start)};
 },[owner,canUse,me.id,me.client_id,retry]);
 useEffect(()=>{
  if(!batch?.items.length||recorded||closed)return;
  let active=true,started=false,frame1,frame2;
  async function mark(){
   if(document.visibilityState!=='visible'||started)return;started=true;
   try{const result=await apiPost('/api/instruction-notices/displayed',displayedPayload(batch,me));if(!result?.displayed||result.actor_id!==me.id||result.client_id!==me.client_id)throw new Error();if(active&&latest.current===owner){setRecorded(true);setError('')}}
   catch{if(active&&latest.current===owner)setError('Naujienos parodytos, bet parodymo žymos išsaugoti nepavyko. Bandykite dar kartą.');}
  }
  function afterVisible(){if(document.visibilityState==='visible')frame1=requestAnimationFrame(()=>{frame2=requestAnimationFrame(mark)})}
  afterVisible();document.addEventListener('visibilitychange',afterVisible);
  return()=>{active=false;cancelAnimationFrame(frame1);cancelAnimationFrame(frame2);document.removeEventListener('visibilitychange',afterVisible)};
 },[batch,recorded,closed,owner,me.id,me.client_id,retry]);
 if(!canUse||closed||!batch?.items.length&&!error)return null;
 return <section className="instruction-startup-notices" role="region" aria-label="Muitinės taisyklių naujienos" aria-live="polite" data-workspace-managed="true">
  <div className="instruction-notice-heading"><strong>Naujienos darbuotojui</strong>{batch?.items.length>0&&<button type="button" disabled={!recorded} onClick={()=>setClosed(true)}>Supratau</button>}</div>
  {batch?.items.map(n=><article key={n.id}><strong>{n.title}</strong><p>{n.message}</p>{n.review_state==='pending_review'&&<p>Pokytį dar reikia įvertinti. Veikiančios pildymo taisyklės automatiškai nepakeistos.</p>}{n.source_url&&<a href={n.source_url} target="_blank" rel="noreferrer">Oficialus šaltinis</a>}</article>)}
  {error&&<p role="alert">{error} <button type="button" onClick={()=>setRetry(v=>v+1)}>Bandyti dar kartą</button></p>}
 </section>;
}
