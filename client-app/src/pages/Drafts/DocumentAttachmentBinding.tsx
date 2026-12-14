import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';

const button = { background: '#075985', color: '#fff', border: '1px solid #075985', padding: '8px 12px', cursor: 'pointer' };
const reasons: Record<string, string> = {
  official_attachment_rules_unknown: 'Oficiali muitinei skirtų priedų atranka dar nepatvirtinta.',
  provider_requirements_unknown: 'Pateikimo kanalo, formato ir dydžio reikalavimai dar nepatvirtinti.',
  copy_bytes_not_reverified: 'Šis rodinys skaito kopijų kvitus; prieš pateikimą failus reikia patikrinti iš naujo.',
  final_binding_not_persisted: 'Galutinis deklaracijos, XML ir priedų rinkinys dar neužfiksuotas.',
  final_approval_missing: 'Galutinis pateikimo patvirtinimas neatliktas.',
  declaration_not_frozen: 'Deklaracijos versija dar neužfiksuota pateikimui.',
  record_not_editable_draft: 'Deklaracija nėra aktyvus keičiamas juodraštis.',
  registry_or_source_stale: 'Dokumentų registras arba jo šaltiniai paseno.',
  staff_attachment_plan_missing_or_stale: 'Darbuotojo priedų planas neparengtas arba paseno.',
  xml_metadata_unavailable_or_mismatched: 'Šios deklaracijos versijos XML nėra arba jo ryšys neatitinka.',
  xml_xsd_not_valid: 'XML patikra dar nepraėjusi.',
  review_copies_missing_or_stale: 'Trūksta aktualių peržiūros kopijų kvitų.',
};

