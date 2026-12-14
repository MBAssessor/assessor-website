import React,{useEffect,useState} from 'react';
import {api} from './api';
import {readingReceipt} from './emJournalContract.mjs';

export default function MessageReading({session,rid,sid,message,reading,onChanged,onReload}) {
  const [busy,setBusy]=useState(false),[problem,setProblem]=useState('');
  const [life]=useState(()=>({active:true}));
  useEffect(()=>{life.active=true;return()=>{life.active=false;};},[life]);
  async function change(){
    if(busy||problem)return;
    const wanted=!reading.is_read;setBusy(true);
    try{
      const response=await api('/api/v1/admin/em_journal/'+rid+'/submissions/'+sid+'/messages/'+message.id+'/reading',{
        method:'PUT',body:JSON.stringify({expected_client_id:session.client_id,expected_actor_user_id:session.id,
          expected_revision:reading.revision,expected_sha256:message.sha256,is_read:wanted})});
      const confirmed=readingReceipt(response,session,rid,sid,message,reading.revision,wanted);
      if(life.active)onChanged(confirmed);
    }catch(e){if(life.active)setProblem(e.status===409?'Žyma jau pasikeitė kitame lange.':'Žymos išsaugojimo rezultatas nepatvirtintas.');}
    finally{if(life.active)setBusy(false);}
  }
  return <div className="em-reading-action">
    <span className={'em-reading '+(reading.is_read?'is-read':'is-unread')}>{reading.is_read?'Skaityta':'Neskaityta'} · tik jums</span>
    <button type="button" disabled={busy||!!problem||!/^[a-f0-9]{64}$/.test(message.sha256||'')} onClick={change}>
      {busy?'Išsaugoma…':reading.is_read?'Pažymėti neskaitytu':'Pažymėti skaitytu'}</button>
    {problem&&<><p role="alert">{problem} Įkelkite išsaugotas žymas prieš kitą pakeitimą.</p>
      <button type="button" onClick={onReload}>Įkelti išsaugotas žymas</button></>}
  </div>;
}
