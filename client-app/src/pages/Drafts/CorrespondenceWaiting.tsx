import React,{useEffect,useRef,useState} from 'react';
import {api} from '../../api';
const labels:Record<string,string>={waiting_for_reply:'Laukiama užsakovo atsakymo',
 reply_received_needs_review:'Atsakymas gautas — reikia patikrinti informaciją',resolved:'Klausimas išspręstas',
 reply_order_conflict:'Atsakymo užsakymo ryšį reikia patikrinti',source_check_incomplete:'Nepavyko patikrinti visų atsakymo šaltinių',
 reminder_blocked_missing_duty_contacts:'Priminimo terminas suėjo — budintys adresai TODO',
 reminder_requires_approval:'Priminimo terminas suėjo — reikia siuntimo leidimo',
 reminder_already_sent_needs_operator:'Priminimas jau siųstas — toliau sprendžia operatorius',
 reminder_due:'Priminimo terminas suėjo — laukia automatinio vykdytojo',
 reply_mailbox_check_required:'Priminimas sustabdytas — reikia sėkmingos aktualios atsakymų pašto patikros',
 reminder_due_dispatch_not_connected:'Priminimo būseną reikia atnaujinti'};
export default function CorrespondenceWaiting({draftId}:{draftId:number}){
 const [value,setValue]=useState<any>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const seq=useRef(0);
 useEffect(()=>{let alive=true;const load=async()=>{const token=++seq.current;setBusy(true);
  try{const next=await api(`/api/admin/order_drafts/${draftId}/document_register/correspondence`);
   if(!alive||token!==seq.current)return;
   if(next?.scope!=='preparation_correspondence_waiting'||next?.poll_seconds!==300||!Array.isArray(next.items)||next.can_send!==false)throw new Error('invalid');
   setValue(next);setError('');
  }catch{if(alive&&token===seq.current)setError('Atsakymų patikra nepasiekiama. Tai nereiškia, kad atsakymo negavome.');}
  finally{if(alive&&token===seq.current)setBusy(false);}};
  setValue(null);void load();const timer=setInterval(()=>void load(),300000);
  return()=>{alive=false;seq.current++;clearInterval(timer);};},[draftId]);
 return <section aria-label="Užsakovo atsakymo laukimas" style={{border:'1px solid #94a3b8',background:'#f2f5f7',color:'#202a30',padding:12,marginTop:14}}>
  <h3>Užsakovo atsakymo laukimas</h3>
  <p>Patikrų intervalas — 5 minutės. Priminimo terminas — 1 valanda nuo užklausos išsiuntimo. Gautas atsakymas pirmiausia peržiūrimas; deklaracijos duomenys juo neperrašomi.</p>
  {error?<p role="alert">{error}</p>:null}
  {busy&&!value?<p role="status">Tikrinama…</p>:null}
  {value?<><p>Foninis monitoringas: {value.monitor_enabled?'įjungtas':'neįjungtas'} · Paskutinė šios kortelės patikra: {new Date(value.checked_at).toLocaleString('lt-LT')} · Budintys kliento adresai: {value.duty_contacts_status==='configured'?'nustatyti':'TODO'}</p>
   <p>Automatinis dokumentų patikslinimo užklausų siuntimas: {value.automatic_questions_enabled===true?'įjungtas':'išjungtas'}.</p>
   <p>Vienas automatinis priminimas po valandos: {value.automatic_reminders_enabled===true?'įjungtas':'išjungtas'}. Jei budintys adresai nežinomi, priminimas nesiunčiamas.</p>
   {value.deliveries?.complete===false?<p role="alert">Siuntimo įrašų sąrašas nepilnas — reikia operatoriaus patikros.</p>:null}
   {Array.isArray(value.deliveries?.items)?value.deliveries.items.filter((item:any)=>item.state==='attempted_unknown').map((item:any)=><p role="alert" key={item.question_id}>Užklausos siuntimo baigtis nepatvirtinta. Automatiškai nekartosime, kad nesusidarytų dublikatas. Reikia operatoriaus patikros.</p>):null}
   {value.source_coverage_complete===false?<p role="alert">Šaltinių patikra nepilna. Tai nėra patvirtinimas, kad atsakymo negavome.</p>:null}
   {!value.items.length?<p>Šiai bylai dar nėra užregistruotos išsiųstos užklausos.</p>:value.items.map((item:any)=><div key={item.question_id} style={{borderTop:'1px solid #cbd5e1',paddingTop:8,marginTop:8}}>
    <strong>{labels[item.status]||'Būseną reikia peržiūrėti'}</strong>
    <p>Išsiųsta: {new Date(item.sent_at).toLocaleString('lt-LT')} · Priminimo terminas: {new Date(item.reminder_due_at).toLocaleString('lt-LT')}</p>
    {item.reply_inbound_message_id?<p>Gautas laiškas Nr. {item.reply_inbound_message_id}. Priminimas pristabdytas iki atsakymo peržiūros.</p>:null}
   </div>)}</>:null}
 </section>;
}
