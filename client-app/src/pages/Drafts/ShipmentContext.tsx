import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import CustomsLocations from './CustomsLocations';

const cell = { border: '1px solid #94a3b8', padding: 7, verticalAlign: 'top' as const };
const button = { background: '#075985', color: '#fff', border: '1px solid #075985', padding: '8px 12px', cursor: 'pointer' };

export default function ShipmentContext({ draftId, contextVersion }: { draftId: number; contextVersion: string }) {
  const sequence = useRef(0);
  const [state, setState] = useState<any>(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  useEffect(() => { sequence.current++; setState(null); setError(''); setBusy(false); return () => { sequence.current++; }; }, [draftId, contextVersion]);
  async function load() {
    const token = ++sequence.current; setBusy(true); setError(''); setState(null);
    try {
      const value = await api(`/api/admin/order_drafts/${draftId}/document_register/shipment/context`);
      if (value?.scope !== 'document_shipment_context' || value.draft_id !== draftId || value.changed !== false
          || value.ready_for_submission !== false || value.handoff_available !== false
          || !Array.isArray(value.records) || !Array.isArray(value.excerpts)) throw new Error('Neatitinka peržiūros atsako formatas.');
      if (token === sequence.current) setState(value);
    } catch (cause: any) {
      if (token === sequence.current) setError(cause?.status === 409 ? 'Duomenys ar jų ryšiai pasikeitė. Patikrinkite aktualią deklaraciją ir atnaujinkite peržiūrą.' : 'Peržiūra nepasiekiama. Patikrinkite prisijungimą ir prieigą.');
    } finally { if (token === sequence.current) setBusy(false); }
  }
  return <section aria-label="Deklaracijos duomenų spragos" style={{ background: '#f2f5f7', border: '2px solid #64748b', padding: 14, marginTop: 16 }}>
    <h4>Dalyviai ir likę deklaracijos duomenys</h4>
    <CustomsLocations key={draftId} draftId={draftId} contextVersion={contextVersion} />
    <p>Peržiūra tik skaito išsaugotą deklaracijos versiją. „Įvesta“ reiškia lauko užpildymą; teisingumą ir taikymo sąlygas reikia patikrinti. TODO gali būti netaikomas konkrečiai deklaracijai.</p>
    <button type="button" style={button} disabled={busy} onClick={load}>{busy ? 'Tikrinama…' : 'Patikrinti išsaugotų deklaracijų spragas'}</button>
    {error ? <p role="alert">{error}</p> : null}
    {state ? <>
      <p>Dokumentų registro versija {state.registry_revision}. {state.source_current ? 'Registro šaltiniai aktualūs.' : 'Registro šaltiniai pasenę; OCR ištraukos nerodomos.'}</p>
      {!state.records.length ? <p>Su šiuo juodraščiu dar nėra patikrintai susietų išsaugotų deklaracijų.</p> : null}
      {state.records.map(record => <details key={record.record_id} open>
        <summary>Deklaracija {record.lrn} · versija {record.latest_version_no} · prekių {record.goods_count}</summary>
        <p>Dataset #{record.latest_dataset_id} · kontrolinė suma <code>{record.dataset_sha256}</code>. Taisyti esamu <a href="/client/records-archive" target="_blank" rel="noopener noreferrer">deklaracijų archyvo redaktoriumi</a>; po išsaugojimo atnaujinkite šią peržiūrą.</p>
        <div style={{ overflowX: 'auto' }}><table style={{ borderCollapse: 'collapse', width: '100%' }}><thead><tr><th style={cell}>Laukas / vieta</th><th style={cell}>Išsaugota reikšmė</th><th style={cell}>Būsena</th></tr></thead>
          <tbody>{record.fields.map(field => <tr key={field.path} style={{ background: field.state === 'TODO' ? '#fef3c7' : '#fff' }}>
            <td style={cell}>{field.label}<small style={{ display: 'block', overflowWrap: 'anywhere' }}>{field.path}</small></td>
            <td style={cell}>{Object.entries(field.values).filter(([, value]) => String(value).trim()).map(([name, value]) => <div key={name}>{name}: {String(value)}</div>)}</td>
            <td style={cell}>{field.state === 'entered' ? 'Įvesta · patikrinti' : 'TODO · patikrinti taikymą'}</td>
          </tr>)}</tbody></table></div>
      </details>)}
      <details><summary>Originalų OCR pradžios ištraukos ({state.excerpts.length})</summary>
        <p>Tik patvirtintų dokumentų puslapių pradžia, daugiausia 600 ženklų puslapiui ir 30 puslapių. Tai pagalba surasti šaltinį, ne savarankiškai patvirtinti muitinės faktai. Pardavėjas nėra savaime eksportuotojas; PVM kodas nėra EORI; pakrovimo šalis nėra prekių kilmė.</p>
        {state.excerpts.map(excerpt => <div key={`${excerpt.document_id}:${excerpt.page}`} style={{ borderTop: '1px solid #94a3b8', padding: 8 }}>
          <a href={`/api/admin/draft_documents/${excerpt.document_id}/register_original#page=${excerpt.page}`} target="_blank" rel="noopener noreferrer">Originalas #{excerpt.document_id} · {excerpt.page} psl.</a>
          <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{excerpt.text}</pre>
          <small>OCR pozicija {excerpt.start}–{excerpt.end} · SHA {excerpt.sha256}{excerpt.truncated ? ' · ištrauka sutrumpinta' : ''}</small>
        </div>)}
      </details>
      <p><strong>Galutinis patvirtinimas ir siuntimas muitinei neatliekami.</strong> Kilmė, procedūros, muitinės įstaigos ir oficialūs pakuočių kodai neparenkami iš spėjimo.</p>
    </> : null}
  </section>;
}
