import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { useAuth } from '../../auth';

// Memory only, isolated by signed-in staff and draft; survives editor remounts.
// Reload/closing the browser needs receipt reconciliation before a new action.
const pendingByActor = new Map<string, { body: any; uncertain: boolean }>();

const button = { background: '#075985', color: '#fff', border: '1px solid #075985', padding: '8px 12px', borderRadius: 4 };
const labels: Record<string, string> = { description: 'Aprašymas', quantity: 'Kiekis', unit: 'Vienetas', unit_price: 'Vieneto kaina', line_amount: 'Eilutės suma', currency: 'Valiuta', origin: 'Kilmė', hs_code: 'Prekės kodas', net_weight: 'Neto masė', gross_weight: 'Bruto masė', mass_unit: 'Masės vienetas', package_count: 'Pakuočių skaičius', package_type: 'Pakuočių tipas' };
const statuses: Record<string, string> = { todo: 'TODO — reikia atsakymo', partial: 'Atsakyta iš dalies', answered: 'Atsakyta — galima peržiūrėti uždarymą', closed: 'Uždaryta šiame kontekste' };

export default function DocumentReconciliationAnswers({ draftId, contextVersion }: { draftId: number; contextVersion: string }) {
  const { me } = useAuth();
  const actorKey = me?.id ? `${me.client_id ?? 'staff'}:${me.id}:${draftId}` : '';
  const scope = `${actorKey}:${contextVersion}`, url = `/api/admin/order_drafts/${draftId}/document_register/reconciliation/answers`;
  const [result, setResult] = useState<any>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [choices, setChoices] = useState<Record<string, string>>({}), [fields, setFields] = useState<Record<string, string[]>>({});
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({}), [reasons, setReasons] = useState<Record<string, string>>({});
  const [retry, setRetry] = useState(false);
  const generation = useRef(0), controller = useRef<AbortController | null>(null), pending = useRef<any>(null), active = useRef(scope);
  pending.current = actorKey ? pendingByActor.get(actorKey) || null : null;
  if (active.current !== scope) { active.current = scope; generation.current++; controller.current?.abort(); }
  const value = result?.context === scope ? result.value : null;
  function checked(data: any) {
    if (data?.scope !== 'document_reconciliation_answers' || data.contract_version !== 1 || data.draft_id !== draftId
        || !Number.isInteger(data.revision) || !Array.isArray(data.tasks) || !Array.isArray(data.history)
        || data.can_apply !== false || data.can_send !== false || data.ready_for_submission !== false) throw new Error('invalid response');
    return data;
  }
  async function load() {
    if (!actorKey || pending.current) return;
    const token = ++generation.current, context = scope;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    setBusy(true);
    try {
      const data = checked(await api(url, { signal: abort.signal }));
      if (token === generation.current && !abort.signal.aborted) {
        setResult({ context, value: data }); setError(''); setChoices({}); setFields({}); setReviewed({}); setReasons({});
      }
    } catch (cause) {
      if (token === generation.current && !abort.signal.aborted) setError('Atsakymų peržiūra nepasiekiama. Ankstesni sprendimai išsaugoti.');
    } finally { if (token === generation.current) setBusy(false); }
  }
  useEffect(() => { setRetry(!!pending.current); setBusy(false); if (!pending.current) void load();
    return () => { generation.current++; controller.current?.abort(); }; }, [scope]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => { if (actorKey && pendingByActor.has(actorKey)) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [actorKey]);
  async function write(task?: any, action: 'answer' | 'close' = 'answer') {
    if (busy || !actorKey || (!value && !pending.current)) return;
    const body = pending.current?.body || { request_id: crypto.randomUUID(), action, task_id: task.task_id,
      line_id: choices[task.task_id], fields: action === 'close' ? [] : fields[task.task_id] || [],
      same_item_reviewed: reviewed[task.task_id] === true, reason: (reasons[task.task_id] || '').trim(),
      ...Object.fromEntries(['revision', 'automation_revision', 'registry_revision', 'goods_revision', 'source_fingerprint', 'proposal_fingerprint']
        .map(key => [`expected_${key}`, value[key]])) };
    const priorUncertain = pending.current?.uncertain === true;
    const operation = { body, uncertain: priorUncertain };
    pendingByActor.set(actorKey, operation); pending.current = operation; setBusy(true); setError('');
    const token = ++generation.current, context = scope;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    try {
      const data = checked(await api(url, { method: 'POST', signal: abort.signal,
        headers: { 'X-Document-Register-Action': 'reconciliation_answers' }, body: JSON.stringify(body) }));
      if (data.operation_receipt?.request_id !== body.request_id && data.request_consumed !== false) throw new Error('receipt mismatch');
      pendingByActor.delete(actorKey);
      if (token === generation.current && !abort.signal.aborted) {
        pending.current = null; setRetry(false); setResult({ context, value: data }); setFields({}); setReviewed({}); setReasons({});
      }
    } catch (cause: any) {
      if (token === generation.current && !abort.signal.aborted) {
        if (!priorUncertain && [401, 403, 404, 409, 422].includes(cause.status)) {
          pendingByActor.delete(actorKey);
          pending.current = null; setRetry(false); setResult(null);
          setError('Užduotis, prekė arba šaltiniai pasikeitė, arba veiksmas neleidžiamas. Atnaujinkite ir peržiūrėkite iš naujo.');
        } else {
          operation.uncertain = true;
          setRetry(true); setError('Išsaugojimo baigtis nepatvirtinta. Kartokite tik tą patį prašymą; naujas sprendimas kol kas užblokuotas.');
        }
      } else operation.uncertain = true;
    } finally { if (token === generation.current) setBusy(false); }
  }
  useWorkWindowGuard({dirty: Object.values(reasons).some(value => !!value.trim()) || Object.values(fields).some(value => value.length > 0) || Object.values(reviewed).some(Boolean), pending: !!pending.current, busy: busy && !!pending.current, label: 'Trūkumų atsakymai'});
  return <section aria-label="Trūkumų atsakymai pagal prekių registrą" style={{ border: '2px solid #075985', background: '#fff', padding: 12, marginTop: 14 }}>
    <h4>Atsakymai pagal išsaugotas prekes</h4>
    <p>Patikrinkite originalą ir pasirinkite jau išsaugotą tos pačios sąskaitos prekę. Dalinis atsakymas neuždaro visos užduoties; deklaracija keičiama atskiru „Apply“.</p>
    {error ? <p role="alert" style={{ color: '#991b1b' }}>{error}</p> : null}
    <button type="button" style={button} disabled={busy || retry} onClick={() => void load()}>Atnaujinti atsakymų peržiūrą</button>
    {retry ? <><p role="status">Ankstesnio išsaugojimo baigtį reikia sutikrinti tuo pačiu prašymu. Nauji sprendimai užrakinti.</p><button type="button" style={{ ...button, marginLeft: 8 }} disabled={busy} onClick={() => void write()}>Pakartoti tą patį išsaugojimą</button></> : null}
    {value ? <>
      {!value.tasks_current || !value.source_current ? <p role="status">Pirmiausia atnaujinkite automatikos užduočių sąrašą ir šaltinių peržiūrą. Istoriniai atsakymai išlieka.</p> : null}
      {value.history_limit_reached ? <p role="alert">Pasiekta naujų atsakymų istorijos riba. Ankstesnė istorija išsaugota; jau pilnai atsakytoms užduotims uždaryti skirtas atskiras rezervas.</p> : null}
      <p>Atsakymų versija {value.revision}. Užduočių šiame sąraše: {value.tasks.length}.</p>
      {value.tasks.filter((task: any) => task.supported_fields.length > 0 || task.closed_current).map((task: any, index: number) => {
        const selected = task.line_choices.find((line: any) => line.line_id === choices[task.task_id]);
        const resolution = task.resolutions.find((item: any) => item.line_id === choices[task.task_id]);
        const disabled = busy || retry || !value.tasks_current || !value.source_current || task.closed_current;
        const consent = reviewed[task.task_id] && (reasons[task.task_id] || '').trim().length >= 3;
        return <details key={task.task_id} open style={{ padding: 10, marginTop: 8, background: task.closed_current ? '#dcfce7' : '#fef3c7' }}>
          <summary>Prekės užduotis {index + 1}: {statuses[task.resolution_status] || 'Reikia peržiūros'}</summary>
          <p>Patikrinti: {task.fields.map((name: string) => labels[name] || name).join(', ')}.</p>
          {task.line_choices_truncated ? <p role="status">Rodomas ribotas prekių pasirinkimas iš {task.available_line_count}. Jei reikiamos eilutės nėra, susiejimas lieka TODO; pasirinkimo nespėkite.</p> : null}
          <label>Išsaugota prekė: <select value={choices[task.task_id] || ''} disabled={disabled}
            onChange={event => { setChoices({ ...choices, [task.task_id]: event.target.value }); setFields({ ...fields, [task.task_id]: [] }); setReviewed({ ...reviewed, [task.task_id]: false }); }}>
            <option value="">Pasirinkite patikrinę originalą</option>
            {task.line_choices.map((line: any) => <option key={line.line_id} value={line.line_id}>{line.description}</option>)}
          </select></label>
          {selected ? <div>
            {task.supported_fields.map((name: string) => <p key={name}><label>
              <input type="checkbox" disabled={disabled || !selected.available_fields.includes(name)} checked={(fields[task.task_id] || []).includes(name)}
                onChange={event => setFields({ ...fields, [task.task_id]: event.target.checked ? [...(fields[task.task_id] || []), name] : (fields[task.task_id] || []).filter(field => field !== name) })} />
              {labels[name] || name}: {selected.available_fields.includes(name) ? String(selected.values[name]) : 'TODO — išsaugotoje prekėje nėra'}
            </label></p>)}
            {resolution ? <p>Aktualiai atsakyta: {resolution.covered_fields.map((name: string) => labels[name] || name).join(', ') || '—'}. Liko: {resolution.remaining_fields.map((name: string) => labels[name] || name).join(', ') || '—'}.</p> : null}
            <p><label><input type="checkbox" disabled={disabled} checked={!!reviewed[task.task_id]} onChange={event => setReviewed({ ...reviewed, [task.task_id]: event.target.checked })} /> Patikrinau originalą ir patvirtinu, kad pasirinkta ta pati prekė.</label></p>
            <label>Sprendimo pagrindimas: <textarea rows={2} maxLength={1000} disabled={disabled} value={reasons[task.task_id] || ''} onChange={event => setReasons({ ...reasons, [task.task_id]: event.target.value })} /></label>
            <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
              <button type="button" style={button} disabled={disabled || !task.can_answer || !consent || !(fields[task.task_id] || []).length || resolution?.closed_current} onClick={() => void write(task)}>Išsaugoti pasirinktų laukų atsakymą</button>
              <button type="button" style={button} disabled={disabled || !consent || !resolution?.can_close || resolution?.closed_current} onClick={() => void write(task, 'close')}>Uždaryti patikrintą užduotį</button>
            </div>
          </div> : null}
          {task.unsupported_fields.length ? <p>TODO — šiame etape nesiejama: {task.unsupported_fields.map((name: string) => labels[name] || name).join(', ')}.</p> : null}
        </details>;
      })}
      <p>Kitų ryšių, dokumentų ir nepalaikomų laukų užduotys lieka TODO ({value.tasks.filter((task: any) => !task.supported_fields.length && !task.closed_current).length}). Nežinomi duomenys nespėjami.</p>
      {value.history.length ? <details><summary>Atsakymų istorija ({value.history.length})</summary><ol>{value.history.map((entry: any, index: number) => <li key={entry.receipt_sha256 || index}>
        Versija {entry.revision} · {entry.action === 'close' ? 'Uždarymas' : 'Atsakymas'} · {entry.recorded_at ? new Date(entry.recorded_at).toLocaleString('lt-LT') : ''}
        {entry.current === false ? ' · istorinis kontekstas' : ''}
      </li>)}</ol></details> : null}
    </> : <p>{busy ? 'Skaitoma atsakymų būsena…' : 'Atnaujinkite peržiūrą.'}</p>}
  </section>;
}
