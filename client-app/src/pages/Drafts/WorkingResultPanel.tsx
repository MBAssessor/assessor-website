import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiGet, apiPost } from '../../api';

export default function WorkingResultPanel({ workingId, orderId }: { workingId?: number; orderId: number }) {
  const [recordId, setRecordId] = useState('');
  const [preview, setPreview] = useState<any>(null);
  const [published, setPublished] = useState<any>(null);
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [error, setError] = useState('');
  const epoch = useRef(0), requestId = useRef<string | null>(null);
  const base = `/api/admin/order_drafts/${workingId}/working_result`;
  async function refresh() {
    if (!Number.isSafeInteger(orderId) || orderId <= 0 || busy) return;
    const current = epoch.current; setBusy(true); setError(''); setPreview(null); setReviewed(false);
    try {
      const value = await apiGet(`/api/admin/order_drafts/working_result_for_order/${orderId}`);
      if (epoch.current === current) { setPublished(value); setUncertain(false); }
    } catch { if (epoch.current === current) setError('Išsaugotų užsakymo parengimo rezultatų patikrinti nepavyko.'); }
    finally { if (epoch.current === current) setBusy(false); }
  }
  useEffect(() => {
    ++epoch.current; setPreview(null); setPublished(null); setReviewed(false); setUncertain(false); setBusy(false); requestId.current = null;
    if (Number.isSafeInteger(orderId) && orderId > 0) refresh();
    return () => { ++epoch.current; };
  }, [workingId, orderId]);
  async function prepare() {
    const rid = Number(recordId);
    if (!workingId || !Number.isSafeInteger(rid) || rid <= 0 || busy || uncertain) return;
    const current = epoch.current; setBusy(true); setError(''); setReviewed(false); setPreview(null);
    try {
      const value = await apiGet(`${base}?record_id=${rid}`);
      if (epoch.current === current) { setPreview(value); requestId.current = crypto.randomUUID(); }
    } catch { if (epoch.current === current) setError('Šaltiniai, registro ar Records versija netinka perkėlimui. Atnaujinkite ir patikrinkite išsaugotus duomenis.'); }
    finally { if (epoch.current === current) setBusy(false); }
  }
  async function publish() {
    if (!preview || !reviewed || busy || uncertain || !requestId.current) return;
    const current = epoch.current; setBusy(true); setError('');
    try {
      const value = await apiPost(base, {
        request_id: requestId.current, record_id: preview.result.record_id,
        expected_dataset_id: preview.result.dataset_id, expected_dataset_sha256: preview.result.dataset_sha256,
        expected_preview_sha256: preview.preview_sha256, expected_target_sha256: preview.expected_target_sha256,
        expected_result_revision: preview.expected_result_revision, reviewed_mapping: true,
      }, { headers: { 'X-Document-Register-Action': 'working_result' } });
      if (epoch.current === current) {
        setPublished({ publication: value.publication, result_revision: value.result_revision, status: value.historical_replay ? 'PUBLISHED_HISTORY_REVIEW_REQUIRED' : 'PUBLISHED_OBSERVATION_RECHECK_AVAILABLE' });
        setPreview(null); setReviewed(false);
      }
    } catch { if (epoch.current === current) { setUncertain(true); setError('Perkėlimo baigtis nepatvirtinta arba versija pasikeitė. Pirmiausia patikrinkite išsaugotą rezultatą; automatinio kartojimo nėra.'); } }
    finally { if (epoch.current === current) setBusy(false); }
  }
  const result = preview?.result || published?.publication?.result;
  const invoice = result?.invoice;
  return <section aria-label="Patikrinti užsakymo parengimo rezultatai" style={{ border: '1px solid #94a3b8', padding: 12, marginTop: 12, background: '#fff', color: '#202a30' }}>
    <h3>V.7. Patikrinti susietos darbo versijos rezultatai · užsakymas #{orderId}</h3>
    <p>Deklaracijos laukai saugomi esamoje Records duomenų versijoje. Čia aiškiai pasirenkama ir audituojama jos sąsaja su užsakymu.
      Atskiri rankiniai „Draft Fields (MVP)“ laukai nepildomi automatiškai; prekės į juos nesuplokštinamos.</p>
    {workingId ? <>
      <label>Iš šios darbo versijos išsaugotas Records ID <input value={recordId} onChange={e => { setRecordId(e.target.value); setPreview(null); setReviewed(false); }} disabled={busy} inputMode="numeric" /></label>
      <button type="button" disabled={busy || uncertain || !Number.isSafeInteger(Number(recordId)) || Number(recordId) <= 0} onClick={prepare}>V.5. Peržiūrėti parengtą perkėlimą į užsakymą</button>
    </> : null}
    <button type="button" onClick={refresh} disabled={busy}>V.8. Patikrinti išsaugotus užsakymo rezultatus</button>
    {published?.status === 'NOT_PUBLISHED' ? <p>Šiam užsakymui darbo versijos rezultatas dar neperkeltas.</p> : null}
    {published?.publication ? <p>Perkėlimo versija {published.result_revision}; veikėjas #{published.publication.actor_user_id}; kvitas {published.publication.receipt_sha256}.
      {published.status === 'PUBLISHED_HISTORY_REVIEW_REQUIRED' ? ' Rodoma ankstesnė išsaugota versija: šaltiniai arba duomenys pasikeitė, būtina nauja peržiūra.' : ' Tai išsaugoto rezultato patikra, ne leidimas siųsti muitinei.'}</p> : null}
    {result ? <>
      <p>Šaltinio juodraštis #{result.parent_draft_id} → darbo versija #{result.working_draft_id} → užsakymas #{result.order_id}, klientas #{result.client_id} → <Link to={`/records/${result.record_id}`}>Records #{result.record_id}</Link>, duomenų versija {result.dataset_version}.</p>
      <p>Dataset SHA {result.dataset_sha256}. Pirminiai patvirtinto juodraščio faktai lieka atskira istorija.</p>
      <table><caption>Aiškiai peržiūrėta loginė sąskaita</caption><thead><tr><th>Numeris</th><th>Data</th><th>Suma</th><th>Valiuta</th></tr></thead>
        <tbody><tr><td>{invoice?.invoice_number}</td><td>{invoice?.invoice_date}</td><td>{invoice?.invoice_total_amount}</td><td>{invoice?.invoice_currency}</td></tr></tbody></table>
      <p>Originalo dokumentas #{result.invoice_source.document_id}, puslapiai {result.invoice_source.page_start}–{result.invoice_source.page_end}; Apply revizija {result.invoice_source.apply_revision}. Prekių eilučių išsaugotoje deklaracijoje: {result.goods_count}.</p>
      <details><summary>Išsaugoti deklaracijos laukai ir likę TODO</summary><table><thead><tr><th>Laukas</th><th>Reikšmės</th><th>Būsena</th></tr></thead><tbody>
        {result.declaration_fields.map(field => <tr key={field.path}><td>{field.label}</td><td>{Object.entries(field.values).map(([key,value]) => <div key={key}>{key}: {String(value)}</div>)}</td><td>{field.state}</td></tr>)}
      </tbody></table></details>
    </> : null}
    {preview ? <><label><input type="checkbox" checked={reviewed} onChange={e => setReviewed(e.target.checked)} disabled={busy} />Patikrinau šaltinius, sąskaitą, prekes, Records ir tikslinį užsakymą. Tai nėra muitinės pateikimo patvirtinimas.</label>
      <button type="button" disabled={!reviewed || busy || uncertain} onClick={publish}>V.6. Perkelti patikrintą rezultatą į tą patį užsakymą</button></> : null}
    {error ? <p role="alert">{error}</p> : null}
  </section>;
}
