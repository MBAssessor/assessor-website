import React from 'react';
import { Link } from 'react-router-dom';
import { documentKindLabel } from '../../documentRegisterPreview.js';

export default function SavedDocumentRegister({ snapshot }) {
  if (!snapshot || snapshot.scope !== 'saved_document_register' || snapshot.read_only !== true
      || snapshot.can_edit !== false || snapshot.can_apply !== false
      || snapshot.source_current !== null || !Array.isArray(snapshot.documents)
      || !Array.isArray(snapshot.history)) {
    return <section role="status"><h3>Išsaugotas dokumentų registras</h3><p>Patvirtinto registro peržiūra nepasiekiama. Tai nėra prarastų duomenų įrodymas.</p></section>;
  }
  const applied = snapshot.applied;
  const invoice = applied?.invoice_confirmation;
  return <section aria-label="Išsaugotas dokumentų registras" style={{ background: '#fff', color: '#202a30', border: '1px solid #64748b', padding: 16, margin: '20px 0', borderRadius: 6 }}>
    <h3>Išsaugotas dokumentų registras — tik peržiūra</h3>
    <p>Juodraštis #{snapshot.draft_id} patvirtintas. Registro versija {snapshot.revision}. Rodomi išsaugoti žmogaus sprendimai; dabartinis originalų aktualumas čia iš naujo netikrinamas.</p>
    <p>Redagavimas ir pakartotinis perkėlimas neleidžiami. Tai nėra deklaracijos parengtis ar leidimas siųsti muitinei. Neužpildyti ir nepatvirtinti duomenys lieka TODO.</p>
    {Number.isSafeInteger(snapshot.order_id) && snapshot.order_id > 0 ? <p><Link to={'/orders/' + snapshot.order_id}>Susijęs užsakymas #{snapshot.order_id} ir originalai</Link></p> : null}
    <div style={{ overflowX: 'auto' }}><table style={{ width: '100%', borderCollapse: 'collapse' }}>
      <caption>Išsaugotos loginės dokumentų ribos ir rekvizitai</caption>
      <thead><tr>{['Dokumentas / puslapiai', 'Rūšis', 'Numeris', 'Data / išdavėjas', 'Žmogaus sprendimas'].map(label => <th key={label} scope="col" style={{ padding: 8, textAlign: 'left' }}>{label}</th>)}</tr></thead>
      <tbody>{snapshot.documents.map(row => <tr key={row.logical_id}>
        <td style={{ padding: 8 }}>#{row.document_id} · {row.page_start}–{row.page_end} psl.<br /><small>{row.logical_id}</small></td>
        <td>{documentKindLabel(row.document_kind)}</td><td>{row.document_number || 'TODO'}</td>
        <td>{row.document_date || row.issue_date || 'TODO'}<br />{row.issuer || 'TODO'}</td>
        <td>{row.confirmed === true ? 'Patvirtinta peržiūroje' : 'Nepatvirtinta — TODO'}{applied?.review_revision === snapshot.review_revision && applied?.logical_ids?.includes(row.logical_id) ? ' · Perkelta' : ''}</td>
      </tr>)}</tbody>
    </table></div>
    {applied ? <div><h4>Išsaugotas perkėlimo kvitas</h4><p>Peržiūros versija {applied.review_revision}; perkėlimo versija {applied.revision}; veikėjas #{applied.actor_id}; {applied.recorded_at}.</p>
      <p style={{ overflowWrap: 'anywhere' }}>Kvitas: {applied.receipt_sha256}<br />Tuometinis šaltinių fingerprint: {applied.source_fingerprint}</p>
      {invoice ? <p>Sąskaitos patvirtinimas: dokumentas #{invoice.document_id}, {invoice.page_start}–{invoice.page_end} psl.; {invoice.total_amount} {invoice.currency}; {invoice.invoice_date}. Tai išsaugoti rekvizitai, ne naujas nuskaitymas.</p> : <p>Sąskaitos rekvizitų patvirtinimo kvite nėra — TODO.</p>}
    </div> : <p>Perkėlimo kvito nėra — TODO.</p>}
    <p>Istorija: {snapshot.history.length} įrašų. Atskiri „Draft Fields (MVP)“ laukai šio registro automatiškai nekopijuoja.</p>
  </section>;
}
