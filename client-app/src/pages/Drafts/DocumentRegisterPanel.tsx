import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { documentKindLabel, documentDateRoleLabel, documentRegisterDownloadUrl, documentRegisterPreview, documentRegisterIssueLabel, documentRegisterSourceKey } from '../../documentRegisterPreview.js';
import DocumentRegisterEditor from './DocumentRegisterEditor';
import DocumentRegisterGoods from './DocumentRegisterGoods';
import DocumentRegisterAttachments from './DocumentRegisterAttachments';
import DocumentAttachmentJobs from './DocumentAttachmentJobs';
import DocumentAttachmentBinding from './DocumentAttachmentBinding';
import DocumentShipment from './DocumentShipment';

const box = { background: '#fff', color: '#202a30', border: '1px solid #64748b', borderRadius: 6, padding: 16 };
const cell = { padding: '9px 12px', borderBottom: '1px solid #c3ccd2', verticalAlign: 'top' as const, textAlign: 'left' as const };
const fieldLabels = { document_number: 'Dokumento numeris', issue_date: 'Išdavimo data', document_date: 'Dokumento data ir paskirtis', issuer: 'Išdavėjas' };

function Unknowns({ values }) {
  return values?.length ? <ul style={{ color: '#854d0e', margin: '6px 0', paddingLeft: 20 }}>
    {values.map((value, index) => <li key={index}>Patikrinti / TODO: {documentRegisterIssueLabel(value)}</li>)}
  </ul> : null;
}

