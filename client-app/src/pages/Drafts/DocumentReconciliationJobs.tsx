import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';

const button = { background: '#075985', color: '#fff', border: '1px solid #075985', borderRadius: 4, padding: '8px 12px', cursor: 'pointer' };
const stateLabels: Record<string, string> = {
  queued: 'Laukia nuskaitymo', running: 'Nuskaitoma', needs_review: 'Reikia peržiūros',
  blocked: 'Sustabdyta — reikia patikros', stale: 'Ankstesni šaltiniai',
  completed: 'Pasiūlymas parengtas', succeeded: 'Pasiūlymas parengtas',
  pending: 'Laukia nuskaitymo', retry_wait: 'Laukia pakartotinio bandymo',
};
const fieldLabels: Record<string, string> = {
  hs_code: 'prekės kodas', origin: 'kilmė', mass_unit: 'masės vienetas', net_weight: 'neto masė', gross_weight: 'bruto masė',
  description: 'prekės aprašymas', quantity: 'kiekis', unit: 'vienetas', currency: 'valiuta', unit_price: 'vieneto kaina',
  line_amount: 'eilutės suma', document_number: 'dokumento numeris', issue_date: 'išdavimo data',
  document_kind: 'dokumento rūšis', number: 'dokumento numeris', issuer: 'išdavėjas',
  package_count: 'pakuočių skaičius', package_type: 'pakuotės tipas',
};

