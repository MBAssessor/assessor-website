import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { orderRegisterDocuments } from '../../documentRegisterOrder.js';
import DocumentOriginalPreview from './DocumentOriginalPreview';
import { documentKindLabel, documentRegisterDownloadUrl, documentDateRoleLabel, documentRegisterIssueLabel } from '../../documentRegisterPreview.js';
import { initializeRegisterDocuments, newRegisterDocument, updateRegisterDocument, splitRegisterDocument, mergeRegisterDocuments,
  registerKinds, registerFields, registerSaveRequest, registerReviewErrors, registerPageText, registerPendingRequest, registerPendingFailure, registerOperationReceiptMatches } from '../../documentRegisterEditor.js';

const input = { padding: 8, background: '#fff', color: '#202a30', border: '1px solid #64748b', borderRadius: 3, maxWidth: '100%' };
const button = { ...input, background: '#075985', color: '#fff', cursor: 'pointer', fontWeight: 700 };
const labels = { document_number: 'Numeris', issue_date: 'Išdavimo data', document_date: 'Dokumento data', issuer: 'Išdavėjas' };
const uuid = () => crypto.randomUUID();

export default function DocumentRegisterEditor({ draftId, preview, stale = false, documents = [], onDirtyChange = undefined, onRegistryChange = undefined }) {
  const [server, setServer] = useState<any>(null), [rows, setRows] = useState<any[]>([]);
  const [dirty, setDirty] = useState(false), [busy, setBusy] = useState(false), [reviewed, setReviewed] = useState(false);
  const [reason, setReason] = useState(''), [notice, setNotice] = useState(''), [error, setError] = useState('');
  const [selected, setSelected] = useState(''), [fileId, setFileId] = useState(''), [splitPage, setSplitPage] = useState(1);
  const [editingPreview, setEditingPreview] = useState(preview);
  const pending = useRef<any>(null);
  const [pendingState, setPendingState] = useState<any>(null);
  const emptyInvoice = () => ({ total_amount: '', currency: '', invoice_date: '', manual_reason: '', original_checked: false });
  const [invoiceFacts, setInvoiceFacts] = useState(emptyInvoice);
  const invoiceDirty = Object.entries(invoiceFacts).some(([key, value]) => key === 'original_checked' ? value === true : !!value);
  const sourceStale = stale || editingPreview.source_fingerprint !== preview.source_fingerprint;
  const operation = useRef({ sequence: 0, controller: null as AbortController | null });
  const identity = `${draftId}:${preview.source_fingerprint}:${stale}`;
  const identityRef = useRef(identity);
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  useEffect(() => () => { onDirtyChange?.(false); }, [onDirtyChange]);
  // Invalidate network completions at render time, before an effect clears old state.
  if (identityRef.current !== identity) { identityRef.current = identity; operation.current.sequence++; operation.current.controller?.abort(); }
  const base = `/api/admin/order_drafts/${draftId}/document_register`;
  function begin() {
    operation.current.controller?.abort();
    const controller = new AbortController(), sequence = ++operation.current.sequence;
    operation.current.controller = controller;
    return { signal: controller.signal, current: () => !controller.signal.aborted && sequence === operation.current.sequence && identity === identityRef.current };
  }
  function showFailure(cause) {
    setError(cause?.status === 409 ? 'Konfliktas: registro versija arba originalų nuskaitymas pasikeitė. Jūsų pataisymai palikti. Palyginkite ir atnaujinkite registrą prieš kartodami.'
      : cause?.status === 401 || cause?.status === 403 ? 'Neturite teisių arba seansas pasibaigė.'
        : cause?.status === 422 ? 'Serveris nepriėmė dokumentų ribų ar rekvizitų. Patikrinkite šaltinius ir rankinių pakeitimų paaiškinimus.'
          : cause instanceof Error && !cause?.status && cause.name !== 'TypeError' ? cause.message : 'Veiksmas nepatvirtintas. Pataisymai palikti; prieš kartodami patikrinkite išsaugotą istoriją.');
  }
  function install(value) {
    if (!value || !Number.isInteger(value.revision) || !Array.isArray(value.documents) || !Array.isArray(value.history)
      || typeof value.source_current !== 'boolean' || value.source_fingerprint !== preview.source_fingerprint) throw new Error('Registro šaltiniai pasikeitė. Atnaujinkite pasiūlymus.');
    setEditingPreview(preview); setServer(value); setRows(value.documents); setDirty(false); setReviewed(false); setReason(''); setInvoiceFacts(emptyInvoice());
    setSelected(orderRegisterDocuments(value.documents)[0]?.logical_id || '');
  }
  async function load(ask = true) {
    if (pending.current) { setError('Ankstesnio veiksmo baigtis nežinoma. Pirmiausia pakartokite tą pačią užklausą; naujas išsaugojimas ar „2.2. Perkelti patvirtintus rekvizitus“ neleidžiamas.'); return; }
    if (stale) { setError('Pirmiausia atnaujinkite dokumentų pasiūlymus. Jūsų įrašai palikti palyginimui.'); return; }
    if (ask && (dirty || invoiceDirty) && !window.confirm('Neišsaugoti pakeitimai bus pakeisti serverio versija. Tęsti?')) return;
    const task = begin(); setBusy(true); setError('');
    try { const value = await api(`${base}/reviews`, { signal: task.signal }); if (task.current()) install(value); }
    catch (cause) { if (task.current()) showFailure(cause); }
    finally { if (task.current()) setBusy(false); }
  }
  useEffect(() => {
    load(false);
    return () => { operation.current.sequence++; operation.current.controller?.abort(); };
  }, [draftId]);
  useEffect(() => {
    if (sourceStale) { setReviewed(false); setInvoiceFacts(value => ({ ...value, original_checked: false })); setBusy(false); setNotice('Šaltinis pasikeitė. Jūsų pataisymai išsaugoti šiame lange palyginimui; išsaugojimas ir „2.2. Perkelti patvirtintus rekvizitus“ užblokuoti. Atnaujinę pasiūlymus aiškiai pasirinkite registro perkrovimą.'); }
  }, [identity, sourceStale]);
  useEffect(() => {
    const warn = event => { if (dirty || invoiceDirty || pending.current) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, invoiceDirty]);
  function edit(next) { setRows(next); setDirty(true); setReviewed(false); setError(''); setInvoiceFacts(value => ({ ...value, original_checked: false })); }
  function change(id, field, value) {
    try { edit(rows.map(row => row.logical_id === id ? updateRegisterDocument(row, field, value) : row)); }
    catch (cause) { showFailure(cause); }
  }
  async function save() {
    if (pending.current) { if (pending.current.action === 'review') await sendPending(); return; }
    if (sourceStale) return;
    let payload;
    try { payload = registerSaveRequest({ rows, revision: server?.revision, fingerprint: preview.source_fingerprint, reviewed, reason, requestId: uuid() }); }
    catch (cause) { showFailure(cause); return; }
    pending.current = registerPendingRequest('review', payload); setPendingState(pending.current); await sendPending();
  }
  async function apply() {
    if (pending.current) { if (pending.current.action === 'apply') await sendPending(); return; }
    if (sourceStale) return;
    if (dirty || !reviewed || !server?.can_apply || !server?.source_current) return;
    const ids = rows.filter(row => row.confirmed).map(row => row.logical_id);
    if (!ids.length) { setError('Pasirinkite ir išsaugokite bent vieną patvirtintą dokumentą.'); return; }
    if (!window.confirm(`Perkelti ${ids.length} patvirtintų dokumentų rekvizitus į parengimą? Tai nepateikia deklaracijos muitinei.`)) return;
    let invoiceConfirmation;
    if (invoiceFacts.original_checked) {
      const invoices = rows.filter(row => ['invoice', 'proforma_invoice'].includes(row.document_kind));
      const row = invoices.length === 1 ? invoices[0] : null;
      const file = row && editingPreview.files.find(item => item.document_id === row.document_id && item.state === 'available');
      if (!row?.confirmed || !ids.includes(row.logical_id) || !file
          || !/^[0-9]{1,16}(\.[0-9]{1,6})?$/.test(invoiceFacts.total_amount)
          || !/^[A-Z]{3}$/.test(invoiceFacts.currency) || !/^\d{4}-\d{2}-\d{2}$/.test(invoiceFacts.invoice_date)
          || row.document_date_role !== 'issue' || row.document_date !== invoiceFacts.invoice_date
          || invoiceFacts.manual_reason.trim().length < 3) {
        setError('Užsakymo sąskaitai būtina viena patvirtinta loginė sąskaita, tikra bendra suma, valiuta, išdavimo data ir paaiškinimas pagal originalą.'); return;
      }
      invoiceConfirmation = { logical_id: row.logical_id, document_id: row.document_id, source_sha256: file.sha256,
        page_start: row.page_start, page_end: row.page_end, ...invoiceFacts };
    }
    pending.current = registerPendingRequest('apply', { request_id: uuid(), expected_source_fingerprint: preview.source_fingerprint,
      expected_revision: server.revision, reviewed: true, logical_ids: ids,
      ...(invoiceConfirmation ? { invoice_confirmation: invoiceConfirmation } : {}) });
    setPendingState(pending.current); await sendPending();
  }
  async function sendPending() {
    let exact = pending.current;
    if (!exact) return;
    // A second invocation can race the first response (for example immediately
    // after source invalidation). Mark it uncertain before aborting anything.
    if (exact.attempted) exact = registerPendingFailure(exact, undefined, true);
    exact = Object.freeze({ ...exact, attempted: true });
    pending.current = exact; setPendingState(exact);
    const task = begin(); setBusy(true); setError('');
    let acknowledged = false;
    try {
      const acknowledgement = await api(`${base}/${exact.action === 'review' ? 'reviews' : 'apply'}`, { method: 'POST', signal: task.signal,
        headers: { 'X-Document-Register-Action': exact.action }, body: exact.body });
      if (!task.current()) return;
      if (!registerOperationReceiptMatches(exact, acknowledgement)) throw new Error('Veiksmo kvitas nepatvirtintas. Pakartokite tą pačią užklausą.');
      acknowledged = true;
      onRegistryChange?.();
      const value = await api(`${base}/reviews`, { signal: task.signal });
      if (!task.current()) return;
      // A definitive mutation acknowledgement plus a fresh history read settles
      // this request. If the source changed, retain human edits for comparison.
      if (!stale && value?.source_fingerprint === preview.source_fingerprint) install(value);
      else { setServer(value); setNotice('Veiksmas patvirtintas, tačiau šaltinis pasikeitė. Pataisymai palikti palyginimui; atnaujinkite pasiūlymus.'); }
      pending.current = null; setPendingState(null);
      setNotice(exact.action === 'review' ? `Patvirtinta registro versija ${value.revision}. Audito kvitas istorijoje.` : '„2.2. Perkelti patvirtintus rekvizitus“ patvirtintas. Patikrinkite parengimo duomenis ir istoriją.');
    } catch (cause: any) {
      // Include aborted/raced requests: source invalidation can hide a response
      // after the server already committed. Preserve exactly the same request.
      if (pending.current?.requestId === exact.requestId) {
        pending.current = registerPendingFailure(pending.current, cause, acknowledged);
        setPendingState(pending.current);
      }
      if (task.current()) {
        showFailure(cause);
      }
    }
    finally {
      if (task.current()) setBusy(false);
      else if (pending.current?.requestId === exact.requestId) {
        pending.current = registerPendingFailure(pending.current, undefined, true);
        setPendingState(pending.current);
      }
    }
  }
  const active = rows.find(row => row.logical_id === selected);
  const sourceDocument = active && documents.find(doc => doc.id === active.document_id);
  const file = active && editingPreview.files.find(item => item.document_id === active.document_id);
  const sourceText = !sourceStale && file?.state === 'available' && sourceDocument?.sha256 === file.sha256
    && sourceDocument?.extracted_fields?._source?.review?.source_sha256 === file.sha256
    ? sourceDocument.extracted_fields._source.review : null;
  const pages = active ? registerPageText(sourceText, active.page_start, active.page_end) : [];
  const errors = registerReviewErrors(rows);
  const locked = busy || sourceStale || !!pendingState;
  function proposalsFor(row) {
    const source = editingPreview.files.find(item => item.document_id === row.document_id);
    return (source?.analysis?.documents || []).filter(item => item.document_kind === row.document_kind
      && item.page_start >= row.page_start && item.page_end <= row.page_end)
      .flatMap(item => item.field_candidates || []).filter(item => ['document_date', 'issuer'].includes(item.field_name)).slice(0, 8);
  }
  useWorkWindowGuard({dirty: dirty || invoiceDirty || !!reason.trim() || reviewed, pending: !!pending.current, busy: busy && !!pending.current, label: 'Dokumentų registras'});
  return <section aria-label="Dokumentų registro redagavimas" style={{ borderTop: '3px solid #075985', marginTop: 24, paddingTop: 16 }}>
    <h3>Dokumentų registras — žmogaus peržiūra</h3>
    <p>Keičiamos dokumentų ribos ir rekvizitai. Originalai išsaugomi. Išsaugojimas pats savaime neperkelia duomenų į parengimą.</p>
    <p role="status" aria-live="polite">{busy ? 'Vykdomas registro veiksmas…' : notice}</p>
    {error && <p role="alert" style={{ background: '#fee2e2', color: '#991b1b', padding: 12 }}>{error}</p>}
    {sourceStale && <p role="alert" style={{ background: '#fef3c7', color: '#854d0e', padding: 12 }}>Šaltinis pasikeitė. Ankstesni žmogaus įrašai palikti palyginimui. Išsaugojimas ir „2.2. Perkelti patvirtintus rekvizitus“ užblokuoti; atnaujinkite pasiūlymus, tada pasirinkite registro perkrovimą.</p>}
    {sourceStale && rows.length > 0 && <details><summary>Palikti įrašai kopijavimui ir palyginimui</summary><pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', userSelect: 'text' }}>{JSON.stringify(rows, null, 2)}</pre></details>}
    {pendingState && <div role="alert" style={{ background: '#fef3c7', color: '#854d0e', padding: 12 }}>
      <p>Ankstesnio veiksmo baigtį reikia patvirtinti. Naujos operacijos ir redagavimas užblokuoti. Užklausa: {pendingState.requestId}.</p>
      {pendingState.uncertain && <p>Prarastas atsakymas gali reikšti jau įvykdytą veiksmą. Net vėlesnis konfliktas ar teisių klaida šios užklausos neatšaukia. Jei seansas pasibaigė, prisijunkite kitame skirtuke ir grįžę kartokite tą pačią užklausą.</p>}
      <button type="button" style={button} disabled={busy} onClick={sendPending}>R1. Patikrinti ankstesnės užklausos baigtį</button>
    </div>}
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
      <button style={button} disabled={busy || stale || !!pendingState} onClick={() => load()}>1.2. Atnaujinti išsaugotą registrą{sourceStale ? ' (pakeisti paliktus įrašus)' : ''}</button>
      <button style={button} disabled={locked || !server || rows.length > 0} onClick={() => {
        const next = initializeRegisterDocuments(preview, uuid);
        if (!next.length) { setNotice('Automatinių dokumentų pasiūlymų nėra. Peržiūrėkite originalą ir naudokite „1.4. Pridėti dokumentą rankiniu būdu“; puslapių ribas nurodykite laukuose „Nuo puslapio“ ir „Iki puslapio (imtinai)“.'); return; }
        setNotice(''); edit(next); setSelected(orderRegisterDocuments(next)[0]?.logical_id || '');
      }}>1.3. Pradėti registrą iš pasiūlymų</button>
      <label>Originalas naujam dokumentui <select style={input} value={fileId} onChange={event => setFileId(event.target.value)} disabled={locked}>
        <option value="">Pasirinkite failą</option>{preview.files.filter(item => item.state === 'available').map(item => <option key={item.document_id} value={item.document_id}>{item.filename}</option>)}
      </select></label>
      <button style={button} disabled={locked || !server || !fileId || rows.length >= 60} onClick={() => {
        const row = newRegisterDocument(Number(fileId), uuid); edit([...rows, row]); setSelected(row.logical_id);
      }}>1.4. Pridėti dokumentą rankiniu būdu</button>
    </div>
    {server?.revision > 0 && !server.source_current && <p role="alert" style={{ color: '#854d0e' }}>Išsaugota versija turi ankstesnio nuskaitymo šaltinius. Iš naujo patikrinkite visas ribas ir rekvizitus; „2.2. Perkelti patvirtintus rekvizitus“ užblokuotas.</p>}
    <p>Dokumentų eilė: transporto dokumentai → sąskaitos → pakavimo lapai → sertifikatai → kiti / TODO. Originalo puslapiai nepernumeruojami.</p>
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 420px), 1fr))', gap: 18, marginTop: 16 }}>
      <div aria-label="Surikiuoti dokumentai" style={{ maxHeight: '78vh', overflow: 'auto', paddingRight: 6 }}>{orderRegisterDocuments(rows).map((row, index) => <article key={row.logical_id} style={{ border: `2px solid ${selected === row.logical_id ? '#075985' : '#c3ccd2'}`, borderRadius: 4, padding: 12, marginBottom: 12, background: '#fff' }}>
        <button type="button" style={{ ...button, marginBottom: 10 }} onClick={() => { setSelected(row.logical_id); setSplitPage(row.page_start); }}>1.5. Rodyti dokumento šaltinį — originalas {row.document_id}, p. {row.page_start}–{row.page_end}</button>
        <p style={{ overflowWrap: 'anywhere' }}>{editingPreview.files.find(item => item.document_id === row.document_id)?.filename || `Originalas ${row.document_id}`}</p>
        <fieldset disabled={locked} style={{ border: 0, padding: 0, display: 'grid', gap: 10 }}>
          <label>Rūšis <select style={input} value={row.document_kind} onChange={event => change(row.logical_id, 'document_kind', event.target.value)}>{registerKinds.map(kind => <option key={kind} value={kind}>{documentKindLabel(kind)}</option>)}</select></label>
          {row.document_kind === 'veterinary_certificate' && <label>Paskirtis <select style={input} value={row.purpose} onChange={event => change(row.logical_id, 'purpose', event.target.value)}>
            <option value="unknown">Nenustatyta — TODO</option><option value="export">Eksporto</option><option value="transit">Tranzito</option></select></label>}
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>{['page_start', 'page_end'].map(name => <label key={name}>{name === 'page_start' ? 'Nuo puslapio' : 'Iki puslapio (imtinai)'} <input style={{ ...input, width: 80 }} type="number" min={1} max={20} value={row[name]} onChange={event => change(row.logical_id, name, Number(event.target.value))} /></label>)}</div>
          {registerFields.map(name => <React.Fragment key={name}>
            {name === 'document_date' && <label>Datos paskirtis <select style={{ ...input, display: 'block', width: '100%' }} value={row.document_date_role || 'unknown'} onChange={event => change(row.logical_id, 'document_date_role', event.target.value)}>
              <option value="unknown">Nenustatyta — TODO</option><option value="issue">Išdavimo</option><option value="loading">Pakrovimo</option>
            </select><small>Dokumento data su paskirtimi saugoma atskirai nuo išdavimo datos. Pakrovimo data jos nepakeičia.</small></label>}
            <label>{labels[name]}<input style={{ ...input, display: 'block', width: '100%', boxSizing: 'border-box' }} type={['issue_date', 'document_date'].includes(name) ? 'date' : 'text'} maxLength={name === 'issuer' ? 300 : 160} value={row[name] || ''} onChange={event => change(row.logical_id, name, event.target.value)} />
              <small>{name === 'document_number' && row.number_absence_confirmed === true ? 'Patikrinta originale: numeris nenurodytas.' : row.field_provenance?.[name] ? <span>Šaltinis: {row.field_provenance[name].page} psl. · „{row.field_provenance[name].raw_value}“</span> : row[name] ? 'Rankinis rekvizitas — būtinas paaiškinimas.' : 'Nenustatyta — TODO'}</small>
              {name === 'document_date' && row.document_date_role === 'loading' && <small style={{ display: 'block' }}>Pakrovimo data: įrašykite tik patikrinę originalą; paaiškinime pagrįskite jos naudojimą. Išdavimo data iš jos nekuriama.</small>}
            </label>
          </React.Fragment>)}
          {proposalsFor(row).length > 0 && <aside aria-label={`Datos ir išdavėjo pasiūlymai ${index + 1}`} style={{ background: 'var(--wa-surface, #fff)', border: '1px solid var(--wa-line, #9aa8b1)', padding: 10 }}>
            <strong>Datos ir išdavėjo šaltiniai — patikrinkite originalą</strong>
            {proposalsFor(row).map((value, position) => <div key={`${value.field_name}:${value.start}:${position}`} style={{ marginTop: 8 }}>
              <div>{labels[value.field_name]}{value.field_name === 'document_date' ? ` · ${documentDateRoleLabel(value.date_role)}` : ''}: „{value.raw_value}“ · {value.page} psl.</div>
              {value.field_name === 'document_date' && value.normalized_value == null && <div>{row.document_date
                ? 'OCR pasiūlymo data nenormalizuota. Aukščiau įvesta rankinė data turi būti pagrįsta originalo peržiūra.'
                : 'Data nenustatyta — TODO. Dieną ir mėnesį įrašykite tik sutikrinę originalą.'}</div>}
              {value.date_role_evidence && <div>Paskirties šaltinis: „{value.date_role_evidence.raw_value}“ · {value.date_role_evidence.page} psl.</div>}
              {value.uncertainties?.map(problem => <small key={problem} style={{ display: 'block' }}>{documentRegisterIssueLabel(problem)}</small>)}
            </div>)}
          </aside>}
          <label><input type="checkbox" checked={row.number_absence_confirmed === true}
            disabled={!registerKinds.includes(row.document_kind) || row.document_kind === 'other' || !!row.document_number && !(row.number_absence_confirmed === true && row.document_number === 'B/N')}
            onChange={event => change(row.logical_id, 'number_absence_confirmed', event.target.checked)} /> Originale dokumento numeris nenurodytas
            <small style={{ display: 'block' }}>Pažymėkite tik atvertę ir patikrinę originalą bei nustatę dokumento rūšį. Vien neatpažinto OCR numerio nepakanka. Jei numeris įrašytas klaidingai, pirmiausia jį sutikrinkite ir pataisykite arba išvalykite.</small></label>
          <label>Rankinių pakeitimų paaiškinimas <textarea style={{ ...input, display: 'block', width: '100%', boxSizing: 'border-box' }} maxLength={1000} value={row.manual_reason || ''} onChange={event => change(row.logical_id, 'manual_reason', event.target.value)} /></label>
          <label><input type="checkbox" checked={row.confirmed} onChange={event => change(row.logical_id, 'confirmed', event.target.checked)} /> Patvirtinu šio dokumento rūšį, ribas ir įrašytus rekvizitus</label>
          <button type="button" style={{ ...button, background: '#9f1239' }} onClick={() => { if (window.confirm('Pašalinti tik šį registro įrašą? Originalas išlieka.')) edit(rows.filter(item => item.logical_id !== row.logical_id)); }}>1.8. Pašalinti registro įrašą — originalas {row.document_id}, p. {row.page_start}–{row.page_end}</button>
        </fieldset>
      </article>)}</div>
      <aside aria-label="Pasirinkto dokumento šaltinis" style={{ minWidth: 0, background: '#f2f5f7', padding: 12, alignSelf: 'start', maxHeight: '78vh', overflow: 'auto' }}>
        {!active ? <p>Pasirinkite dokumentą, kad matytumėte jo šaltinį.</p> : <>
          <h4>{documentKindLabel(active.document_kind)} · {active.page_start}–{active.page_end} psl.</h4>
          <a style={{ color: '#075985', fontWeight: 700 }} href={documentRegisterDownloadUrl(active.document_id)} target="_blank" rel="noopener noreferrer">Atverti / atsisiųsti originalą naujame skirtuke</a>
          {!sourceStale && file?.state === 'available' && /\.pdf$/i.test(file.filename) && <DocumentOriginalPreview
            key={`${active.document_id}:${file.sha256}:${active.page_start}:${active.page_end}`} documentId={active.document_id} sha256={file.sha256} start={active.page_start} end={active.page_end} />}
          <p>Nuskaitytas tekstas gali turėti klaidų. Rekvizitus sutikrinkite su originalu.</p>
          {!pages.length && <p>Šių puslapių nuskaitytas tekstas nepasiekiamas — TODO. Naudokite originalą.</p>}
          {pages.map(page => <section key={page.page}><h5>{page.page} puslapis{page.uncertain ? ' · nepatikimas OCR' : ''}</h5><pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', background: '#fff', padding: 10, maxHeight: 450, overflow: 'auto' }}>{page.text || 'Tekstas nepasiekiamas.'}</pre></section>)}
          <fieldset disabled={locked} style={{ display: 'grid', gap: 10, marginTop: 12 }}><legend>Dokumentų ribų taisymas</legend>
            <label>Skaidyti po puslapio <input style={{ ...input, width: 80 }} type="number" min={active.page_start} max={active.page_end - 1} value={splitPage} onChange={event => setSplitPage(Number(event.target.value))} /></label>
            <button type="button" style={button} disabled={active.page_start === active.page_end} onClick={() => {
              try { const parts = splitRegisterDocument(active, splitPage, uuid); edit(rows.flatMap(row => row.logical_id === active.logical_id ? parts : [row])); } catch (cause) { showFailure(cause); }
            }}>1.6. Išskaidyti į du dokumentus</button>
            <button type="button" style={button} onClick={() => {
              const next = rows.find(row => row.document_id === active.document_id && row.page_start === active.page_end + 1);
              if (!next) { setError('Gretimo to paties failo dokumento nerasta.'); return; }
              if (!window.confirm('Sujungti su kitu gretimu dokumentu? Skirtingi rekvizitai bus išvalyti ir turės būti patikrinti iš naujo.')) return;
              try { const merged = mergeRegisterDocuments(active, next); edit(rows.filter(row => row.logical_id !== next.logical_id).map(row => row.logical_id === active.logical_id ? merged : row)); } catch (cause) { showFailure(cause); }
            }}>1.7. Sujungti su gretimu dokumentu</button>
          </fieldset>
        </>}
      </aside>
    </div>
    {!!rows.length && <><ul style={{ color: '#854d0e' }}>{errors.map(message => <li key={message}>{message}</li>)}</ul>
      <label>Pakeitimo priežastis <input style={{ ...input, display: 'block', width: '100%', boxSizing: 'border-box' }} disabled={locked} maxLength={1000} value={reason} onChange={event => { setReason(event.target.value); setReviewed(false); }} /></label>
      <p><label><input type="checkbox" disabled={locked} checked={reviewed} onChange={event => setReviewed(event.target.checked)} /> Peržiūrėjau ribas ir rekvizitus pagal originalus; suprantu neišspręstas TODO vietas.</label></p>
      <fieldset disabled={locked || dirty} style={{ margin: '12px 0' }}>
        <legend>Vienos loginės sąskaitos rekvizitai užsakymui</legend>
        <p>PDF gali turėti kelis dokumentus. Patvirtinama tik išsaugotame registre nurodyta vienintelė sąskaita ir jos puslapiai; viso failo rūšis nekeičiama. Prekių eilučių suma nėra automatiškai sąskaitos bendra suma.</p>
        {(['total_amount', 'currency', 'invoice_date', 'manual_reason'] as const).map(key => <label key={key} style={{ display: 'block', margin: 6 }}>
          {{total_amount: 'Tikra sąskaitos bendra suma', currency: 'Valiuta (3 raidės)', invoice_date: 'Išdavimo data', manual_reason: 'Patikros pagal originalą paaiškinimas'}[key]}{' '}
          <input style={input} type={key === 'invoice_date' ? 'date' : 'text'} maxLength={key === 'manual_reason' ? 1000 : key === 'currency' ? 3 : 23} value={invoiceFacts[key]}
            onChange={event => setInvoiceFacts(value => ({ ...value, [key]: event.target.value, original_checked: false }))} />
        </label>)}
        <label><input type="checkbox" checked={invoiceFacts.original_checked} onChange={event => setInvoiceFacts(value => ({ ...value, original_checked: event.target.checked }))} /> Patikrinau sąskaitos bendrą sumą, valiutą ir išdavimo datą jos tikruose originalo puslapiuose.</label>
      </fieldset>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}><button style={button} disabled={locked || !server || !reviewed || errors.length > 0 || reason.trim().length < 3} onClick={save}>2.1. Išsaugoti registro versiją</button>
        <button style={button} disabled={locked || dirty || !reviewed || !server?.can_apply || !server?.source_current || !rows.some(row => row.confirmed)} onClick={apply}>2.2. Perkelti patvirtintus rekvizitus</button></div>
      {dirty && <p>Yra neišsaugotų pakeitimų. Prieš „2.2. Perkelti patvirtintus rekvizitus“ juos išsaugokite.</p>}
    </>}
    {server?.applied && <p>Šiai registro istorijai užfiksuotas „2.2. Perkelti patvirtintus rekvizitus“{server.applied.current === false ? ' (ankstesnei versijai; dabartiniai šaltiniai nepatvirtinti)' : ''}. Tai nėra deklaracijos pateikimas muitinei.</p>}
    {server?.applied?.invoice_confirmation && <p role="status">
      Užsakymui patvirtinta loginė sąskaita: dokumentas {server.applied.invoice_confirmation.document_id}, puslapiai {server.applied.invoice_confirmation.page_start}–{server.applied.invoice_confirmation.page_end};
      {' '}{server.applied.invoice_confirmation.total_amount} {server.applied.invoice_confirmation.currency}; išdavimo data {server.applied.invoice_confirmation.invoice_date}.
      {server.applied.current !== true && ' Šis patvirtinimas nėra aktualus — prieš užsakymą būtina nauja peržiūra.'}
    </p>}
    <details style={{ marginTop: 16 }}><summary>Registro sprendimų istorija ({server?.history?.length || 0})</summary>
      <ul>{server?.history?.map(item => <li key={item.revision} style={{ overflowWrap: 'anywhere' }}>Versija {item.revision} · darbuotojas {item.actor_id} · {item.recorded_at}<br />Kvitas: {item.receipt_sha256}<br />Šaltinis: {item.source_fingerprint}</li>)}</ul>
    </details>
  </section>;
}