export default function DocumentRegisterPanel({ draftId, documents = [], attachmentPlanEpoch = 0 }: { draftId: number; documents?: any[]; attachmentPlanEpoch?: number }) {
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [registryEpoch, setRegistryEpoch] = useState(0);
  const registryChanged = useCallback(() => setRegistryEpoch(value => value + 1), []);
  const editorDirty = useRef(false);
  const setEditorDirty = useCallback(value => { editorDirty.current = value; }, []);
  const request = useRef<{ sequence: number; controller: AbortController | null }>({ sequence: 0, controller: null });
  const sourceKey = documentRegisterSourceKey(draftId, documents);
  const source = useRef({ key: sourceKey, generation: 0 });
  // Render/completion guards invalidate old proposals immediately, before effects run.
  // Generation also prevents A → B → A metadata changes from reviving an old request.
  if (source.current.key !== sourceKey) source.current = { key: sourceKey, generation: source.current.generation + 1 };
  const sourceGeneration = source.current.generation;
  useEffect(() => {
    request.current.sequence += 1;
    request.current.controller?.abort();
    // Source invalidation hides old proposals, but must not unmount human edits
    // or an unresolved request. A different draft is isolated by the editor key.
    setError(''); setBusy(false);
    return () => { request.current.sequence += 1; request.current.controller?.abort(); };
  }, [draftId, sourceKey]);

  async function refresh() {
    if (!Number.isSafeInteger(draftId) || draftId <= 0) return;
    request.current.controller?.abort();
    const controller = new AbortController();
    const sequence = ++request.current.sequence;
    const generation = source.current.generation;
    const current = () => sequence === request.current.sequence && !controller.signal.aborted
      && generation === source.current.generation && sourceKey === source.current.key;
    request.current.controller = controller;
    setBusy(true); setError('');
    try {
      const response = await api(`/api/admin/order_drafts/${draftId}/document_register`, { method: 'GET', signal: controller.signal });
      if (!current()) return;
      const parsed = documentRegisterPreview(response, draftId);
      if (!parsed) throw new Error('invalid_contract');
      setResult({ draftId, sourceKey, generation, value: parsed });
    } catch (cause: any) {
      if (!current()) return;
      setError(cause?.status === 401 || cause?.status === 403
        ? 'Seansas pasibaigė arba neturite teisės peržiūrėti šio juodraščio.'
        : cause?.message === 'invalid_contract' ? 'Gautas neatitinkantis registro atsakymas. Pasiūlymai nerodomi; atnaujinkite peržiūrą.'
          : 'Dokumentų pasiūlymų gauti nepavyko. Pabandykite dar kartą.');
    } finally {
      if (current()) setBusy(false);
    }
  }
  const preview = result?.draftId === draftId && result?.sourceKey === sourceKey
    && result?.generation === sourceGeneration ? result.value : null;
  return <section aria-label="Dokumentų registro pasiūlymai" style={{ ...box, margin: '20px 0' }}>
    <h3 style={{ margin: '0 0 10px' }}>1. Dokumentų registro peržiūra</h3>
    <p style={{ background: '#fef3c7', color: '#854d0e', padding: 12, lineHeight: 1.5 }}>
      Nepatvirtinti pasiūlymai iš nuskaityto teksto. Originalai nekeičiami, duomenys neįrašomi į siuntos suvestinę ar deklaraciją.
      Žemiau galima taisyti dokumentų ribas ir rekvizitus, išsaugoti peržiūros versiją bei atskiru veiksmu „2.2. Perkelti patvirtintus rekvizitus“ perkelti patvirtintus rekvizitus į parengimą.
    </p>
    <button type="button" disabled={busy || !Number.isSafeInteger(draftId) || draftId <= 0} onClick={refresh}
      style={{ background: busy ? '#e9ecee' : '#075985', color: busy ? '#26343c' : '#fff', border: '1px solid #075985',
        borderRadius: 4, padding: '10px 16px', fontWeight: 700, cursor: busy ? 'wait' : 'pointer' }}>
      {busy ? '1.1. Gaunami dokumentų pasiūlymai…' : preview ? '1.1. Atnaujinti dokumentų pasiūlymus' : '1.1. Gauti dokumentų pasiūlymus'}
    </button>
    <p role="status" aria-live="polite" style={{ color: '#26343c' }}>
      {busy ? 'Skaitomi esami nuskaitymo duomenys.' : preview
        ? `Failų: ${preview.files.length}. Tai pasiūlymai žmogaus peržiūrai, ne patvirtinti dokumentai.`
        : 'Paspauskite mygtuką, kad peržiūrėtumėte turimus pasiūlymus.'}
    </p>
    {error ? <p role="alert" style={{ color: '#991b1b', background: '#fee2e2', padding: 12 }}>{error}</p> : null}
    {result?.draftId === draftId ? <DocumentRegisterEditor key={`registry:${draftId}`} draftId={draftId} preview={result.value} stale={!preview} documents={documents} onDirtyChange={setEditorDirty} onRegistryChange={registryChanged} /> : null}
    <DocumentRegisterGoods key={`goods:${draftId}`} draftId={draftId} contextVersion={`${sourceKey}:${sourceGeneration}:${registryEpoch}:${preview?.source_fingerprint || ''}`} />
    <DocumentShipment key={`shipment:${draftId}`} draftId={draftId} contextVersion={`${sourceKey}:${sourceGeneration}:${registryEpoch}:${preview?.source_fingerprint || ''}`} />
    <DocumentRegisterAttachments key={`attachments:${draftId}`} draftId={draftId} contextVersion={`${sourceKey}:${sourceGeneration}:${registryEpoch}:${attachmentPlanEpoch}:${preview?.source_fingerprint || ''}`} />
    <DocumentAttachmentJobs key={`attachment-jobs:${draftId}`} draftId={draftId} contextVersion={`${sourceKey}:${sourceGeneration}:${registryEpoch}`} />
    <DocumentAttachmentBinding key={`attachment-binding:${draftId}`} draftId={draftId} contextVersion={`${sourceKey}:${sourceGeneration}:${registryEpoch}:${attachmentPlanEpoch}`} />
    {preview?.files.length === 0 ? <p>Šiam juodraščiui dokumentų nėra.</p> : null}
    {preview?.files.map(file => <section key={file.document_id} aria-label={`Failas ${file.filename}`}
      style={{ borderTop: '2px solid #64748b', paddingTop: 14, marginTop: 20 }}>
      <h4 style={{ margin: '0 0 8px', overflowWrap: 'anywhere' }}>{file.filename}</h4>
      <a href={documentRegisterDownloadUrl(file.document_id)} target="_blank" rel="noopener noreferrer"
        style={{ color: '#075985', textDecoration: 'underline', fontWeight: 700 }}>Atsisiųsti originalą (naujas skirtukas)</a>
      <Unknowns values={file.issues} />
      {file.state !== 'available' ? <p style={{ color: '#854d0e' }}>Pasiūlymai nepasiekiami. Patikrinkite failo apdorojimą ir originalą.</p> : <>
        <Unknowns values={file.analysis.unassigned_pages.map(item => `Nepriskirtas ${item.page} puslapis: ${documentRegisterIssueLabel(item.reason)}`)} />
        {!file.analysis.documents.length ? <p>Dokumento rūšis ir ribos nenustatytos — TODO. Patikrinkite originalą.</p> : null}
        {file.analysis.documents.map(candidate => <article key={candidate.candidate_id}
          style={{ border: '1px solid #94a3b8', borderRadius: 4, padding: 12, marginTop: 14, background: '#f2f5f7' }}>
          <h5 style={{ margin: '0 0 6px', fontSize: 16 }}>{documentKindLabel(candidate.document_kind)} · {candidate.page_start === candidate.page_end
            ? `${candidate.page_start} psl.` : `${candidate.page_start}–${candidate.page_end} psl.`}</h5>
          <p style={{ color: '#854d0e', margin: '6px 0' }}>Būsena: pasiūlyta — žmogus dar nepatvirtino.</p>
          {candidate.document_kind === 'veterinary_certificate' ? <p>Paskirtis: {candidate.purpose === 'export'
            ? 'Eksporto' : candidate.purpose === 'transit' ? 'Tranzito' : 'Nenustatyta — TODO'}</p> : null}
          <Unknowns values={candidate.uncertainties} />
          <div style={{ overflowX: 'auto' }}><table style={{ width: '100%', borderCollapse: 'collapse', background: '#fff', minWidth: 550 }}>
            <caption style={{ textAlign: 'left', padding: '8px 0', fontWeight: 700 }}>Rekvizitai ir jų šaltiniai</caption>
            <thead><tr><th scope="col" style={cell}>Laukas</th><th scope="col" style={cell}>Siūloma reikšmė</th><th scope="col" style={cell}>Originali ištrauka ir puslapis</th></tr></thead>
            <tbody>{Object.entries(fieldLabels).map(([name, label]) => {
              const fields = candidate.field_candidates.filter(field => field.field_name === name);
              if (!fields.length) return <tr key={name}><th scope="row" style={cell}>{label}</th><td style={cell}>Nenustatyta — TODO</td><td style={cell}>Šaltinio pasiūlymo nėra.</td></tr>;
              return fields.map((field, index) => <tr key={`${name}-${index}`}><th scope="row" style={cell}>{label}{fields.length > 1 ? ` (${index + 1})` : ''}</th>
                <td style={{ ...cell, overflowWrap: 'anywhere' }}>{field.normalized_value ?? 'Nenormalizuota — patikrinti'}
                  {name === 'document_date' && <p>Paskirtis: {documentDateRoleLabel(field.date_role)}. Pakrovimo data nėra išdavimo data.</p>}
                  <Unknowns values={field.uncertainties} /></td>
                <td style={{ ...cell, maxWidth: 450, overflowWrap: 'anywhere' }}><q style={{ whiteSpace: 'pre-wrap' }}>{field.raw_value}</q>
                  {field.date_role_evidence && <p>Paskirties ištrauka: <q>{field.date_role_evidence.raw_value}</q> · {field.date_role_evidence.page} psl.</p>}
                  <p style={{ color: '#26343c', fontSize: 13, marginBottom: 0 }}>{field.page} psl. · teksto poslinkiai {field.start}–{field.end} · {field.method}</p></td></tr>);
            })}</tbody>
          </table></div>
          {candidate.kind_evidence?.filter(e => e && (typeof e.raw_value === 'string' || typeof e.text === 'string')).length ? <details style={{ marginTop: 10 }}>
            <summary style={{ cursor: 'pointer', color: '#075985', fontWeight: 700 }}>Dokumento rūšies atpažinimo ištraukos</summary>
            <ul>{candidate.kind_evidence.filter(e => e && (typeof e.raw_value === 'string' || typeof e.text === 'string')).map((e, index) => <li key={index}>
              {Number.isSafeInteger(e.page) ? `${e.page} psl.: ` : ''}<q style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{e.raw_value ?? e.text}</q>
            </li>)}</ul>
          </details> : null}
        </article>)}
      </>}
    </section>)}
  </section>;
}
