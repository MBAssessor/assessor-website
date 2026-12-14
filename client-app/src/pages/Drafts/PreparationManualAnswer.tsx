import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { preparationGet, preparationPost } from '../../api/orderDrafts';
import { buildManualRequest, findManualAcknowledgement, retainManualPending } from '../../manualClarification';

export default function PreparationManualAnswer({ draftId, item, ledger, labels, disabled, pendingRequests, onSaved }: any) {
  const key = `${draftId}:${item.id}`;
  const active = useRef(key); active.current = key;
  const [values,setValues] = useState<Record<string,string>>({});
  const [basis,setBasis] = useState(''); const [reason,setReason] = useState('');
  const [consent,setConsent] = useState(false); const [busy,setBusy] = useState(false);
  const [pending,setPending] = useState<any>(pendingRequests.current.get(key)?.request ?? null);
  const [message,setMessage] = useState('');
  const context = `${key}:${ledger.revision}:${ledger.source_fingerprint}`;
  useEffect(() => { setValues({}); setBasis(''); setReason(''); setConsent(false); }, [context]);
  useEffect(() => () => { active.current = ''; }, []);
  const scope = {draftId, questionId:item.id, fields:item.fields};
  const allowed = ['question_prepared','answer_rejected'].includes(item.effective_status);
  function changed() { setConsent(false); setMessage(''); }
  function acknowledge(response: any, request: any) {
    const ack = findManualAcknowledgement(response,request,scope);
    if (!ack) throw Error('manual_answer_not_acknowledged');
    pendingRequests.current.delete(key); setPending(null);
    setMessage('Rankinio papildymo įrašas patvirtintas istorijoje. Jo aktualumas ir atsakymo peržiūra vertinami atskirai.');
  }
  async function submit(request: any) {
    const previouslyUncertain = pendingRequests.current.get(key)?.uncertain === true;
    // Preserve uncertainty immediately, including an unmount before the reply.
    pendingRequests.current.set(key,{request,uncertain:true}); setPending(request); setBusy(true); setMessage('');
    try {
      const response = await preparationPost(draftId,`clarifications/${item.id}/manual_answer`,request);
      if (active.current !== key) return;
      acknowledge(response,request); await onSaved();
    } catch (error) {
      if (active.current !== key) return;
      if (retainManualPending(error,previouslyUncertain)) {
        pendingRequests.current.set(key,{request,uncertain:true});
        setMessage('Įrašymo baigtis nepatvirtinta. Patikrinkite istoriją arba pakartokite tą patį papildymą.');
      } else {
        pendingRequests.current.delete(key); setPending(null); setConsent(false);
        await onSaved();
        setMessage('Papildymas atmestas: duomenys netinkami arba pasikeitė klausimo būsena. Peržiūrėkite atnaujintą klausimą ir patvirtinkite papildymą iš naujo.');
      }
    } finally { if (active.current === key) setBusy(false); }
  }
  async function inspect() {
    setBusy(true);
    try {
      const response = await preparationGet(draftId,'clarifications');
      if (active.current !== key) return;
      acknowledge(response,pending); await onSaved();
    } catch { if (active.current === key) setMessage('Tikslaus įrašo istorijoje patvirtinti nepavyko. Ankstesnis prašymas išsaugotas pakartojimui.'); }
    finally { if (active.current === key) setBusy(false); }
  }
  let request: any = null;
  try { request = buildManualRequest('00000000-0000-0000-0000-000000000000',ledger.revision,ledger.source_fingerprint,
    item.fields,values,basis,reason,consent); } catch { /* Incomplete manual form stays disabled. */ }
  const locked = disabled || busy || Boolean(pending);
  useWorkWindowGuard({dirty: Object.values(values).some(value => !!value.trim()) || !!basis.trim() || !!reason.trim() || consent, pending: !!pending, busy: busy && !!pending, label: 'Rankinis papildymas'});
  return <section aria-label="Rankinis žinomos informacijos papildymas">
    {item.answer?.binding === 'manual_operator_attestation' ? <p><strong>Operatoriaus rankinis papildymas.</strong> Informacijos pagrindas: {item.answer.request?.knowledge_basis}.
      Tai operatoriaus pateikta informacija, jos kilmė nėra kliento laiškas ar automatinis registro patvirtinimas.</p> : null}
    {pending ? <div role="status"><p>Ankstesnio rankinio papildymo baigtis dar nepatvirtinta.</p>
      <button type="button" disabled={disabled || busy} onClick={inspect}>Patikrinti rankinio papildymo istoriją</button>
      <button type="button" disabled={disabled || busy} onClick={() => submit(pending)}>Pakartoti tą patį rankinį papildymą</button></div> : null}
    {allowed ? <details><summary>Trūkstamą informaciją žinau — papildyti rankiniu būdu</summary>
      <p>Užpildykite visus šio klausimo laukus, nurodykite, iš kur žinote informaciją, ir patvirtinkite papildymą. Po įrašymo reikės atskiros atsakymo peržiūros ir reikšmių pasirinkimo.</p>
      <fieldset disabled={locked}><legend>Operatoriaus žinoma informacija</legend>
        {item.fields.map((field: string) => <label key={field} style={{display:'block'}}>{labels[field] || field}
          <input maxLength={1000} value={values[field] ?? ''} onChange={e => {changed();setValues(previous => ({...previous,[field]:e.target.value}));}} /></label>)}
        <label style={{display:'block'}}>Iš kur žinote informaciją?<input value={basis} maxLength={1000} onChange={e => {changed();setBasis(e.target.value);}} /></label>
        <label style={{display:'block'}}>Papildymo pagrindimas<input value={reason} maxLength={1000} onChange={e => {changed();setReason(e.target.value);}} /></label>
        <label style={{display:'block'}}><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} /> Patvirtinu, kad pateikiau man žinomą informaciją ir nurodžiau jos pagrindą.</label>
        <button type="button" disabled={!request} onClick={() => submit({...request,request_id:crypto.randomUUID()})}>Įrašyti rankinį papildymą peržiūrai</button>
      </fieldset>
      <p>Papildymas nekeičia deklaracijos automatiškai. Nustatytos klaidos, prieštaravimai ir nepatvirtinti išoriniai faktai tikrinami toliau; siuntimas muitinei nevykdomas.</p>
    </details> : null}
    {message ? <p role="status">{message}</p> : null}
  </section>;
}
