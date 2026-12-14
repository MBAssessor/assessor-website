import DocumentLinks from './DocumentLinks';
import PackingReview from './PackingReview';
import React, { useEffect, useRef, useState } from 'react';
import DocumentReconciliationAnswers from './DocumentReconciliationAnswers';
import { api } from '../../api';
import DocumentReconciliationJobs from './DocumentReconciliationJobs';

const labels: Record<string, string> = {
  description: 'Prekės aprašymas', hs_code: 'Prekės kodas', origin: 'Kilmė', quantity: 'Kiekis', unit: 'Vienetas',
  unit_price: 'Vieneto kaina', line_amount: 'Eilutės vertė', currency: 'Valiuta', net_weight: 'Neto masė',
  gross_weight: 'Bruto masė', package_count: 'Pakuočių skaičius', package_type: 'Pakuotės tipas',
  total_amount: 'Sąskaitos prekių suma', incoterm: 'Pristatymo sąlygos', incoterm_place: 'Pristatymo vieta',
  chargeable_weight: 'Apmokestinamasis svoris (ne bruto)', exporter: 'Eksportuotojas', consignee: 'Gavėjas',
  seller: 'Pardavėjas', buyer: 'Pirkėjas', shipper: 'Siuntėjas', vehicle: 'Transportas', mass_unit: 'Masės vienetas',
};
const kinds: Record<string, string> = { invoice: 'Sąskaita', packing_list: 'Įpakavimo lapas', cmr: 'CMR', awb: 'Oro važtaraštis',
  quality_certificate: 'Kokybės sertifikatas', origin_certificate: 'Kilmės sertifikatas', veterinary_certificate: 'Veterinarinis sertifikatas', other: 'Kitas dokumentas' };
const statuses: Record<string, string> = { proposed: 'Pasiūlyta — patikrinkite', not_found: 'Nerasta — TODO', conflict: 'Prieštaravimas',
  ambiguous: 'Keli galimi ryšiai', unassigned: 'Nepriskirta', invoice: 'Sąskaita', linked: 'Siūlomas ryšys' };
const cell = { border: '1px solid #94a3b8', padding: 8, verticalAlign: 'top' as const };
const button = { background: '#075985', color: '#fff', border: '1px solid #075985', borderRadius: 4, padding: '8px 12px', cursor: 'pointer' };

