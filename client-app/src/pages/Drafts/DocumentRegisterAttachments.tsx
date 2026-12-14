import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { attachmentSelection, attachmentSelectionUrl, attachmentReason } from '../../documentRegisterAttachments.js';
import { documentKindLabel, documentRegisterDownloadUrl } from '../../documentRegisterPreview.js';

const button = { padding: '10px 14px', border: '1px solid #075985', borderRadius: 4, background: '#075985', color: '#fff', fontWeight: 700, cursor: 'pointer' };
const cell = { padding: 9, border: '1px solid #c3ccd2', textAlign: 'left' as const, verticalAlign: 'top' as const };
const status = { selected: 'Siūloma pridėti', excluded: 'Siūloma nepridėti', unknown: 'Reikia sprendimo' };

export default function DocumentRegisterAttachments({ draftId, contextVersion }: { draftId: number; contextVersion: string }) {
  const [result, setResult] = useState<any>(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const operation = useRef({ draftId, contextVersion, generation: 0, sequence: 0, controller: null as AbortController | null });
  if (operation.current.draftId !== draftId || operation.current.contextVersion !== contextVersion) {
    operation.current.controller?.abort();
    operation.current = { ...operation.current, draftId, contextVersion, generation: operation.current.generation + 1, sequence: operation.current.sequence + 1 };
  }
  useEffect(() => { setBusy(false); setError(''); return () => { operation.current.sequence++; operation.current.controller?.abort(); }; }, [draftId, contextVersion]);
  const current = result?.generation === operation.current.generation && result?.draftId === draftId ? result.value : null;
  async function refresh() {
    operation.current.controller?.abort();
    const controller = new AbortController(), sequence = ++operation.current.sequence, generation = operation.current.generation;
    operation.current.controller = controller; setResult(null); setBusy(true); setError('');
    const valid = () => !controller.signal.aborted && sequence === operation.current.sequence && generation === operation.current.generation;
    try {
      const raw = await api(attachmentSelectionUrl(draftId), { signal: controller.signal });
      if (!valid()) return;
      const value = attachmentSelection(raw, draftId); setResult({ draftId, generation, value });
    } catch (cause: any) { if (valid()) setError(cause?.status === 401 || cause?.status === 403 ? 'Neturite teisių arba seansas pasibaigė.' : 'Atrankos nepavyko patikrinti. Atnaujinkite peržiūrą.'); }
    finally { if (valid()) setBusy(false); }
  }
  return <section aria-label="Deklaracijos priedų atrankos pasiūlymai" style={{ border: '2px solid #64748b', background: '#fff', color: '#202a30', padding: 16, margin: '20px 0' }}>
    <h3>Deklaracijos priedai — atrankos pasiūlymai</h3>
    <p>Patikriname patvirtintą dokumentų registrą ir esamą priedų pasirinkimo planą. Neaiškūs dokumentai bei puslapiai lieka matomi peržiūrai.</p>
    <button type="button" style={button} disabled={busy} onClick={refresh}>{busy ? 'Tikrinama atranka…' : 'Patikrinti priedų atranką'}</button>
    {error ? <p role="alert" style={{ padding: 12, color: '#991b1b', background: '#fee2e2' }}>{error}</p> : null}
    {result && !current ? <p role="status">Dokumentų kontekstas pasikeitė. Ankstesni pasiūlymai paslėpti; patikrinkite atranką iš naujo.</p> : null}
    {current ? <>
      <p style={{ background: '#fef3c7', color: '#854d0e', padding: 12 }}>{attachmentReason(current.policy.reason)} Tai pasiūlymai peržiūrai; mažesnės pateikimo kopijos ir siuntimas šiuo veiksmu nekuriami.</p>
      {!current.source_current ? <p role="alert">Pirmiausia atnaujinkite ir išsaugokite dokumentų registro peržiūrą.</p> : null}
      <p>Registro versija: {current.registry_revision}. Dokumentų: {current.documents.length}. Sprendimo laukia: {current.documents.filter(row => row.proposed === 'unknown').length}.</p>
      <div style={{ overflowX: 'auto' }}><table style={{ borderCollapse: 'collapse', minWidth: 680, width: '100%' }}>
        <thead><tr>{['Dokumentas', 'Numeris / data', 'Puslapiai', 'Kodas / taikymas', 'Pasiūlymas', 'Pagrindimas'].map(label => <th style={cell} key={label}>{label}</th>)}</tr></thead>
        <tbody>{current.documents.map(row => <tr key={row.logical_id}>
          <td style={cell}>{documentKindLabel(row.document_kind)}<br /><a href={documentRegisterDownloadUrl(row.document_id)} target="_blank" rel="noopener noreferrer" style={{ color: '#075985' }}>Originalas</a></td>
          <td style={cell}>{row.document_number || 'Numeris nenustatytas'}<br />
            {row.submission_number && row.submission_number !== row.document_number ? <><strong>Pateikimui: {row.submission_number}</strong><br /></> : null}
            {row.issue_date ? `Išdavimo data: ${row.issue_date}` : 'Išdavimo data nepatvirtinta.'}
            {row.document_date && row.document_date_role !== 'issue' ? <><br />{row.document_date_role === 'loading' ? 'Pakrovimo data' : 'Kitos paskirties data'}: {row.document_date}</> : null}
          </td>
          <td style={cell}>{row.pages.join(', ')}</td>
          <td style={cell}>{row.code_proposal?.state === 'operator_selected' ? <><strong>{row.code_proposal.code}</strong><br />Operatoriaus pasirinkimas šiai bylai.</> : row.code_proposal?.state === 'code_label_match' ? <><strong>{row.code_proposal.code}</strong><br />Kodo aprašas atitinka dokumento rūšį. Galutinė atranka dar nepatvirtinta.</> : <><strong>TODO</strong><br />{row.code_proposal?.candidate_code ? `${row.code_proposal.candidate_code} — tik kandidatas; taikymas nepatvirtintas.` : 'Kodo nespėjame.'}</>}</td>
          <td style={{ ...cell, color: row.proposed === 'unknown' ? '#854d0e' : '#202a30', fontWeight: 700 }}>{status[row.proposed]}</td>
          <td style={cell}>{attachmentReason(row.reason)}</td></tr>)}</tbody>
      </table></div>
      {!current.documents.length ? <p>Registre dar nėra išsaugotų dokumentų sprendimų.</p> : null}
      <h4>Visų originalų puslapių apskaita</h4>
      <p>Pakrovimo, išdavimo ir galiojimo datos vertinamos atskirai. Vien išdavimo datos nebuvimas nėra bendras XML priedo trūkumas; konkretaus dokumento reikalavimai tikrinami pagal jo kodą ir taikomą taisyklę.</p>
      {current.coverage.map(file => <p key={file.document_id}>Originalas #{file.document_id}: {file.page_count === null ? 'puslapių skaičius nepatikrintas' : `${file.page_count} psl.`}. {file.complete ? 'Visi puslapiai turi atrankos pasiūlymą.' : `Reikia peržiūros${file.pages.some(page => page.proposed === 'unknown') ? `: ${file.pages.filter(page => page.proposed === 'unknown').map(page => page.page).join(', ')} psl.` : '.'}`}</p>)}
      <p style={{ color: '#854d0e' }}>TODO: oficialių atrankos taisyklių patvirtinimas, saugios kopijos, deklaracijos versijos ir pateikimo formato patikros.</p>
    </> : null}
  </section>;
}
