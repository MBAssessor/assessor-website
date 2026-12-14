import React, {useEffect,useState} from 'react';
import {api} from '../../api';
import {documentAutomationStatus} from '../../documentAutomationStatus.js';

export default function DocumentAutomationStatus({draftId}:{draftId:number}) {
  const [revision,setRevision]=useState(0),[result,setResult]=useState<any>(null),[error,setError]=useState('');
  useEffect(()=>{
    let alive=true;const controller=new AbortController();setError('');setResult(null);
    Promise.all(['attachment_jobs','goods/descriptions'].map(path=>api(`/api/admin/order_drafts/${draftId}/document_register/${path}`,{signal:controller.signal})))
      .then(([a,d])=>{const value=documentAutomationStatus(a,d,draftId);if(alive)setResult(value);})
      .catch(e=>{if(alive&&e.name!=='AbortError')setError('Apdorojimo būsenos patikrinti nepavyko. Tai nėra įrodymas, kad DI išjungtas.');});
    return()=>{alive=false;controller.abort();};
  },[draftId,revision]);
  const a=result?.attachments,d=result?.descriptions;
  return <section aria-label="Dokumentų automatikos ir DI būsena" className="document-automation-status" style={{padding:12,border:'1px solid #aeb8bf',background:'#f2f4f3',color:'#202a30',marginBottom:14}}>
    <h3>Dokumentų apdorojimas ir du vietiniai DI</h3>
    <button type="button" onClick={()=>setRevision(v=>v+1)}>Atnaujinti apdorojimo būseną</button>
    {error?<p role="status">{error}</p>:!result?<p role="status">Tikrinama apdorojimo eiga…</p>:<>
      <p><strong>Dokumentų atranka (4B): </strong>{!a.enabled?'foninių darbų vykdymas išjungtas':a.pending?`eilėje arba vykdoma ${a.pending} aktualių darbų`:`naujų vykdomų darbų nėra; ${a.needsReview} aktualių rezultatų parengta peržiūrai`}. {a.stale>0?`${a.stale} ankstesnių rezultatų šaltiniai pasikeitę.`:''}</p>
      <p>Priimtų DI atsakymų aktualiuose darbuose: {a.validatedResponses}. {a.policyMissing>0?`${a.policyMissing} išsaugotų DI pasiūlymų kūrimo metu muitinei skirtų dokumentų atranka dar buvo palikta peržiūrai. Dabartinis priedų rinkinys ir jo patikros rezultatas rodomi skiltyje „Priedai ir deklaracijos versija“. `:''}Kopijų peržiūra skirta jų kokybei ir saugai patikrinti. Išsaugotas atsakymas nepatvirtina, kad modelis šiuo metu veikia.</p>
      <p><strong>Prekių aprašymai lietuviškai (DI-B): </strong>{!d.enabled?'foninių darbų vykdymas išjungtas':!d.ready?'vykdymo konfigūracija šiuo metu neparengta':d.pending?`laukiama arba vykdoma ${d.pending} užduočių`:`vykdymo konfigūracija parengta; patvirtintų aktualių aprašymų ${d.confirmed}`}.</p>
      {d.lastInvocation?<p>Paskutinis užregistruotas aprašymo DI kvietimas: {new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',dateStyle:'short',timeStyle:'medium'}).format(new Date(d.lastInvocation.at))}. {d.lastInvocation.current?'Pasiūlymo šaltiniai aktualūs.':'Tai ankstesnio šaltinio rezultatas.'}</p>:<p>Tikras aprašymo DI kvietimas šios bylos pasiūlymuose neužregistruotas.</p>}
      <p>Tuščia darbų eilė nereiškia, kad DI išjungtas. Ši peržiūra modelio nekviečia ir duomenų nekeičia. Šie DI padeda atrinkti dokumentus ir parengti aprašymus; viso EX1 blanko DI patvirtinimo jie neatlieka.</p>
    </>}
  </section>;
}
