import React, { useEffect, useState } from 'react';
import { api } from './api';
import BapTestLogin from './BapTestLogin';
const date = value => value ? new Date(value).toLocaleString('lt-LT') : 'Dar netikrinta';
const box = {border: '1px solid #334155', borderRadius: 10, padding: 18, marginBottom: 16};
export default function CustomsMonitor({ revision = 0 }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState('');
  const [historyScope, setHistoryScope] = useState('selected');
  const [historyLimit, setHistoryLimit] = useState(10);
  async function refresh() {
    setBusy(true);
    try { setData(await api('/api/v1/admin/em_vartai/monitor')); setError(''); }
    catch (e) { setError(String(e.message || e)); }
    finally { setBusy(false); }
  }
  useEffect(() => { refresh(); const timer = setInterval(refresh, 30000); return () => clearInterval(timer); }, [revision]);
  const identity = data?.identities.find(i => String(i.id) === selected) || data?.identities.find(i => i.environment === 'test') || data?.identities[0];
  const login = identity?.login;
  const messages = identity?.messages;
  const history = (data?.history || []).filter(e => historyScope === 'all' || String(e.request_id) === String(identity?.id));
  return <section aria-label="Muitinės integracijos būsena">
    <p>Naudotojo, atstovavimo, sertifikato ir ryšio patikros vienoje vietoje. Rodomi išsaugoti rezultatai su jų atlikimo laiku.</p>
    <button onClick={refresh} disabled={busy}>{busy ? 'Atnaujinama…' : 'Atnaujinti visą suvestinę'}</button>
    {error && <p role="alert" style={{color:'#fca5a5'}}>Suvestinės atnaujinti nepavyko: {error}. Ankstesni duomenys gali būti pasenę.</p>}
    {data && <>
      <p>Duomenys atnaujinti: {date(data.checked_at_utc)}. Automatiškai atnaujinama kas 30 sekundžių.</p>
      <details style={box}><summary style={{cursor:'pointer',fontWeight:700}}>Duomenų ir valdymo žemėlapis — kas iš kur valdoma</summary>
        <p>Veikiančios sistemos duomenų bazė: <strong>{data.database}</strong>. Rodomo kliento ID: {data.client_id}.</p>
        <div style={{display:'flex',flexWrap:'wrap',gap:12,alignItems:'center',marginBottom:16}}>
          <span>Windows: naudotojo raktas ir pasirašymas</span><span aria-hidden="true">→</span>
          <span>Linux: „Web Assessor“, duomenų bazė ir aplikacijos ryšys</span><span aria-hidden="true">→</span>
          <span>Muitinė: tapatybė, atstovavimas, teisės ir atsakymai</span>
        </div>
        <div style={{overflowX:'auto'}}><table style={{width:'100%',textAlign:'left'}}><thead><tr><th>Informacija</th><th>Kur saugoma</th><th>Rankinis valdymas</th></tr></thead><tbody>
          <tr><td>Įmonė / klientas</td><td>clients</td><td><a href="/client/clients">Atidaryti klientus</a></td></tr>
          <tr><td>Kliento atstovų kontaktai</td><td>client_contacts</td><td><a href="/client/admin/client-contacts">Pridėti / aktyvinti kontaktus</a></td></tr>
          <tr><td>Laiškų priskyrimas klientui</td><td>client_emails</td><td><a href="/client/admin/client-emails">Valdyti el. pašto sąrašą</a></td></tr>
          <tr><td>„Web Assessor“ paskyra ir rolė</td><td>users, roles</td><td>Atskiras paskyros administravimas; kontaktas automatiškai nesuteikia prisijungimo.</td></tr>
          <tr><td>BAP sertifikatas / naudotojas</td><td>bap_user_cert_requests; vieši CSR / CRT failai Linux saugykloje</td><td><a href="/client/admin/bap-certificates">Atidaryti sertifikatų vedlį</a>; prisijungimo patikra — šiame puslapyje.</td></tr>
          <tr><td>RIN, atstovavimas ir muitinės teisės</td><td>Muitinės sistema; patikros rezultato kopija mūsų bazėje</td><td>Keičiama muitinės portale; čia galima pakartoti patikrą.</td></tr>
          <tr><td>Modulio jungikliai</td><td>integration_modules — bendri visai sistemai</td><td><a href="#integration-settings">Keisti ir išsaugoti žemiau</a>. Serverio apribojimai taikomi papildomai.</td></tr>
          <tr><td>Serverio ryšio apribojimai / aplikacijos sertifikatas</td><td>Linux konfigūracija ir sertifikatų saugykla</td><td>Serverio administravimas; šiame lange rodomas faktinis eilės režimas.</td></tr>
          <tr><td>Deklaracijos / siuntimai</td><td>order_submissions ir susieti įvykių / bandymų įrašai</td><td><a href="/client/orders">Atidaryti užsakymą ir jo siuntimo veiksmus</a>; <a href="/client/records-archive">dokumentų archyvas</a>.</td></tr>
          <tr><td>Veiksmų istorija</td><td>audit_log</td><td>Peržiūra žemiau. Rezultatai registruojami atlikus veiksmą.</td></tr>
        </tbody></table></div>
      </details>
      {identity ? <>
        <label>Muitinės naudotojas: <select value={String(identity.id)} onChange={e => { setSelected(e.target.value); setHistoryLimit(10); }}>
          {data.identities.map(i => <option key={i.id} value={i.id}>{i.name} · prašymas Nr. {i.id} · {i.environment === 'test' ? 'TEST' : 'aplinka nepatvirtinta'}</option>)}
        </select></label>
        <div style={{...box, marginTop:16}}>
          <h3>{identity.name} — {identity.environment === 'test' ? 'TESTAVIMO APLINKA' : 'Aplinka nepatvirtinta'}</h3>
          <p>Tai muitinės tapatybė, susieta su šiuo klientu. Prisijungimas prie „Web Assessor“ lieka jūsų dabartinė paskyra.</p>
          <p><strong>Įmonė:</strong> {login?.company || identity.company || 'Nenurodyta'} · <strong>EORI:</strong> {login?.eori || identity.eori || 'Nenurodytas'}</p>
          <p><strong>RIN:</strong> {identity.rin || 'Nenurodytas'} · <strong>El. paštas:</strong> {identity.email}</p>
          <p><strong>Sertifikatas:</strong> {identity.crt_uploaded ? 'CRT įkeltas' : 'CRT neįkeltas'}; {identity.csr_uploaded ? 'CSR įkeltas' : 'CSR neįkeltas'}; atitiktis CSR: {identity.certificate?.csr_public_key_matches === true ? 'patvirtinta' : 'nepatvirtinta'}.</p>
          <p><strong>Galioja iki:</strong> {identity.certificate?.expires_at ? date(identity.certificate.expires_at) : 'Galiojimo data neužregistruota'}. Vietinės pasitikėjimo grandinės patikra: {identity.certificate?.trust_chain_verified === true ? 'patvirtinta' : 'nepatvirtinta'}.</p>
          <p style={{overflowWrap:'anywhere'}}><strong>Sertifikato atspaudas:</strong> {identity.certificate?.thumbprint_sha1 || 'Nėra'}</p>
          <p><strong>Privataus rakto vieta (užregistruota):</strong> {identity.private_key_location || 'Nenurodyta'}. Dabartinis rakto pasiekiamumas patikrinamas pasirašant naują prisijungimą.</p>
        </div>
        <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit, minmax(260px, 1fr))',gap:16}}>
          <div style={box}><h3>Prisijungimas ir atstovavimas</h3>
            <p>{login ? 'Muitinė patvirtino prisijungimą ir įmonės atstovavimą.' : 'Sėkmingos patikros dar nėra.'}</p>
            <p>Paskutinė sėkminga patikra: {date(login?.checked_at_utc)}</p>
            {identity.login_error && <p role="alert">Naujesnis bandymas nepavyko: {identity.login_error}</p>}
            <p><strong>IMDAS:</strong> {login?.imdas_profiles?.join(', ') || 'Teisės nepatvirtintos.'}</p>
            <p><strong>NTKS:</strong> {login?.ntks_profiles?.join(', ') || 'Teisės muitinės atsakyme negrąžintos / dar nepatikrintos.'}</p>
          </div>
          <div style={box}><h3>Pranešimų gavimo patikra</h3>
            {identity.messages_error && <p role="alert">Paskutinis atnaujinimas nepavyko: {identity.messages_error}. Žemiau paliktas ankstesnis rezultatas.</p>}
            {messages ? <><p>Aplinka: {messages.environment}. Operacija: {messages.operation}.</p>
              <p>HTTP: {messages.http_status}; muitinės rezultatas: {messages.result_code}.</p>
              <p>Rasta pranešimų: <strong>{messages.message_count ?? 'Nežinoma'}</strong>.</p>
              <p>Laikotarpis: {date(messages.date_from_utc)} – {date(messages.date_to_utc)}.</p>
              <p>Patikrinta: {date(messages.checked_at_utc)}.</p>
              <p>Pranešimų turinio gavimas: {messages.content_retrieval_tested ? 'patikrintas' : 'nepatikrintas'}. Deklaracijų siuntimas: {messages.submission_tested ? 'patikrintas' : 'nepatikrintas'}.</p>
            </> : <p>Pranešimų sąrašo patikra dar neužregistruota.</p>}
            <p>Testinės aplinkos rezultatai nepatvirtina darbinės aplinkos deklaracijų gavimo.</p>
          </div>
        </div>
        <BapTestLogin key={identity.id} requestId={identity.id} onChange={refresh} showResult={false} />
      </> : <p>Šiam klientui sertifikatų prašymų nėra.</p>}
      <div style={{...box, marginTop:16}}><h3>Automatinis siuntimų eilės tikrinimas</h3>
        <p><strong>{data.worker.mode === 'disabled' ? 'Išjungtas' : data.worker.mode === 'dry_run' ? 'Imitavimo režimas' : 'Neužbaigtas tinklo režimas (real_stub)'}</strong></p>
        <ul>{data.worker.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul><p>{data.worker.note}</p>
      </div>
      <div style={box}><h3>Atliktų veiksmų istorija</h3><p>Rodoma pasirinkto naudotojo istorija. Bendrus modulio pakeitimus rasite pasirinkę visus kliento veiksmus.</p>
        <label>Istorijos apimtis: <select value={historyScope} onChange={e => { setHistoryScope(e.target.value); setHistoryLimit(10); }}><option value="selected">Pasirinkto naudotojo</option><option value="all">Visi kliento veiksmai</option></select></label>
        <p>Rodoma {Math.min(historyLimit, history.length)} iš {history.length} gautų įrašų (gaunami paskutiniai 100). Laikas — jūsų kompiuterio laiko juostoje.</p>
        <div style={{overflowX:'auto'}}><table style={{width:'100%',textAlign:'left'}}><thead><tr><th>Laikas</th><th>Veiksmas</th><th>Prašymas</th><th>Rezultatas</th></tr></thead>
          <tbody>{history.slice(0, historyLimit).map(e => <tr key={e.id}><td>{date(e.at)}</td><td>{e.action}<details><summary>Įrašo duomenys</summary>{e.event_type}; operatoriaus ID: {e.user_id ?? 'sistema'}</details></td><td>{e.request_id || '—'}</td><td>{e.result?.enabled != null ? `Modulis: ${e.result.enabled ? 'įjungtas' : 'išjungtas'}; eilė: ${e.result.sync_enabled ? 'įjungta' : 'išjungta'}; tinklas: ${e.result.network_enabled ? 'įjungtas' : 'išjungtas'}` : e.result?.mode ? `Eilės režimas: ${e.result.mode}; apdorota: ${e.result.processed_count ?? 0}` : e.result?.message_count != null ? `Pranešimų: ${e.result.message_count}` : '—'}</td></tr>)}</tbody></table></div>
        {!history.length && <p>Pasirinktai apimčiai veiksmų nėra.</p>}
        {history.length > historyLimit && <button onClick={() => setHistoryLimit(n => n + 20)}>Rodyti daugiau veiksmų</button>}
      </div>
    </>}
  </section>;
}