export default function DocumentCrossDocument({ draftId, contextVersion, onImport, onPacking }: {
  draftId: number; contextVersion: string; onImport: (value: any) => void; onPacking?: (value:any) => boolean;
}) {
  const [response, setResponse] = useState<any>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [linksChanged, setLinksChanged] = useState(false);
  const [linkSnapshot,setLinkSnapshot]=useState<any>(null);
  const [targets, setTargets] = useState<Record<string, string>>({});
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>({});
  const generation = useRef(0), controller = useRef<AbortController | null>(null), identity = useRef(draftId);
  const currentContext = useRef(contextVersion);
  if (currentContext.current !== contextVersion) { currentContext.current = contextVersion; generation.current++; controller.current?.abort(); }
  useEffect(() => { setBusy(false); return () => { generation.current++; controller.current?.abort(); }; }, [contextVersion]);
  const value = response?.context === contextVersion ? response.value : null;
  const result = value?.reconciliation;
  const taskGroups = Array.from((result?.tasks || []).reduce((groups: Map<string, any>, task: any) => {
    const key = `${task.code}:${(task.fields || []).join(',')}`;
    const current = groups.get(key);
    groups.set(key, current ? { ...current, count: current.count + 1 } : { ...task, count: 1 });
    return groups;
  }, new Map<string, any>()).values()) as any[];
  function supportingLines(documentId: string) {
    const anchor = (row: any) => row.references.find((ref: any) => ref.kind === 'package') || row.references[0];
    return (result?.original_lines || []).filter((row: any) => row.logical_document_id === documentId).sort((a: any, b: any) => {
      const left = anchor(a), right = anchor(b);
      return (left?.evidence.page || 0) - (right?.evidence.page || 0)
        || String(left?.value || '').localeCompare(String(right?.value || ''), 'lt', { numeric: true });
    });
  }
  async function load() {
    if (busy || identity.current !== draftId) return;
    const token = ++generation.current, context = contextVersion;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    setBusy(true); setError('');
    try {
      const data = await api(`/api/admin/order_drafts/${draftId}/document_register/reconciliation`, { signal: abort.signal });
      if (token !== generation.current || abort.signal.aborted) return;
      if (data?.scope !== 'document_register_reconciliation' || data.draft_id !== draftId
          || data.changed !== false || data.can_send !== false || data.can_apply !== false
          || data.ready_for_submission !== false || !Array.isArray(data.reconciliation?.goods)
          || !Array.isArray(data.reconciliation?.tasks) || !Array.isArray(data.suggested_lines)) throw new Error('Neatitinkantis duomenų atsakymas.');
      const questions = data.export_origin_questions;
      if (questions != null && (questions.scope !== 'export_origin_questions' || questions.contract_version !== 1
          || questions.can_send !== false || questions.changed !== false || !Array.isArray(questions.questions)
          || questions.questions.length > 120 || questions.questions.some((question: any) =>
            typeof question.question_id !== 'string' || typeof question.question !== 'string'
            || question.question.length > 2000 || question.origin !== null || question.can_send !== false
            || typeof question.requires_export_confirmation !== 'boolean'))) throw new Error('Neatitinkantis klausimų atsakymas.');
      setResponse({ context, value: data }); setLinksChanged(false); setTargets({}); setConfirmed({});
    } catch (cause: any) {
      if (token === generation.current && !abort.signal.aborted) { setResponse(null); setError(cause.status === 409
        ? 'Dokumentai pasikeitė. Atnaujinkite peržiūrą; ankstesni sprendimai išsaugoti.'
        : 'Duomenų sujungimo peržiūra nepasiekiama. Patikrinkite seansą ir atnaujinkite.'); }
    } finally { if (token === generation.current) setBusy(false); }
  }
  function source(evidence: any) {
    return <span><a href={`/api/admin/draft_documents/${evidence.document_id}/download`} target="_blank" rel="noopener noreferrer">Originalas · {evidence.page} psl.</a>{' '}<q style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{evidence.raw_value}</q></span>;
  }
  async function computeLayout(documentId: number) {
    if (!value || busy) return;
    const token = ++generation.current, context = contextVersion;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    setBusy(true); setError('');
    try {
      const data = await api(`/api/admin/order_drafts/${draftId}/document_register/reconciliation/layout`, {
        method: 'POST', signal: abort.signal, headers: { 'X-Document-Register-Action': 'layout' },
        body: JSON.stringify({ document_id: documentId, expected_registry_revision: value.registry_revision,
          expected_source_fingerprint: value.source_fingerprint }) });
      if (token !== generation.current || abort.signal.aborted) return;
      if (data.scope !== 'document_register_reconciliation' || data.draft_id !== draftId
          || data.changed !== false || data.can_apply !== false || data.can_send !== false) throw new Error('Neatitinkanti peržiūra');
      setResponse({ context, value: data }); setLinksChanged(false); setTargets({}); setConfirmed({});
    } catch (cause: any) {
      if (token === generation.current && !abort.signal.aborted) setError('Koordinatinio nuskaitymo nepavyko susieti su dabartiniu tekstu. Ankstesni duomenys išsaugoti; patikrinkite originalą.');
    } finally { if (token === generation.current) setBusy(false); }
  }
  function importIntoSaved(row: any) {
    const target = value?.saved_goods?.lines.find((line: any) => line.line_id === targets[row.invoice_line_id]
      && line.logical_document_id === row.logical_document_id);
    if (linksChanged || !target || !confirmed[row.invoice_line_id]) return;
    const candidate = { ...target, field_provenance: { ...target.field_provenance }, manual_reason: null };
    const allowed = ['description', 'quantity', 'unit', 'line_amount', 'currency', 'origin', 'hs_code', 'net_weight', 'gross_weight'];
    for (const name of allowed) {
      const field = row.fields[name];
      if (field?.state !== 'proposed' || field.value == null || !field.observations.length) continue;
      if (['net_weight', 'gross_weight'].includes(name) && row.fields.mass_unit?.value !== 'kg') continue;
      candidate[name] = field.value;
      const evidence = field.observations[0].evidence;
      candidate.field_provenance[name] = { document_id: evidence.document_id, page: evidence.page,
        start: evidence.start, end: evidence.end, raw_value: evidence.raw_value };
    }
    if (candidate.net_weight != null || candidate.gross_weight != null) candidate.mass_unit = 'kg';
    onImport({ lines: [candidate], invoice_totals: [], source_fingerprint: value.source_fingerprint,
      registry_revision: value.registry_revision, goods_revision: value.goods_revision });
  }
  return <section aria-label="Duomenų sujungimas iš dokumentų" style={{ margin: '16px 0', padding: 14, border: '2px solid #075985', background: '#eaf2f8', color: '#202a30' }}>
    <h4>Duomenys iš sąskaitos, įpakavimo lapo ir transporto dokumentų</h4>
    <p>Palyginkite šaltinius. Prieštaringos reikšmės ir nepriskirtos prekės lieka matomos; pasiūlymai nepakeičia išsaugotų sprendimų.</p>
    <DocumentLinks draftId={draftId} contextVersion={contextVersion} onChanged={() => setLinksChanged(true)} onSnapshot={data=>setLinkSnapshot({context:contextVersion,value:data})} />
    {linksChanged ? <p role="status">Dokumentų ryšys pakeistas. Sutikrinkite dokumentų duomenis iš naujo prieš įkeldami pasiūlymus; jūsų darbo įvestis nepakeista.</p> : null}
    <button type="button" style={button} disabled={busy || identity.current !== draftId} onClick={load}>{busy ? 'P.3. Sutikrinami dokumentai…' : 'P.3. Sutikrinti dokumentų duomenis'}</button>
    {error ? <p role="alert" style={{ color: '#991b1b' }}>{error}</p> : null}
    {value ? <>
      {!value.source_current ? <p role="alert">Pirmiausia patvirtinkite aktualų dokumentų registrą. Ankstesniais šaltiniais duomenys nejungiami.</p> : null}
      <p>Rasta prekių pasiūlymų: {result.goods.length}. Peržiūros užduočių: {result.tasks.length}. Prieštaravimų: {result.conflicts.length}.</p>
      {(value.invoice_total_reviews || []).map((review:any,index:number)=><section key={review.logical_document_id || index} style={{background:'#fff',color:'#202a30',border:'1px solid #9aa8b1',padding:12,marginTop:12}} aria-label="Bendra INV prekių suma">
        <h4>Bendra INV prekių suma</h4>
        {review.fields?.total_amount?<p><strong>{review.fields.total_amount.value} {review.fields.currency?.value || 'Valiuta TODO'}</strong> — {source(review.fields.total_amount.evidence)}</p>:<p>TODO — patikima bendra prekių suma nenustatyta. Esama išsaugota suma nekeičiama.</p>}
        {review.warnings?.some((warning:any)=>warning.code==='invoice_total_low_confidence_corroborated')?<p role="status">Sumos OCR patikimumas mažesnis; pasiūlymas papildomai sutikrintas su atskirai spausdinta galutine suma ir visomis perskaitytomis prekių eilučių sumomis. Patikrinkite originalą prieš išsaugodami.</p>:null}
        {review.blocked?<p role="alert">Rastas sumos, valiutos arba dokumento struktūros prieštaravimas. Automatinis šios sumos perkėlimas užblokuotas.</p>:null}
        <p>Tai pasiūlymas peržiūrai. Mokėtina suma su mokesčiais nėra automatiškai laikoma prekių suma; vieneto kainos netikrinamos.</p>
      </section>)}
      {onPacking?<PackingReview links={linkSnapshot?.context===contextVersion?linkSnapshot.value:null} value={value} onAssign={onPacking} draftId={draftId} blocked={busy||linksChanged||!value.source_current}/>:null}
      {value.source_current && value.export_origin_questions ? <section aria-label="Klausimai klientui dėl prekių kilmės" style={{ background: '#fff', border: '1px solid #9aa8b1', padding: 12, marginTop: 12 }}>
        <h4>Automatiškai parengti klausimai dėl eksporto prekių kilmės</h4>
        <p>Kilmė nespėjama pagal pardavėjo, siuntėjo ar pakrovimo šalį. Tai aktualių šaltinių klausimų projektai peržiūrai; laiškas nesiunčiamas, deklaracija ir jūsų įvestis nekeičiamos.</p>
        {value.export_origin_questions.export_context === 'unconfirmed' ? <p role="status">Eksporto kontekstas dar nepatvirtintas. Klausimai parengti eksporto atvejui — prieš naudojant patikrinkite deklaracijos paskirtį.</p> : null}
        {value.export_origin_questions.questions.map((question: any, index: number) => <article key={question.question_id} style={{ borderTop: '1px solid #9aa8b1', marginTop: 10, paddingTop: 10 }}>
          <strong>Klausimas {index + 1} · INV {question.invoice_number || 'numeris dar TODO'} · originalo {question.page_start}–{question.page_end} puslapiai</strong>
          <label style={{ display: 'block', marginTop: 8 }}>Parengtas klausimas klientui
            <textarea readOnly value={question.question} rows={6} style={{ display: 'block', width: '100%', boxSizing: 'border-box', background: '#fff', color: '#202a30', border: '1px solid #9aa8b1', padding: 8 }} /></label>
          {question.question_kind === 'origin_document_review'
            ? <p>Kilmės dokumento ryšys ir aktualumas: TODO — reikia peržiūros. Šis klausimas skirtas dokumento ryšiui ir aktualumui patikrinti; jis nereiškia, kad prekės kilmė nenustatyta.</p>
            : <p>Kilmė: TODO — reikia kliento atsakymo. Atsakymą sutikrinkite su konkrečia preke per esamą prekių registro ir atsakymų peržiūrą; klausimo tekstas pats kilmės nepatvirtina.</p>}
        </article>)}
        {!value.export_origin_questions.questions.length ? <p>Šiuose aktualiuose pasiūlymuose neatsakytų kilmės klausimų nėra. Neatpažintos prekės, neperžiūrėti dokumentai ir prieštaravimai lieka atskiros TODO užduotys.</p> : null}
      </section> : null}
      {(value.registry_documents || []).some((doc: any) => !doc.confirmed) ? <p role="status" style={{ background: '#fef3c7', padding: 10 }}>
        Neužbaigta dokumentų peržiūra: {(value.registry_documents || []).filter((doc: any) => !doc.confirmed).map((doc: any) => `${kinds[doc.document_kind] || 'Dokumentas'} (${doc.page_start}–${doc.page_end} psl.)`).join(', ')}.
        Jų nežinomi rekvizitai lieka TODO; šie dokumentai automatiškai nejungiami.
      </p> : null}
      {result.original_documents.map((doc: any) => <details key={doc.logical_document_id} style={{ marginTop: 8 }}>
        <summary>{kinds[doc.document_kind] || 'Dokumentas'} · {doc.page_start}–{doc.page_end} psl.</summary>
        {Object.entries(doc.fields || {}).map(([name, observation]: [string, any]) => <p key={name}><strong>{labels[name] || name}:</strong> {String(observation.value ?? 'TODO')} — {source(observation.evidence)}</p>)}
        {!Object.keys(doc.fields || {}).length ? <p>Aiškiai pažymėtų bendrų laukų nerasta. Tai nereiškia, kad originale jų nėra.</p> : null}
        {doc.document_kind !== 'invoice' && result.original_lines.some((line: any) => line.logical_document_id === doc.logical_document_id) ? <details>
          <summary>Nuskaitytos įpakavimo / transporto eilutės ({result.original_lines.filter((line: any) => line.logical_document_id === doc.logical_document_id).length})</summary>
          <p>Eilučių ryšį su sąskaitos preke reikia patikrinti. Nepatvirtintas masės vienetas ir keli galimi skaičiai nesumuojami.</p>
          <div style={{ overflowX: 'auto' }}><table style={{ borderCollapse: 'collapse', background: '#fff' }}><thead><tr><th style={cell}>Žyma</th><th style={cell}>Neto</th><th style={cell}>Bruto</th><th style={cell}>Masės vienetas</th><th style={cell}>Šaltinis</th></tr></thead>
            <tbody>{supportingLines(doc.logical_document_id).map((line: any) => <tr key={line.line_id}>
              <th scope="row" style={cell}>{line.references.map((ref: any) => typeof ref.value === 'string' ? ref.value : '').filter(Boolean).join(' · ') || 'Žyma nenustatyta'}</th>
              <td style={cell}>{line.fields.net_weight?.value ?? 'TODO — neaišku'}</td><td style={cell}>{line.fields.gross_weight?.value ?? 'TODO — neaišku'}</td>
              <td style={cell}>{line.fields.mass_unit?.value || 'TODO — patikrinti originale'}</td>
              <td style={cell}>{Object.entries(line.fields).filter(([name]) => ['net_weight', 'gross_weight'].includes(name)).map(([name, field]: [string, any]) => <p key={name}>{source(field.evidence)}</p>)}</td>
            </tr>)}</tbody></table></div>
        </details> : null}
        {['invoice', 'packing_list'].includes(doc.document_kind) ? <p><button type="button" style={button} disabled={busy} onClick={() => computeLayout(doc.document_id)}>Patikrinti skenuotos lentelės stulpelius</button>{' '}Originalas ir išsaugoti sprendimai išlieka. Vietinis nuskaitymas gali užtrukti iki minutės.</p> : null}
      </details>)}
      {result.goods.map((row: any, index: number) => <details key={row.invoice_line_id} open style={{ marginTop: 12 }}>
        <summary>Prekė {index + 1} · {row.fields.description?.value || 'Aprašymas nenustatytas'}</summary>
        <div style={{ overflowX: 'auto' }}><table style={{ borderCollapse: 'collapse', width: '100%', background: '#fff' }}>
          <thead><tr><th style={cell}>Laukas</th><th style={cell}>Reikšmė</th><th style={cell}>Būsena ir šaltiniai</th></tr></thead>
          <tbody>{Object.entries(row.fields).filter(([name]) => name !== 'unit_price').map(([name, field]: [string, any]) => <tr key={name} style={{ background: field.state === 'conflict' ? '#fee2e2' : field.state === 'not_found' ? '#fef3c7' : '#fff' }}>
            <th scope="row" style={cell}>{labels[name] || name}</th><td style={cell}>{field.value == null ? '—' : String(field.value)}</td>
            <td style={cell}>{statuses[field.state] || 'Reikia peržiūros'}{field.observations.map((observation: any, i: number) => <p key={i}>{source(observation.evidence)}</p>)}</td>
          </tr>)}</tbody></table></div>
        {(value.saved_goods?.lines || []).some((line: any) => line.logical_document_id === row.logical_document_id) ? <div style={{ padding: 10, background: '#eaf2f8' }}>
          <label>Susieti su išsaugota tos sąskaitos preke: <select aria-label={`Pasiūlymo ${index + 1} darbo eilutė`} value={targets[row.invoice_line_id] || ''}
            onChange={event => { setTargets({ ...targets, [row.invoice_line_id]: event.target.value }); setConfirmed({ ...confirmed, [row.invoice_line_id]: false }); }}>
            <option value="">Pasirinkite patikrinę originalą</option>{value.saved_goods.lines.filter((line: any) => line.logical_document_id === row.logical_document_id)
              .map((line: any) => <option key={line.line_id} value={line.line_id}>{line.description}</option>)}
          </select></label>
          <p><label><input type="checkbox" checked={!!confirmed[row.invoice_line_id]} onChange={event => setConfirmed({ ...confirmed, [row.invoice_line_id]: event.target.checked })} /> Patikrinau, kad tai ta pati prekė.</label></p>
          <button type="button" style={button} disabled={linksChanged || !targets[row.invoice_line_id] || !confirmed[row.invoice_line_id]} onClick={() => importIntoSaved(row)}>Papildyti tik tuščius darbo laukus</button>
          <p>Skirtingos esamos reikšmės išliks. Nauji laukai dar neišsaugoti ir reikalauja jūsų pagrindimo.</p>
        </div> : null}
      </details>)}
      {!result.goods.length ? <p>Patikimai perskaitomų sąskaitos eilučių pasiūlymų nerasta. Išsaugotos darbo eilutės paliktos; jų ir originalų patikrą tęskite registre.</p> : null}
      {result.tasks.length ? <aside aria-label="Trūkstami ir prieštaringi duomenys" style={{ padding: 10, background: '#fef3c7', marginTop: 12 }}>
        <strong>Vienas siuntos peržiūros sąrašas</strong><ul>{taskGroups.map((task: any) => <li key={`${task.code}:${(task.fields || []).join(',')}`}>{(task.fields || []).length
          ? `Patikrinkite: ${(task.fields || []).map((name: string) => labels[name] || name).join(', ')}`
          : task.code.startsWith('line_') ? 'Patikrinkite įpakavimo ar transporto eilučių ryšį su sąskaitos preke.'
            : 'Patikrinkite dokumento ryšį su sąskaita.'}{task.count > 1 ? ` Įrašų: ${task.count}.` : ''}</li>)}</ul>
        <p>Nežinomi duomenys nepakeičiami nuliu. Klientui automatiškai niekas nesiunčiama.</p>
      </aside> : null}
      {value.warnings.length ? <p role="status">Dalis lentelių, vienetų arba ryšių nepatvirtinta — TODO. Skaičius be patvirtinto masės vieneto nekeliamas į masės lauką. Patikrinkite originalus; automatinis susiejimas pagal vien aprašymą neatliekamas.</p> : null}
      {value.warnings.some((warning: any) => warning.code === 'layout_mass_unit_unknown') ? <p role="alert" style={{ background: '#fef3c7', padding: 10 }}>Įpakavimo lentelės svoriai rasti, bet jų vieneto OCR nepatikimas. Neaiškius skaičius ir paskutinės eilutės reikšmes patikrinkite originale; automatinė svorių suma nepatvirtinta.</p> : null}
      <button type="button" style={{ ...button, marginTop: 12 }} disabled={linksChanged || !value.source_current || !value.suggested_lines.length} onClick={() => onImport({ lines: value.suggested_lines, invoice_totals: value.invoice_totals,
        source_fingerprint: value.source_fingerprint, registry_revision: value.registry_revision, goods_revision: value.goods_revision })}>Įkelti pasiūlymus į neišsaugotas darbo eilutes</button>
      <p>Įkėlus būtina patikrinti originalus, nurodyti pagrindimą ir išsaugoti. Deklaracija keičiama atskiru „Apply“ veiksmu.</p>
      <DocumentReconciliationJobs draftId={draftId} contextVersion={`${contextVersion}:${value.source_fingerprint}:${value.registry_revision}:${value.goods_revision}:${value.reconciliation.proposal_fingerprint}`} />
      <DocumentReconciliationAnswers draftId={draftId} contextVersion={`${contextVersion}:${value.source_fingerprint}:${value.registry_revision}:${value.goods_revision}:${value.reconciliation.proposal_fingerprint}`} />
    </> : null}
  </section>;
}
