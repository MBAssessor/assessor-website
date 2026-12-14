import React, { useEffect, useRef, useState } from 'react';
import { api } from './api';
import { accountPermission, createClientAccount, listClientAccounts } from './clientAccountFlow.mjs';

const field = { background: '#fff', color: '#202a30', border: '1px solid #aeb8bf', padding: 8 };
const button = { ...field, cursor: 'pointer' };
const messages = {
  invalid: 'Patikrinkite el. paštą ir slaptažodį (1–128 ženklai).',
  list_failed: 'Nepavyko patikrinti paskyrų. Nieko nekurta.',
  existing: 'Paskyra jau yra. Naudokite esamą įrašą; jo slaptažodis ir aktyvumas nepakeisti.',
  created: 'Kliento paskyra sukurta. Slaptažodis nerodomas ir neišsaugomas naršyklės saugyklose.',
  conflict: 'El. paštas jau naudojamas arba gautas konfliktas. Nekurkite pakartotinai; patikrinkite paskyras.',
  unknown: 'Kūrimo baigtis nepatvirtinta. Nekartokite kūrimo; pirmiausia patikrinkite paskyras.',
};

export default function ClientAccountsPanel({ client, me, onClose }) {
  const [rows, setRows] = useState([]);
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [checked, setChecked] = useState(false);
  const [message, setMessage] = useState('');
  const password = useRef(null);
  const inFlight = useRef(false);
  const allowed = accountPermission(me);

  useEffect(() => {
    let active = true;
    if (!allowed) return undefined;
    setBusy(true);
    listClientAccounts(api, me, client.id).then(users => {
      if (active) { setRows(users); setChecked(true); }
    }).catch(() => {
      if (active) setMessage(messages.list_failed);
    }).finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [client.id, me, allowed]);

  async function checkAccounts() {
    if (inFlight.current) return;
    inFlight.current = true; setBusy(true); setChecked(false);
    if (password.current) password.current.value = '';
    try {
      const users = await listClientAccounts(api, me, client.id);
      setRows(users); setChecked(true); setMessage('Paskyrų sąrašas patikrintas.');
    } catch { setMessage(messages.list_failed); }
    finally { inFlight.current = false; setBusy(false); }
  }

  async function submit(event) {
    event.preventDefault();
    if (!allowed || !checked || busy || inFlight.current) return;
    inFlight.current = true; setBusy(true);
    // Secret lives only in the password field/request RAM, never in React state.
    const secret = password.current?.value || '';
    if (password.current) password.current.value = '';
    try {
      const result = await createClientAccount(api, me, client.id, email, secret);
      if (result.rows) setRows(result.rows);
      setMessage(messages[result.kind]);
      setChecked(!['unknown', 'conflict', 'list_failed'].includes(result.kind));
    } finally { inFlight.current = false; setBusy(false); }
  }

  if (!allowed) return null;
  return (
    <section aria-label="Kliento prisijungimo paskyros" style={{ background: '#fff', color: '#202a30', border: '1px solid #aeb8bf', borderRadius: 8, padding: 16, marginBottom: 16 }}>
      <h3>Prisijungimo paskyros — {client.name} (ID {client.id})</h3>
      <p>Kontaktas nėra prisijungimo paskyra. Naujos paskyros vaidmuo: client.</p>
      <button type="button" style={button} disabled={busy} onClick={checkAccounts}>Patikrinti paskyras</button>{' '}
      <button type="button" style={button} disabled={busy} onClick={onClose}>Uždaryti</button>
      {message && <p role="status" aria-live="polite">{message}</p>}
      {!checked && <p>Paskyrų būsena dar nepatvirtinta; kūrimas užblokuotas.</p>}
      <table width="100%" cellPadding="8"><thead><tr><th>ID</th><th>El. paštas</th><th>Vaidmuo</th><th>Būsena</th></tr></thead>
        <tbody>{rows.map(u => <tr key={u.id}><td>{u.id}</td><td>{u.email}</td><td>{u.role_name}</td><td>{u.is_active ? 'Aktyvi' : 'Neaktyvi'}</td></tr>)}</tbody>
      </table>
      {checked && rows.length === 0 && <p>Šiam klientui paskyrų nėra.</p>}
      <form onSubmit={submit} autoComplete="off">
        <fieldset disabled={busy || !checked} style={{ border: 0, padding: 0, marginTop: 12 }}>
          <label>El. paštas <input style={field} type="email" value={email} maxLength={255} required onChange={e => setEmail(e.target.value)} /></label>{' '}
          <label>Slaptažodis <input style={field} ref={password} type="password" autoComplete="new-password" minLength={1} maxLength={128} required /></label>{' '}
          <button type="submit" style={button}>Sukurti client paskyrą</button>
        </fieldset>
      </form>
    </section>
  );
}