export default function DocumentAttachmentBinding({ draftId, contextVersion }: { draftId: number; contextVersion: string }) {
  const control = useRef({ sequence: 0, controller: null as AbortController | null });
  const [records, setRecords] = useState<any[]>([]), [selected, setSelected] = useState('');
  const [stored, setValue] = useState<any>(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [bundle, setBundle] = useState<any>(null), [bundleError, setBundleError] = useState('');
  const value = stored?.draftId === draftId && stored?.contextVersion === contextVersion ? stored.value : null;
  useEffect(() => {
    control.current.sequence++; control.current.controller?.abort();
    setRecords([]); setSelected(''); setValue(null); setBundle(null); setBundleError(''); setError(''); setBusy(false);
    return () => { control.current.sequence++; control.current.controller?.abort(); };
  }, [draftId, contextVersion]);

  async function load() {
    const token = ++control.current.sequence;
    control.current.controller?.abort(); const abort = new AbortController(); control.current.controller = abort;
    const current = () => token === control.current.sequence && !abort.signal.aborted;
    const previous = value; setBusy(true); setError(''); setValue(null); setBundle(null); setBundleError('');
    try {
      const linked = await api(`/api/admin/order_drafts/${draftId}/preparation/saved_forms`, { signal: abort.signal });
      if (!current()) return;
      if (!Array.isArray(linked?.items) || linked.changed !== false) throw new Error('Invalid links');
      const available = linked.items.filter((r: any) => r.available === true && Number.isSafeInteger(r.record_id) && r.record_id > 0);
      setRecords(available);
      const identity = available.some((r: any) => String(r.record_id) === selected) ? selected : available.length === 1 ? String(available[0].record_id) : '';
      setSelected(identity);
      if (!identity) return;
      const expected = previous?.record?.record_id === Number(identity) ? `&expected_fingerprint=${previous.fingerprint}` : '';
      const result = await api(`/api/admin/order_drafts/${draftId}/document_register/attachment_binding?record_id=${identity}${expected}`, { signal: abort.signal });
      if (!current()) return;
      if (result?.scope !== 'attachment_dataset_review_snapshot' || result.draft_id !== draftId || result.record?.record_id !== Number(identity)
          || !/^[0-9a-f]{64}$/.test(result.fingerprint) || !Array.isArray(result.copies) || !Array.isArray(result.blockers)
          || result.changed !== false || result.can_send !== false || result.can_build !== false || result.ready_for_submission !== false
          || result.bytes_verified !== false || result.final_binding_persisted !== false) throw new Error('Invalid binding');
      if (['copy_candidate_count', 'current_copy_receipt_count', 'historical_job_count'].some(key => !Number.isSafeInteger(result[key]) || result[key] < 0)) throw new Error('Invalid copy counts');
      setValue({ draftId, contextVersion, value: result });
      try {
        const prepared = await api(`/api/admin/order_drafts/${draftId}/document_register/attachment_bundle?record_id=${identity}`, { signal: abort.signal });
        if (!current()) return;
        if (prepared?.scope !== 'saved_declaration_attachment_preparation_recipe' || prepared.can_send !== false
            || prepared.approved !== false || prepared.ready_for_submission !== false
            || (prepared.manifest && (prepared.manifest.record_id !== Number(identity)
                || prepared.manifest.draft_id !== draftId || !Array.isArray(prepared.manifest.parts)
                || !Array.isArray(prepared.manifest.numbering) || !Array.isArray(prepared.manifest.unknown_documents)))) throw new Error('Invalid technical package');
        setBundle(prepared);
      } catch {
        if (current()) setBundleError('Parengtų PDF dalių suvestinė nepasiekiama. Susiejimo patikra rodoma atskirai; bandykite atnaujinti.');
      }
    } catch (cause: any) {
      if (current()) setError(cause?.status === 409 ? 'Deklaracija ar jos priedų ryšiai pasikeitė. Atnaujinkite peržiūrą.' : 'Susiejimo peržiūra nepasiekiama. Patikrinkite prisijungimą ir prieigą.');
    } finally { if (current()) setBusy(false); }
  }

  return <section aria-label="Priedai ir deklaracijos versija" style={{ padding: 14, marginTop: 16, border: '2px solid #64748b', background: '#f2f5f7' }}>
    <h4>Priedai ir deklaracijos versija</h4>
    <p>Patikrinkite, su kuria deklaracijos versija lyginami dokumentai ir peržiūros kopijų kvitai. Ši peržiūra duomenų nekeičia.</p>
    {records.length > 1 && <label>Deklaracija <select aria-label="Priedų deklaracija" disabled={busy} value={selected} onChange={e => { control.current.sequence++; control.current.controller?.abort(); setBusy(false); setSelected(e.target.value); setValue(null); setError(''); }}>
      <option value="">Pasirinkite deklaraciją</option>
      {records.map(r => <option key={r.record_id} value={r.record_id}>{r.lrn} · v{r.latest_version_no}</option>)}
    </select></label>}
    <button type="button" style={button} disabled={busy} onClick={load}>{busy ? 'Tikrinama…' : 'Patikrinti priedų susiejimą'}</button>
    {error && <p role="alert">{error}</p>}
    {!busy && !error && records.length === 0 && selected === '' && <p>Peržiūrai reikalinga iš šio juodraščio išsaugota deklaracija.</p>}
    {value && <>
      <p><strong>{value.record.lrn} · deklaracijos versija {value.record.latest_version_no}</strong></p>
      {value.matches_expected === false && <p role="status" style={{ color: '#854d0e' }}>Nuo ankstesnės peržiūros rinkinys pasikeitė. Rodoma naujausia būsena.</p>}
      <p>Registro versija {value.registry_revision}. {value.source_current ? 'Registro šaltiniai aktualūs.' : 'Registro šaltiniai pasenę.'}</p>
      <p>XML: {value.xml.metadata_current ? value.xml.xsd_valid ? 'XSD patikra praėjusi; verslo patvirtinimas dar būtinas.' : 'Susietas su šia versija; XSD patikra dar nepraėjusi.' : 'Aktualus ryšys nepatvirtintas.'}</p>
      {Number.isSafeInteger(value.xml.xsd_issue_count) && <p>XSD pastabų: {value.xml.xsd_issue_count}.</p>}
      <p>Aktualių kopijų kvitų: {value.current_copy_receipt_count} iš {value.copy_candidate_count}. Ankstesnių neaktualių darbų: {value.historical_job_count}.</p>
      <p>{value.policy.current ? 'Darbuotojo priedų planas aktualus.' : 'Aktualaus darbuotojo priedų plano nėra.'}</p>
      {bundle?.manifest && <section aria-label="Parengtos muitinės PDF kopijos">
        <h5>Parengtos muitinės PDF kopijos</h5>
        <p>{bundle.manifest.reference_count} dokumentų nuorodos · {bundle.manifest.part_count} PDF dalys · {bundle.manifest.parts.reduce((n: number, p: any) => n + p.pages.length, 0)} originalo puslapiai.</p>
        <p>Visas XML: {new Intl.NumberFormat('lt-LT').format(bundle.manifest.XML_size)} baitų. {bundle.manifest.XSD_valid ? 'Paketo XSD patikra praėjusi.' : 'XSD patikra nepatvirtinta.'} {bundle.current ? 'Rinkinys aktualus.' : 'Rinkinys pasenęs — reikia parengti iš naujo.'}</p>
        <ul>{bundle.manifest.numbering.map((r: any) => <li key={r.reference_index}>{r.code} · {r.submission_number}</li>)}</ul>
        <table><thead><tr><th>PDF dalis</th><th>Originalo puslapiai</th><th>Dydis</th></tr></thead>
          <tbody>{bundle.manifest.parts.map((p: any) => <tr key={`${p.job_id}:${p.part_number}`}>
            <td><a href={`/api/admin/order_drafts/${draftId}/document_register/attachment_jobs/${p.job_id}/copy?part=${p.part_number}`} target="_blank" rel="noreferrer">Dokumentas #{p.document_id} · dalis {p.part_number} iš {p.part_count}</a></td>
            <td>{p.pages.join(', ')}</td><td>{new Intl.NumberFormat('lt-LT').format(p.size)} B</td>
          </tr>)}</tbody></table>
        {bundle.manifest.unknown_documents.map((d: any) => <p key={d.logical_id}>TODO: dokumento #{d.document_id} puslapiai {d.pages.join(', ')} nepatvirtinti ir neįtraukti.</p>)}
        <p>Techninis paketas. Galutinis pateikimo patvirtinimas neatliktas; niekas neišsiųsta.</p>
      </section>}
      {bundleError && <p role="alert">{bundleError}</p>}
      <details><summary>Kas dar trukdo parengti pateikimą</summary><ul>{value.blockers.map((code: string) => <li key={code}>{reasons[code] || 'Reikalinga papildoma peržiūra.'}</li>)}</ul></details>
      <details><summary>Susiejimo kontrolė</summary><p style={{ overflowWrap: 'anywhere' }}>Duomenų versija: {value.record.latest_dataset_id} · SHA: {value.record.dataset_sha256}<br />Rinkinio kontrolinė suma: {value.fingerprint}</p></details>
      <p><strong>Pateikimas muitinei dar neparengtas.</strong> Originalai ir ankstesnės versijos išlieka.</p>
    </>}
  </section>;
}
