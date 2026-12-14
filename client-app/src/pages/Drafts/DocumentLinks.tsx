import React, {useEffect, useRef, useState} from 'react';
import {api} from '../../api';
import {useAuth} from '../../auth';
import {useWorkWindowGuard} from '../../WorkWindowContext';
import {checkedLinks,linkRequest,linkPending,linkFailure,linkReceiptMatches,linkEvidenceBinding} from '../../documentLinks';

// Memory only; never authentication storage. A remount keeps the same pending UUID.
const pendingByActor = new Map<string,any>();
const formByActor = new Map<string,any>();
const empty = () => ({packing:'',invoice:'',reason:'',reviewed:false,reviewedBinding:null,bridge:'',vet:'',citations:{}});
const box = {background:'var(--wa-field-bg, #ffffff)',color:'var(--wa-field-text, #17232d)',border:'1px solid #9aa8b1',padding:6};
const button = {...box,background:'var(--wa-button-bg, #f4f4f4)',color:'var(--wa-button-text, #192b36)',cursor:'pointer'};
const kindLabels:Record<string,string>={packing_list:'Pakavimo lapas',cmr:'CMR',veterinary_certificate:'Veterinarinis sertifikatas',origin_certificate:'Kilmės sertifikatas',quality_certificate:'Kokybės sertifikatas'};
export default function DocumentLinks({draftId,contextVersion,onChanged,onSnapshot}: {draftId:number;contextVersion:string;onChanged:()=>void;onSnapshot?:(value:any)=>void}) {
  const {me}=useAuth(),actorKey=me?.id?`${me.client_id??'staff'}:${me.id}:${draftId}`:'';
  const scope=`${actorKey}:${contextVersion}`,active=useRef(scope),generation=useRef(0),controller=useRef<AbortController|null>(null);
  const [formState,setFormState]=useState<any>(()=>({key:actorKey,value:formByActor.get(actorKey)||empty()}));
  const form=formState.key===actorKey?formState.value:formByActor.get(actorKey)||empty();
  const [response,setResponse]=useState<any>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const [,renderPending]=useState(0),pending=pendingByActor.get(actorKey),value=response?.scope===scope?response.value:null;
  const url=`/api/admin/order_drafts/${draftId}/document_register/links`;
  const supporting=value?.supporting_documents?.find((row:any)=>row.logical_id===form.packing);
  const chained=['origin_certificate','veterinary_certificate'].includes(supporting?.document_kind);
  const vetId=supporting?.document_kind==='veterinary_certificate'?form.packing:form.vet;
  const roles=supporting?(chained?[['bridge_invoice',form.bridge,'CMR citata su INV numeriu'],['bridge_vet',form.bridge,'CMR citata su veterinarinio sertifikato numeriu'],
    ['subject_vet',form.packing,'Pasirinkto dokumento citata su tuo pačiu sertifikato numeriu'],
    ...(supporting.document_kind==='origin_certificate'?[['veterinary_identity',vetId,'Veterinarinio sertifikato tapatybės citata']]:[])]:[['subject_invoice',form.packing,'Tiesioginė citata su Invoice ir INV numeriu']]):[];
  const reviewEvidence=supporting?{basis:chained?'reviewed_chain':'direct',bridge_logical_id:chained?form.bridge:null,veterinary_logical_id:chained?vetId:null,
    citations:roles.map(([role,identity])=>({role,logical_document_id:identity,page:Number(form.citations?.[role]?.page||0),quote:form.citations?.[role]?.quote||''}))}:undefined;
  const reviewBinding=linkEvidenceBinding(value,form.packing,form.invoice,reviewEvidence);
  if(active.current!==scope){active.current=scope;generation.current++;controller.current?.abort();}
  function edit(changes:any){const next={...form,...changes};formByActor.set(actorKey,next);setFormState({key:actorKey,value:next});}
  async function load(){
    if(!actorKey||pendingByActor.has(actorKey)||busy)return;
    const token=++generation.current,context=scope;controller.current?.abort();const abort=new AbortController();controller.current=abort;setBusy(true);
    try{const data=checkedLinks(await api(url,{signal:abort.signal}),draftId);
      if(token===generation.current&&!abort.signal.aborted){setResponse({scope:context,value:data});onSnapshot?.(data);setError('');}}
    catch{if(token===generation.current&&!abort.signal.aborted)setError('Dokumentų ryšių peržiūra nepasiekiama. Įvestis ir ankstesni sprendimai išsaugoti.');}
    finally{if(token===generation.current)setBusy(false);}
  }
  useEffect(()=>{setBusy(false);setError('');setNotice('');setResponse(null);if(!pendingByActor.has(actorKey))void load();
    return()=>{generation.current++;controller.current?.abort();const operation=pendingByActor.get(actorKey);if(operation)operation.uncertain=true;};},[scope]);
  useEffect(()=>{const warn=(event:BeforeUnloadEvent)=>{if(actorKey&&(pendingByActor.has(actorKey)||formByActor.get(actorKey)?.reason)){event.preventDefault();event.returnValue='';}};
    window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn);},[actorKey]);
  async function write(action:'confirm'|'revoke'='confirm'){
    if(busy||!actorKey)return;
    const previous=pendingByActor.get(actorKey);let operation=previous;
    try{if(!operation)operation=linkPending(linkRequest({value,action,packingId:form.packing,invoiceId:form.invoice,reason:form.reason,reviewed:form.reviewed,reviewedBinding:form.reviewedBinding,requestId:crypto.randomUUID(),reviewEvidence}));}
    catch(cause:any){setError(cause.message);return;}
    pendingByActor.set(actorKey,operation);renderPending(n=>n+1);setBusy(true);setError('');
    const token=++generation.current,context=scope;controller.current?.abort();const abort=new AbortController();controller.current=abort;
    try{const data=checkedLinks(await api(url,{method:'POST',signal:abort.signal,headers:{'X-Document-Register-Action':'document_links'},body:operation.body}),draftId);
      if(!linkReceiptMatches(data,operation))throw new Error('receipt mismatch');
      pendingByActor.delete(actorKey);formByActor.set(actorKey,empty());
      if(token===generation.current&&!abort.signal.aborted){setResponse({scope:context,value:data});onSnapshot?.(data);setFormState({key:actorKey,value:empty()});
        setNotice('Sprendimas išsaugotas istorijoje. Prekių laukai ir jų įvestis nepakeisti.');onChanged();}}
    catch(cause:any){const retained=linkFailure(operation,cause);if(retained)pendingByActor.set(actorKey,retained);else pendingByActor.delete(actorKey);
      if(token===generation.current&&!abort.signal.aborted){if(!retained)setResponse(null);setError(retained
        ?'Išsaugojimo baigtis nežinoma. Kartokite tik tą patį prašymą; naujas sprendimas užblokuotas.'
        :'Sprendimas nepriimtas: duomenys pasikeitė arba veiksmas neleidžiamas. Įvestis išsaugota; atnaujinkite peržiūrą.');}}
    finally{if(token===generation.current)setBusy(false);renderPending(n=>n+1);}
  }
  const dirty=!!(form.packing||form.invoice||form.reason||form.reviewed);
  useWorkWindowGuard({dirty,pending:!!pending,busy:busy&&!!pending,label:'Dokumento ryšys su sąskaita'});
  const disabled=busy||!!pending||!value?.source_current;
  const reviewed=!!value&&form.reviewed&&form.reviewedBinding===reviewBinding;
  const selected=value?.links.find((link:any)=>link.packing_logical_id===form.packing&&link.invoice_logical_id===form.invoice&&link.state==='current');
  const label=(doc:any)=>`${doc.document_number||'Numeris nežinomas'}${doc.document_kind==='invoice'?` · ${doc.issue_date||'Data nežinoma'} · ${doc.issuer||'Išdavėjas nežinomas'}`:''} · ${doc.page_start===doc.page_end?doc.page_start:doc.page_start+'–'+doc.page_end} psl.`;
  return <section aria-label="Dokumento susiejimas su sąskaita" style={{background:'#fff',color:'#202a30',border:'1px solid #9aa8b1',padding:12,margin:'12px 0'}}>
    <h4>Peržiūrėtas dokumentas → sąskaita INV</h4>
    <p>Patvirtinkite dokumentų ryšį pagal originalus. Tai nepriskiria palečių prekėms, nekeičia svorių ir neatlieka „Apply“.</p>
    {error?<p role="alert" style={{color:'#991b1b'}}>{error}</p>:null}{notice?<p role="status">{notice}</p>:null}
    <button type="button" style={button} disabled={busy||!!pending} onClick={()=>void load()}>Atnaujinti ryšių peržiūrą</button>
    {pending?<button type="button" style={{...button,marginLeft:8}} disabled={busy} onClick={()=>void write()}>Pakartoti tą patį išsaugojimą</button>:null}
    {value&&!value.source_current?<p role="alert">Pirmiausia peržiūrėkite ir patvirtinkite aktualų dokumentų registrą. Istorija išlieka.</p>:null}
    <div style={{display:'flex',gap:12,flexWrap:'wrap',marginTop:10}}>
      <label>Dokumentas<select aria-label="Pakavimo lapas arba pagrindžiantis dokumentas" style={{...box,display:'block',minWidth:260}} disabled={disabled} value={form.packing} onChange={e=>edit({packing:e.target.value,reviewed:false,bridge:'',vet:'',citations:{}})}><option value="">Pasirinkite dokumentą</option>{[...(value?.packing_documents||[]),...(value?.supporting_documents||[])].map((doc:any)=><option key={doc.logical_id} value={doc.logical_id}>{kindLabels[doc.document_kind]||'Dokumentas'} · {label(doc)}</option>)}</select></label>
      <label>Sąskaita INV<select aria-label="Sąskaita INV" style={{...box,display:'block',minWidth:260}} disabled={disabled} value={form.invoice} onChange={e=>edit({invoice:e.target.value,reviewed:false})}><option value="">Pasirinkite dokumentą</option>{value?.invoices.map((doc:any)=><option key={doc.logical_id} value={doc.logical_id}>{label(doc)}</option>)}</select></label>
    </div>
    {supporting?<fieldset disabled={disabled} style={{marginTop:10}}><legend>Operatoriaus įrodymai pagal originalus</legend>
      <p>{chained?'Patvirtinate konkrečią peržiūrėtą CMR ir veterinarinio sertifikato grandinę į pasirinktą INV. Automatinio tranzityvaus ryšio nėra.':'Patvirtinate tiesiogiai originale parašytą INV nuorodą. Tai operatoriaus sprendimas, ne automatinio OCR tapatybės patvirtinimas.'} Numeris, data ir išdavėjas pasirenkami iš visos patvirtintos INV tapatybės; originalų rekvizitai nekeičiami.</p>
      <p>Įrašykite tikslią vienareikšmę citatą iš aktualaus nuskaityto puslapio teksto ir sutikrinkite ją originale. Klaidingai atpažintos citatos čia netaisomos; neaiškus ar prieštaringas ryšys nepriimamas.</p>
      {chained?<><label>Grandinės CMR <select value={form.bridge||''} onChange={e=>edit({bridge:e.target.value,reviewed:false})}><option value="">Pasirinkite peržiūrėtą CMR</option>{value.supporting_documents.filter((row:any)=>row.document_kind==='cmr').map((row:any)=><option key={row.logical_id} value={row.logical_id}>{label(row)}</option>)}</select></label>
      {supporting.document_kind==='origin_certificate'?<label> Veterinarinis sertifikatas <select value={form.vet||''} onChange={e=>edit({vet:e.target.value,reviewed:false})}><option value="">Pasirinkite tą patį sertifikatą</option>{value.supporting_documents.filter((row:any)=>row.document_kind==='veterinary_certificate').map((row:any)=><option key={row.logical_id} value={row.logical_id}>{label(row)}</option>)}</select></label>:null}</>:null}
      {roles.map(([role,identity,title])=><div key={role} style={{marginTop:8}}><label>{title} · {value.supporting_documents.find((row:any)=>row.logical_id===identity)?.document_number||'Pasirinkite dokumentą'}<input aria-label={`${title} puslapis`} type="number" min={1} max={20} value={form.citations?.[role]?.page||''} onChange={e=>edit({reviewed:false,citations:{...form.citations,[role]:{...form.citations?.[role],page:e.target.value}}})}/><textarea aria-label={title} maxLength={300} rows={2} style={{...box,display:'block',width:'100%',boxSizing:'border-box'}} value={form.citations?.[role]?.quote||''} onChange={e=>edit({reviewed:false,citations:{...form.citations,[role]:{...form.citations?.[role],quote:e.target.value}}})}/></label></div>)}
    </fieldset>:null}
    <label style={{display:'block',marginTop:10}}>Sprendimo paaiškinimas<textarea aria-label="Sprendimo paaiškinimas" style={{...box,display:'block',width:'100%',boxSizing:'border-box'}} maxLength={1000} rows={2} disabled={busy||!!pending} value={form.reason} onChange={e=>edit({reason:e.target.value})}/></label>
    <label style={{display:'block',margin:'10px 0'}}><input type="checkbox" disabled={disabled} checked={reviewed} onChange={e=>edit({reviewed:e.target.checked,reviewedBinding:e.target.checked?reviewBinding:null})}/> Peržiūrėjau visus pasirinktus originalus, tikslias citatas ir visą INV tapatybę; patvirtinu šį dokumentų ryšį.</label>
    <button type="button" style={button} disabled={disabled||!reviewed||form.reason.trim().length<3||!form.packing||!form.invoice} onClick={()=>void write('confirm')}>Patvirtinti ir išsaugoti ryšį</button>
    <button type="button" style={{...button,marginLeft:8}} disabled={disabled||!selected||!reviewed||form.reason.trim().length<3} onClick={()=>void write('revoke')}>Atšaukti pasirinktą ryšį</button>
    {value?<><p>Sprendimų versija: {value.revision}. {value.links.filter((link:any)=>link.state==='current').length} aktualių ryšių.</p>
      {value.links.some((link:any)=>link.state==='stale')?<p role="status">Yra pasenusių ryšių. Naujiems originalams ar registro versijai reikia naujo patvirtinimo.</p>:null}
      <details><summary>Sprendimų istorija ({value.history.length})</summary><div style={{overflowX:'auto'}}><table style={{borderCollapse:'collapse',width:'100%',minWidth:900,tableLayout:'auto'}}><thead><tr>{['Versija','Veiksmas','Pakavimo lapas','INV','Darbuotojas','Laikas','Paaiškinimas'].map(text=><th key={text} style={{...box,textAlign:'left',whiteSpace:'nowrap'}}>{text}</th>)}</tr></thead><tbody>{value.history.map((entry:any)=><tr key={entry.revision}>
        <td style={box}>{entry.revision}</td><td style={box}>{entry.action==='confirm'?'Patvirtinta':'Atšaukta'}{entry.review_basis?<div>Operatoriaus peržiūra · {entry.review_basis==='direct'?'tiesioginė nuoroda':'peržiūrėta grandinė'} · ne automatinis OCR patvirtinimas</div>:null}</td><td style={box}>{[...value.packing_documents,...(value.supporting_documents||[])].find((d:any)=>d.logical_id===entry.packing_logical_id)?.document_number||'Istorinis dokumentas'}</td><td style={box}>{value.invoices.find((d:any)=>d.logical_id===entry.invoice_logical_id)?.document_number||'Istorinė sąskaita'}</td><td style={box}>{entry.actor_id}</td><td style={{...box,whiteSpace:'nowrap'}}>{new Date(entry.recorded_at).toLocaleString('lt-LT')}</td><td style={{...box,whiteSpace:'pre-wrap'}}>{entry.reason}{entry.review_evidence?<details><summary>Peržiūrėti originalų įrodymai</summary>{entry.review_evidence.citations.map((citation:any,index:number)=><p key={index}>Originalas #{citation.document_id}, {citation.page} psl. · {citation.source_sha256}<br/><q>{citation.quote}</q></p>)}</details>:null}</td>
      </tr>)}</tbody></table></div></details></>:null}
  </section>;
}