export default function DocumentReconciliationJobs({ draftId, contextVersion }: { draftId: number; contextVersion: string }) {
  const scope = `${draftId}:${contextVersion}`;
  const [result, setResult] = useState<any>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const generation = useRef(0), controller = useRef<AbortController | null>(null);
  const pending = useRef<any>(null), activeContext = useRef(scope);
  const url = `/api/admin/order_drafts/${draftId}/document_register/reconciliation/jobs`;
  if (activeContext.current !== scope) {
    activeContext.current = scope; generation.current++; controller.current?.abort();
  }
  const value = result?.context === scope ? result.value : null;
  function checked(data: any) {
    if (data?.scope !== 'document_reconciliation_jobs' || data.draft_id !== draftId
        || !Number.isInteger(data.revision) || typeof data.enabled !== 'boolean'
        || !Array.isArray(data.tasks) || !Array.isArray(data.jobs)
        || data.can_send !== false || data.ready_for_submission !== false) throw new Error('invalid response');
    return data;
  }
  async function load() {
    const token = ++generation.current, context = scope;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    try {
      const data = checked(await api(url, { signal: abort.signal }));
      if (token === generation.current && !abort.signal.aborted) { setResult({ context, value: data }); setError(''); }
    } catch (cause: any) {
      if (token === generation.current && !abort.signal.aborted) setError('Užduočių peržiūra nepasiekiama. Atnaujinkite peržiūrą; esami sprendimai išsaugoti.');
    }
  }
  useEffect(() => {
    setBusy(false); pending.current = null; void load();
    return () => { generation.current++; controller.current?.abort(); };
  }, [scope]);
  async function save(enabled: boolean, mode: 'automation' | 'snapshot_only' = 'automation') {
    if (!value || busy) return;
    if (pending.current && (pending.current.enabled !== enabled || (pending.current.mode || 'automation') !== mode)) {
      setError('Pirmiausia suderinkite ankstesnio prašymo baigtį. Nekurkite kito veiksmo.'); return;
    }
    const token = ++generation.current, context = scope;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    const body = pending.current || {
      request_id: crypto.randomUUID(), enabled, expected_revision: value.revision,
      expected_registry_revision: value.registry_revision, expected_goods_revision: value.goods_revision,
      expected_source_fingerprint: value.source_fingerprint, expected_proposal_fingerprint: value.proposal_fingerprint,
      ...(mode === 'snapshot_only' ? { mode } : {}),
    };
    pending.current = body; setBusy(true); setError('');
    try {
      const data = checked(await api(url, { method: 'POST', signal: abort.signal,
        headers: { 'X-Document-Register-Action': 'reconciliation_jobs' }, body: JSON.stringify(body) }));
      if (token === generation.current && !abort.signal.aborted) {
        pending.current = null; setResult({ context, value: data });
      }
    } catch (cause: any) {
      if (token === generation.current && !abort.signal.aborted) {
        if (cause.status === 409 || cause.status === 422 || cause.status === 403) {
          pending.current = null;
          setError('Užduotys arba šaltiniai pasikeitė. Atnaujinkite peržiūrą ir patikrinkite pasirinkimą.');
        } else setError('Veiksmo baigtis nepatvirtinta. Pakartojant bus naudojamas tas pats prašymas; originalai neperrašomi.');
      }
    } finally { if (token === generation.current) setBusy(false); }
  }
  const activeJobs = (value?.jobs || []).filter((job: any) => job.source_current !== false);
  const shouldPoll = value?.enabled === true && value.worker_enabled === true && value.history_limit_reached !== true
    && (activeJobs.some((job: any) => ['queued', 'running'].includes(job.state)) || value.tasks_current === false);
  useEffect(() => {
    if (!shouldPoll || busy) return;
    const timer = setInterval(() => void load(), 10000);
    return () => clearInterval(timer);
  }, [scope, shouldPoll, busy]);
  useWorkWindowGuard({pending: !!pending.current, busy: busy && !!pending.current, label: 'Automatikos nustatymas'});
  return <section aria-label="Automatinės trūkumų užduotys" style={{ border: '1px solid #64748b', padding: 12, marginTop: 14, background: '#fff' }}>
    <h4>Trūkumų užduotys ir pakartotinis nuskaitymas</h4>
    <p>Vienas išsaugomas šios siuntos sąrašas. Originalai ir jūsų sprendimai išlieka. Klientui automatiškai niekas nesiunčiama.</p>
    {error ? <p role="alert" style={{ color: '#991b1b' }}>{error}</p> : null}
    {!value && error ? <button type="button" style={button} disabled={busy || !!pending.current}
      onClick={() => { if (!busy && !pending.current) void load(); }}>Atnaujinti eigą</button> : null}
    {value ? <>
      <p><strong>{value.enabled ? 'Šio juodraščio automatika įjungta' : 'Šio juodraščio automatika išjungta'}</strong> · užduočių versija {value.revision}.</p>
      {value.enabled && value.worker_enabled === false ? <p role="status">Foninis vykdymas šioje aplinkoje išjungtas. Užduotys išsaugotos ir laukia aktyvavimo.</p> : null}
      {value.source_current === false || value.tasks_current === false ? <p role="status">Išsaugotas sąrašas paremtas ankstesne būsena. Atnaujinkite užduotis; istorija išlieka.</p> : null}
      {value.history_limit_reached === true ? <p role="alert">Pasiekta užduočių istorijos riba. Nauji darbai nebus pradedami; automatiką galite sustabdyti, išsaugodami istoriją.</p> : null}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        {!value.enabled ? <button type="button" style={button} disabled={busy || value.history_limit_reached === true || !value.proposal_fingerprint} onClick={() => save(false, 'snapshot_only')}>Išsaugoti peržiūros užduotis neįjungiant automatikos</button> : null}
        <button type="button" style={button} disabled={busy || value.history_limit_reached === true} onClick={() => save(true)}>{busy ? 'Išsaugoma…' : value.enabled ? 'Atnaujinti užduotis' : 'Įjungti šio juodraščio automatiką'}</button>
        <button type="button" style={button} disabled={busy} onClick={() => void load()}>Atnaujinti eigą</button>
        {value.enabled ? <button type="button" style={{ ...button, background: '#fff', color: '#075985' }} disabled={busy} onClick={() => save(false)}>Sustabdyti automatiką</button> : null}
      </div>
      {value.tasks.length ? <details open><summary>Peržiūros užduotys ({value.tasks.length})</summary>
        <ul>{value.tasks.map((task: any, index: number) => <li key={task.task_id || index}>
          {(task.fields || []).length ? `Patikrinkite: ${task.fields.map((name: string) => fieldLabels[name] || name).join(', ')}`
            : task.code?.includes('unconfirmed') ? 'Patikrinkite dokumento rūšį, puslapius ir rekvizitus.'
              : task.code?.includes('layout') ? 'Patikrinkite skenuotos lentelės skiltis ir neaiškius langelius.'
                : 'Patikrinkite dokumento ar prekės ryšį ir šaltinius.'}
          {task.source_current === false ? ' — ankstesni šaltiniai' : ' — reikia peržiūros'}
        </li>)}</ul>
      </details> : <p>Šiame išsaugotame sąraše užduočių nėra. Tai nėra visos deklaracijos parengtumo patvirtinimas.</p>}
      {activeJobs.length ? <details open><summary>Nuskaitymo darbai ({activeJobs.length})</summary><ul>
        {activeJobs.map((job: any) => <li key={job.job_id}>
          Dokumentas #{job.document_id ?? job.candidate?.document_id} · {stateLabels[job.state] || 'Reikia peržiūros'}
          {Number.isInteger(job.attempt_count) ? ` · bandymai ${job.attempt_count} / 2` : ''}
          {job.layout_available ? ' · koordinačių pasiūlymas išsaugotas' : ''}
          {job.reason ? ' · patikrinkite originalą ir likusius trūkumus' : ''}
        </li>)}
      </ul></details> : <p>Papildomai tinkamų nuskaitymo darbų nėra. Semantinės spragos ir tinkamai nuskaitytos lentelės nesukelia beprasmių pakartojimų.</p>}
      {value.history?.length ? <details><summary>Užduočių sąrašo istorija ({value.history.length})</summary><ol>
        {value.history.map((snapshot: any) => <li key={snapshot.snapshot_id}>
          <time dateTime={snapshot.recorded_at}>{new Date(snapshot.recorded_at).toLocaleString('lt-LT')}</time> · užduočių {snapshot.task_count}
        </li>)}
      </ol></details> : null}
      <p>Po foninio nuskaitymo paspauskite „Sutikrinti dokumentų duomenis“. Nauji pasiūlymai nepakeičia patvirtintų reikšmių.</p>
      <p>Ne daugiau dviejų papildomų automatinių bandymų tam pačiam originalui ir jo tekstui. Nežinomi kodai, kilmė ar vienetai nespėjami.</p>
    </> : <p>Skaitoma užduočių būsena…</p>}
  </section>;
}
