import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { preparationGet, preparationPost } from '../../api/orderDrafts';
import { buildApplyRequest, definiteApplyRejection, findPendingApply, validateApplyAck, validateApplyLedger } from '../../descriptionApply.js';

type Pending = { draftId: number; recordId: number; payload: any };
type Props = { draftId: number; preflight: any; targets: any; choices: any[]; freshness: Record<string, any>;
  disabled?: boolean; pendingRequests?: Map<string, any>; onApplied?: (value: any) => Promise<void> | void };

export default function PreparationDescriptionApply({ draftId, preflight, targets, choices, freshness,
  disabled = false, pendingRequests, onApplied }: Props) {
  const key = `apply:${draftId}:${preflight?.record_id}`;
  const identity = `${key}:${preflight?.dataset_id}:${preflight?.fingerprint}`;
  const serial = useRef(0);
  const live = useRef<string | null>(identity); live.current = disabled ? null : identity;
  const [ledger, setLedger] = useState<any>(null);
  const [receipt, setReceipt] = useState('');
  const [reviewed, setReviewed] = useState(false);
  const [reason, setReason] = useState('');
  const [pending, setPending] = useState<Pending | null>(() => pendingRequests?.get(key) || null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => {
    ++serial.current; setLedger(null); setReceipt(''); setReviewed(false); setReason('');
    setPending(pendingRequests?.get(key) || null); setBusy(false); setError(''); setNotice('');
    return () => { ++serial.current; };
  }, [identity, disabled, pendingRequests]);
  const current = (ticket: number) => serial.current === ticket && live.current === identity;
  const choice = choices.find(e => e.receipt_sha256 === receipt);
  const fresh = freshness[receipt];
  const target = targets?.targets?.find((t: any) => t.goods_item_number === choice?.observation?.target_goods_item_number);
  const locked = disabled || busy || !!pending;
  async function acknowledge(value: any) {
    pendingRequests?.delete(key); setPending(null); setLedger(null); setReceipt(''); setReviewed(false);
    setNotice('Pritaikymas patvirtintas istoriniu kvitu. Dabartinė versija tikrinama atskirai; priklausomas peržiūras reikia pakartoti.');
    await onApplied?.(value);
  }
  async function load() {
    if (disabled || busy) return;
    const ticket = ++serial.current; setBusy(true); setError(''); setLedger(null);
    try {
      const value = await preparationGet(draftId, 'description/applies');
      if (!current(ticket)) return;
      if (!validateApplyLedger(value, draftId)) throw new Error('invalid_apply_history');
      setLedger(value);
      const uncertain = pendingRequests?.get(key) || pending;
      const match = uncertain && findPendingApply(value, uncertain);
      if (match) await acknowledge({ ...match.result, record_id: match.record_id, historical: true });
    } catch { if (current(ticket)) setError('Pritaikymo istorijos patikrinti nepavyko. Neaiški baigtis lieka neišspręsta.'); }
    finally { if (current(ticket)) setBusy(false); }
  }
  async function apply(retry?: Pending) {
    if (disabled || busy || (!retry && pending) || (retry && retry !== pending)) return;
    let intent: Pending;
    try {
      intent = retry || { draftId, recordId: preflight.record_id,
        payload: buildApplyRequest(crypto.randomUUID(), ledger, draftId, preflight, targets, choice, fresh, reviewed, reason) };
      if (intent.draftId !== draftId || intent.recordId !== preflight.record_id) return;
    } catch { setError('Pasirinkite patikrintą ketinimą, įkelkite istoriją ir atskirai pagrįskite aprašymo pakeitimą.'); return; }
    const ticket = ++serial.current; setBusy(true); setError(''); setNotice('');
    pendingRequests?.set(key, intent); setPending(intent);
    try {
      const value = await preparationPost(intent.draftId, `saved_forms/${intent.recordId}/description/apply`, intent.payload);
      if (!current(ticket)) return;
      if (!validateApplyAck(value, intent)) throw new Error('uncertain_apply_ack');
      await acknowledge(value);
    } catch (caught) {
      if (!current(ticket)) return;
      if (!retry && definiteApplyRejection(caught)) {
        pendingRequests?.delete(key); setPending(null); setLedger(null); setReviewed(false); setReceipt('');
        setError('Pritaikymas atmestas. Atnaujinkite išsaugotą versiją, peržiūras ir pasirinktą tekstą.');
      } else setError('Pritaikymo baigtis neaiški. Tikrinkite istoriją arba kartokite tą patį prašymą; naujas pakeitimas blokuojamas.');
    } finally { if (current(ticket)) setBusy(false); }
  }
  useWorkWindowGuard({dirty: !!reason.trim() || reviewed, pending: !!pending, busy: busy && !!pending, label: 'Aprašymo pritaikymas'});
  return <section aria-label="Aprašymo pritaikymas juodraščiui">
    <h6>Atskiras aprašymo pritaikymas naujai juodraščio versijai</h6>
    <p>Pasirinkimas teksto nepakeičia. Pritaikymas sukuria naują juodraščio versiją; verslo patikra ir galutinis patvirtinimas lieka neatlikti.</p>
    {error ? <p role="alert">{error}</p> : null}{notice ? <p role="status">{notice}</p> : null}
    <button type="button" disabled={disabled || busy} onClick={load}>Tikrinti aprašymo pritaikymų istoriją</button>
    {pending ? <div role="status"><p>Ankstesnio pritaikymo baigtis neaiški.</p>
      <button type="button" disabled={disabled || busy} onClick={() => apply(pending)}>Pakartoti tą patį pritaikymo prašymą</button></div> : null}
    <label>Aiškiai pasirinktas istorinis ketinimas <select value={receipt} disabled={locked}
      onChange={event => { setReceipt(event.target.value); setReviewed(false); setReason(''); }}>
      <option value="">Nepasirinkta</option>
      {choices.map(e => <option key={e.receipt_sha256} value={e.receipt_sha256}
        disabled={freshness[e.receipt_sha256]?.state !== 'current_editorial_candidate_requires_review'}>
        Prekė {e.observation.target_goods_item_number} · {e.recorded_at}</option>)}
    </select></label>
    {choice && fresh?.state === 'current_editorial_candidate_requires_review' ? <>
      <p><strong>Dabartinis išsaugotas aprašymas:</strong> {target?.description}</p>
      <p><strong>Pasirinktas siūlomas tekstas:</strong> <q>{fresh.proposed_wording}</q></p>
      <label><input type="checkbox" disabled={locked} checked={reviewed} onChange={e => setReviewed(e.target.checked)} />
        Atskirai peržiūrėjau esamą aprašymą ir sutinku jį pakeisti šiuo pasirinktu tekstu.</label>
      <label>Atskiras aprašymo pakeitimo pagrindimas <textarea disabled={locked} value={reason} maxLength={1000} onChange={e => setReason(e.target.value)} /></label>
      <button type="button" disabled={locked || !ledger || !reviewed || reason.trim().length < 3}
        onClick={() => apply()}>Pritaikyti aprašymą naujai juodraščio versijai</button>
    </> : <p>Pirmiausia iš naujo patikrinkite konkretaus istorinio ketinimo tekstą.</p>}
    <p><strong>Galutinis patvirtintas tekstas:</strong> nepatvirtintas. Siuntimas muitinei neleidžiamas.</p>
  </section>;
}
