import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { attachmentJobsUrl, attachmentCopyUrl, attachmentJobsResponse, attachmentJobState,
  attachmentJobPending, attachmentJobAttempt, attachmentJobFailure, attachmentJobAcknowledged,
  attachmentJobGroups, attachmentSelectionLabel } from '../../documentAttachmentJobs.js';
import { documentKindLabel } from '../../documentRegisterPreview.js';

const button = { padding: '10px 14px', background: '#075985', color: '#fff', border: '1px solid #075985', borderRadius: 4, fontWeight: 700, cursor: 'pointer' };
const cell = { padding: 9, border: '1px solid #c3ccd2', textAlign: 'left' as const, verticalAlign: 'top' as const };

export default function DocumentAttachmentJobs({ draftId, contextVersion }: { draftId: number; contextVersion: string }) {
  const [response, setResponse] = useState<any>(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [pending, setPending] = useState<any>(null);
  const pendingRef = useRef<any>(null);
  const posting = useRef<AbortController | null>(null);
  const [watching, setWatching] = useState(false);
  const failures = useRef(0);
  const control = useRef({ draftId, contextVersion, generation: 0, sequence: 0, controller: null as AbortController | null });
  if (control.current.draftId !== draftId || control.current.contextVersion !== contextVersion) {
    control.current.controller?.abort();
    if (posting.current) {
      pendingRef.current = attachmentJobFailure(pendingRef.current, undefined);
      posting.current.abort();
    }
    control.current = { ...control.current, draftId, contextVersion, generation: control.current.generation + 1, sequence: control.current.sequence + 1 };
  }
  const current = response?.generation === control.current.generation && response?.draftId === draftId ? response.value : null;
  async function refresh() {
    const sequence = ++control.current.sequence, generation = control.current.generation;
    control.current.controller?.abort();
    const controller = new AbortController(); control.current.controller = controller;
    const valid = () => !controller.signal.aborted && sequence === control.current.sequence && generation === control.current.generation;
    try {
      const value = attachmentJobsResponse(await api(attachmentJobsUrl(draftId), { signal: controller.signal }), draftId);
      if (valid()) {
        if (attachmentJobAcknowledged(pendingRef.current, value)) { pendingRef.current = null; setPending(null); }
        failures.current = 0; setWatching(value.jobs.some(job => job.state === 'queued' || job.state === 'running')); setResponse({ draftId, generation, value }); setError('');
      }
    } catch (cause: any) {
      if (valid()) {
        failures.current++;
        if (cause?.status === 401 || cause?.status === 403 || failures.current >= 5) setWatching(false);
        setResponse(null); setError('Darbų eigos gauti nepavyko. Atnaujinkite peržiūrą; ankstesnio neaiškaus prašymo nekeiskite.');
      }
    }
  }
  useEffect(() => {
    setPending(pendingRef.current); setWatching(false); failures.current = 0; refresh();
    return () => {
      control.current.sequence++; control.current.controller?.abort();
      if (posting.current) { pendingRef.current = attachmentJobFailure(pendingRef.current, undefined); posting.current.abort(); }
    };
  }, [draftId, contextVersion]);
  useEffect(() => {
    if (!watching) return;
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') refresh(); }, 3000);
    return () => window.clearInterval(timer);
  }, [watching, draftId, contextVersion]);
  useEffect(() => {
    if (!pending) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn); return () => window.removeEventListener('beforeunload', warn);
  }, [pending]);
  async function start() {
    if (posting.current || !current || pendingRef.current && pendingRef.current.draftId !== draftId) return;
    const request = attachmentJobAttempt(pendingRef.current || attachmentJobPending(draftId, crypto.randomUUID(), current.source_fingerprint, 'page_parts_2500k_v1'));
    pendingRef.current = request; setPending(request); setBusy(true); setError('');
    const controller = new AbortController(); posting.current = controller;
    const timer = window.setTimeout(() => controller.abort(), 30000);
    const generation = control.current.generation, sequence = control.current.sequence;
    try {
      const value = attachmentJobsResponse(await api(attachmentJobsUrl(request.draftId), {
        method: 'POST', signal: controller.signal, headers: { 'X-Document-Register-Action': 'attachment_jobs' }, body: request.body,
      }), request.draftId);
      if (!attachmentJobAcknowledged(request, value, true)) throw new Error('Prašymo kvitas nesutampa.');
      if (pendingRef.current?.requestId === request.requestId) { pendingRef.current = null; setPending(null); }
      if (generation === control.current.generation && sequence === control.current.sequence) {
        setWatching(value.jobs.some(job => job.state === 'queued' || job.state === 'running'));
        setResponse({ draftId, generation, value });
      }
    } catch (cause: any) {
      // A GET may already have acknowledged this exact request while POST was in flight.
      if (pendingRef.current?.requestId === request.requestId) {
        pendingRef.current = attachmentJobFailure(pendingRef.current, cause); setPending(pendingRef.current);
        if (generation === control.current.generation) {
          setError(pendingRef.current
            ? 'Nepatvirtinta prašymo baigtis. Išlaikytas tas pats prašymas — tikrinkite jo baigtį tuo pačiu mygtuku.'
            : 'Prašymas nepriimtas. Atnaujinkite eigą ir patikrinkite prisijungimą prieš naują bandymą.');
          if (!pendingRef.current) setResponse(null);
        }
      }
    } finally {
      window.clearTimeout(timer);
      if (posting.current === controller) posting.current = null;
      setBusy(false);
    }
  }
  const active = current?.jobs.some(job => job.source_current && (job.state === 'queued' || job.state === 'running'));
  const groups=attachmentJobGroups(current?.jobs || []);
  const renderJobs=(jobs:any[]) => <div style={{ overflowX: 'auto', marginTop: 14 }}><table style={{ borderCollapse: 'collapse', width: '100%', minWidth: 600 }}>
      <thead><tr>{['Dokumentas', 'Puslapiai', 'Eiga', 'DI atranka', 'Kopija'].map(label => <th style={cell} key={label}>{label}</th>)}</tr></thead>
      <tbody>{jobs.map(job => <tr key={job.job_id}>
        <td style={cell}>{documentKindLabel(job.document_kind)}</td><td style={cell}>#{job.document_id}: {job.pages.join(', ')}</td>
        <td style={cell}>{attachmentJobState(job.state)}{!job.source_current ? ' · neaktualu' : ''}</td>
        <td style={cell}>{attachmentSelectionLabel(job)}
          {job.ai_assessment?.response_validated ? <p>DI atsakymas priimtas; tai pasiūlymas, o ne atrankos patvirtinimas.{job.ai_assessment.evidence_scope==='excerpt_only'?' Vertinta tik teksto ištrauka.':''}</p> : null}
          {job.ai_status === 'invalid_or_failed_proposals' ? <p style={{ margin: '6px 0 0', color: '#854d0e' }}>DI pasiūlymas nepriimtas — atranką reikia peržiūrėti.</p> : job.ai_status === 'unavailable' ? <p style={{ margin: '6px 0 0', color: '#854d0e' }}>DI šiuo metu nepasiekiamas — atranką reikia peržiūrėti.</p> : null}
        </td>
        <td style={cell}>{job.copy_available && job.source_current ? job.parts?.length ? job.parts.map(part => <div key={part.part_number} style={{ marginBottom: 8 }}>
          <a style={{ color: '#075985', fontWeight: 700 }} href={attachmentCopyUrl(draftId, job.job_id, part.part_number)} target="_blank" rel="noopener noreferrer">
            Dalis {part.part_number} iš {part.part_count} · lapai {part.pages.join(', ')} · {(part.size / 1000000).toFixed(2)} MB
          </a></div>) : <a style={{ color: '#075985', fontWeight: 700 }} href={attachmentCopyUrl(draftId, job.job_id)} target="_blank" rel="noopener noreferrer">Atverti peržiūros PDF</a> : 'Dar nepasiekiama'}</td>
      </tr>)}</tbody></table></div>;
  useWorkWindowGuard({pending: !!pending, busy: busy && !!pending, label: 'Dokumentų kopijų užklausa'});
  return <section aria-label="Automatinės dokumentų peržiūros kopijos" style={{ border: '2px solid #075985', background: '#fff', color: '#202a30', margin: '20px 0', padding: 16 }}>
    <h3>Automatinis parengimas — peržiūros kopijos</h3>
    <p>Sistema parengia kopijas iki 2,5 MB. Jei visas dokumentas netelpa išlaikant kokybę, automatiškai dalija tarp puslapių. Visos dalys priklauso tam pačiam dokumentui; originalas išsaugomas. Kopijos dar nėra patvirtinti muitinės priedai.</p>
    <button type="button" style={button} onClick={start} disabled={busy || !current?.enabled || !pending && active}>
      {busy ? 'Registruojamas prašymas…' : pending ? 'Patikrinti ankstesnio prašymo baigtį' : 'Parengti peržiūros kopijas'}
    </button>{' '}<button type="button" style={button} onClick={refresh}>Atnaujinti eigą</button>
    {current && !current.enabled ? <p>Automatiniai darbai šioje aplinkoje dar neaktyvuoti.</p> : null}
    {error ? <p role="alert" style={{ background: '#fee2e2', color: '#991b1b', padding: 12 }}>{error}</p> : null}
    {response && !current ? <p role="status">Šaltiniai pasikeitė. Ankstesnė eiga paslėpta, kol patikrinamas aktualumas.</p> : null}
    {current ? <><h4>Aktualūs darbai ({groups.current.length})</h4>{renderJobs(groups.current)}
      {!groups.current.length?<p>Aktualių darbų nėra.</p>:null}
      {groups.history.length>0?<details><summary>Ankstesnių darbų istorija ({groups.history.length})</summary>{renderJobs(groups.history)}</details>:null}
      {!current.jobs.length?<p>Darbų dar nėra. Vienu veiksmu galima užregistruoti turimų dokumentų parengimą.</p>:null}</>:null}
    <p>Nežinomos muitinės taisyklės lieka TODO. Peržiūros kopijų parengimas nepatvirtina rekvizitų ir nieko neišsiunčia.</p>
  </section>;
}
