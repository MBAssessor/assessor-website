import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../auth';
import { preparationGet, preparationPost } from '../../api/orderDrafts';
import { definiteApplyRejection } from '../../descriptionApply.js';
import { buildCompletionRequest, completionBlockers, validCompletionAck, validCompletionState } from '../../formReviewCompletion.js';

type Props = { draftId: number; preflight: any; disabled: boolean; pendingRequests: Map<string, any>; onCompleted: () => Promise<void> };
export default function PreparationFormReviewCompletion({ draftId, preflight, disabled, pendingRequests, onCompleted }: Props) {
  const { me, loading: authLoading } = useAuth();
  disabled = disabled || authLoading || !me?.is_active || !['admin', 'manager'].includes(me?.role_name);
  const key = `form-review:${me?.client_id}:${me?.id}:${draftId}:${preflight.record_id}`;
  const identity = `${key}:${preflight.dataset_id}:${preflight.fingerprint}`;
  const serial = useRef(0), live = useRef<string | null>(identity);
  live.current = disabled ? null : identity;
  const [state, setState] = useState<any>(null), [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<any>(() => pendingRequests.get(key) || null);
  const [reason, setReason] = useState(''), [reviewed, setReviewed] = useState(false);
  const [error, setError] = useState(''), [notice, setNotice] = useState('');
  useEffect(() => {
    ++serial.current; setState(null); setBusy(false); setPending(pendingRequests.get(key) || null);
    setReason(''); setReviewed(false); setError(''); setNotice('');
    return () => { ++serial.current; };
  }, [identity, disabled, pendingRequests]);
  const current = (ticket: number) => ticket === serial.current && live.current === identity;
  const path = `saved_forms/${preflight.record_id}/form_review_completion`;
  async function load() {
    if (disabled || busy) return;
    const ticket = ++serial.current; setBusy(true); setError(''); setState(null); setReviewed(false);
    try {
      const value = await preparationGet(draftId, path);
      if (!current(ticket)) return;
      if (!validCompletionState(value, draftId, preflight) || value.client_id !== me.client_id) throw new Error('invalid_review_state');
      setState(value);
    } catch { if (current(ticket)) setError('Peržiūros būklės patikrinti nepavyko. Atnaujinkite išsaugotos formos patikrą.'); }
    finally { if (current(ticket)) setBusy(false); }
  }
  async function complete(retry?: any) {
    if (disabled || busy || (!retry && pending) || (retry && retry !== pending)) return;
    let intent: any;
    try {
      intent = retry || { draftId, recordId: preflight.record_id, actorId: me.id, clientId: me.client_id,
        payload: buildCompletionRequest(crypto.randomUUID(), state, draftId, preflight, reviewed, reason) };
      if (intent.draftId !== draftId || intent.recordId !== preflight.record_id) return;
    } catch { setError('Pirmiausia patikrinkite dabartinę būklę, peržiūrėkite formą ir įrašykite pagrindimą.'); return; }
    const ticket = ++serial.current; setBusy(true); setError(''); setNotice('');
    pendingRequests.set(key, intent); setPending(intent);
    try {
      const value = await preparationPost(draftId, path, intent.payload);
      if (!current(ticket)) return;
      if (!validCompletionAck(value, intent)) throw new Error('uncertain_review_ack');
      pendingRequests.delete(key); setPending(null); setState(null); setReviewed(false); setReason('');
      setNotice(`Peržiūros kvitas įrašytas. Sukurta juodraščio versija ${value.receipt.result_version_no}. Galutinis parengimas nepatvirtintas.`);
      try { await onCompleted(); }
      catch { setError('Kvitas įrašytas. Naujos versijos patikrą atnaujinkite dar kartą.'); }
    } catch (caught) {
      if (!current(ticket)) return;
      if (!retry && definiteApplyRejection(caught)) {
        pendingRequests.delete(key); setPending(null); setState(null); setReviewed(false);
        setError('Užbaigimas atmestas. Ištaisykite kliūtis ir iš naujo patikrinkite išsaugotą formą.');
      } else setError('Užbaigimo baigtis neaiški. Kartokite tą patį prašymą; naujas užbaigimas blokuojamas.');
    } finally { if (current(ticket)) setBusy(false); }
  }
  const locked = disabled || busy || !!pending;
  useWorkWindowGuard({dirty: !!reason.trim() || reviewed, pending: !!pending, busy: busy && !!pending, label: 'Formos peržiūros užbaigimas'});
  return <section aria-label="Formos peržiūros užbaigimas">
    <h5>Formos peržiūros užbaigimas</h5>
    <p>Žinomus duomenis papildykite atvėrę deklaraciją ir pasirinkę „Tęsti pildymą“. Išsaugokite pakeitimus ir atnaujinkite patikrą.</p>
    <p>Užbaigimas įrašo pagrindimą ir sukuria naują juodraščio versiją. Klaidos, neatitikimai ir neatsakyti ar pasenę klausimai jo neleidžia.</p>
    <button type="button" disabled={disabled || busy} onClick={load}>Patikrinti, ar galima užbaigti formos peržiūrą</button>
    {error ? <p role="alert">{error}</p> : null}{notice ? <p role="status">{notice}</p> : null}
    {pending ? <div role="status"><p>Ankstesnio prašymo baigtis neaiški.</p>
      <button type="button" disabled={disabled || busy} onClick={() => complete(pending)}>Pakartoti tą patį peržiūros užbaigimo prašymą</button></div> : null}
    {state ? <>
      {!state.enabled ? <p>Šioje aplinkoje peržiūros užbaigimo veiksmas išjungtas.</p> : null}
      {state.blockers.length ? <ul>{state.blockers.map((b: string) => <li key={b}>{completionBlockers[b]}</li>)}</ul> : null}
      {state.form_review_completed ? <p>Šios išsaugotos versijos formos peržiūra užbaigta.</p> : null}
      <fieldset disabled={locked || !state.can_complete} style={{ display: 'grid', gap: 12, padding: 16 }}>
        <label style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}><input type="checkbox" checked={reviewed} onChange={e => setReviewed(e.target.checked)} />
          Peržiūrėjau šią išsaugotą formos versiją ir ranka papildytų duomenų pagrindą.</label>
        <label style={{ display: 'grid', gap: 6 }}>Formos peržiūros pagrindimas<textarea rows={3} style={{ width: '100%', boxSizing: 'border-box' }} value={reason} maxLength={500} onChange={e => setReason(e.target.value)} /></label>
        <button type="button" style={{ justifySelf: 'start' }} disabled={!reviewed || reason.trim().length < 3} onClick={() => complete()}>Užbaigti formos peržiūrą</button>
      </fieldset>
      {state.history.length ? <details><summary>Formos peržiūrų užbaigimo istorija</summary><ul>
        {state.history.map((e: any) => <li key={e.receipt.request_id}>Versija {e.receipt.result_version_no} ·
          {e.current ? ' aktuali peržiūra' : ' istorinė peržiūra'} · {e.receipt.reviewed_at} · {e.receipt.reason}</li>)}
      </ul></details> : null}
    </> : null}
    <p>Verslo taisyklių patikra, galutinis parengimo patvirtinimas ir pateikimas muitinei lieka atskiri.</p>
  </section>;
}
