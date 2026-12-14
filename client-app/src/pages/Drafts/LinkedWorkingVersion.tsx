import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiGet, apiPost } from '../../api';
import SavedDocumentRegister from './SavedDocumentRegister';

export default function LinkedWorkingVersion({ draft }: { draft: any }) {
  const inherited = draft.working_version;
  const [state, setState] = useState<any>(inherited || null);
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [error, setError] = useState('');
  const requestId = useRef<string | null>(null);
  const generation = useRef(0);
  useEffect(() => {
    const current = ++generation.current;
    setReviewed(false); setError(''); setUncertain(false); setBusy(false); requestId.current = null;
    if (inherited) { setState(inherited); return; }
    setState(null);
    if (draft.status !== 'confirmed') return;
    apiGet(`/api/admin/order_drafts/${draft.id}/working_version`).then(value => {
      if (generation.current === current) setState(value);
    }).catch(() => { if (generation.current === current) setError('Darbo versijos ryšio patikrinti nepavyko.'); });
    return () => { ++generation.current; };
  }, [draft.id, draft.status, inherited]);
  async function create() {
    if (!state?.can_create || !reviewed || busy || uncertain) return;
    const current = generation.current;
    requestId.current ||= crypto.randomUUID();
    setBusy(true); setError('');
    try {
      const result = await apiPost(`/api/admin/order_drafts/${draft.id}/working_version`, {
        request_id: requestId.current, expected_parent_source_sha256: state.parent_source_sha256,
        reviewed_source: true,
      }, { headers: { 'X-Document-Register-Action': 'working_version' } });
      if (generation.current === current) setState(result);
    } catch {
      // Never automatically repeat creation after an uncertain response.
      if (generation.current === current) { setUncertain(true); setError('Kūrimo rezultatas nepatvirtintas. Patikrinkite esamos darbo versijos ryšį prieš kitą veiksmą.'); }
    } finally { if (generation.current === current) setBusy(false); }
  }
  async function refresh() {
    if (busy) return;
    const current = generation.current; setBusy(true); setError('');
    try {
      const result = await apiGet(`/api/admin/order_drafts/${state?.parent_draft_id || draft.id}/working_version`);
      if (generation.current === current) { setState(result); setUncertain(false); }
    } catch { if (generation.current === current) setError('Darbo versijos ryšio patikrinti nepavyko.'); }
    finally { if (generation.current === current) setBusy(false); }
  }
  if (!inherited && draft.status !== 'confirmed') return null;
  return <section aria-label="Susieta parengimo darbo versija">
    <h3>V. Susieta parengimo darbo versija</h3>
    <p>Užsakymas #{state?.order_id || draft.order_id}; patvirtintas šaltinio juodraštis #{state?.parent_draft_id || draft.id}.
      {state?.working_draft_id ? ` Darbo versija #${state.working_draft_id}.` : ''}</p>
    <p>Šaltinio sprendimai yra istorija. Naujos versijos rekvizitus reikia peržiūrėti, išsaugoti ir perkelti atskirai.
      Ši versija nekuria naujo užsakymo.</p>
    {inherited?.parent_saved_register ? <details><summary>V.3. Peržiūrėti istorinius šaltinio rekvizitus</summary>
      <SavedDocumentRegister snapshot={inherited.parent_saved_register} /></details> : null}
    {state?.working_draft_id ? <p><Link to={`/drafts/${state.working_draft_id}`}>V.2. Atverti susietą darbo versiją #{state.working_draft_id}</Link>
      {state.state === 'parked_rollback' ? ' — versija saugiai sustabdyta grąžinus kodą; redagavimas neleidžiamas.' : ''}</p> : null}
    {!inherited && state?.can_create ? <>
      <label><input type="checkbox" checked={reviewed} onChange={e => setReviewed(e.target.checked)} disabled={busy} />
        Peržiūrėjau šaltinį; tęsiu to paties užsakymo parengimą nekeisdamas patvirtinto juodraščio.</label>
      <button type="button" disabled={!reviewed || busy || uncertain} onClick={create}>V.1. Sukurti susietą parengimo darbo versiją</button>
    </> : null}
    <button type="button" onClick={refresh} disabled={busy}>V.4. Patikrinti esamos darbo versijos ryšį</button>
    {error ? <p role="alert">{error}</p> : null}
  </section>;
}
