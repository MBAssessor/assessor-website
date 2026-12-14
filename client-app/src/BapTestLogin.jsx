import SignerConnection from './SignerConnection';
import AutomaticResponseReadSettings from './AutomaticResponseReadSettings';
import React, { useEffect, useState } from 'react';

export default function BapTestLogin({ requestId, onChange, showResult = true }) {
  const [helper,setHelper]=useState(null);
  const [helperBusy,setHelperBusy]=useState(false);
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [started, setStarted] = useState(false);
  const [action, setAction] = useState('');
  const [notice, setNotice] = useState('');
  const base = `/api/admin/bap-cert-requests/${requestId}/test-login`;
  useEffect(() => {
    let cancelled = false;
    setState(null); setHelper(null); setStarted(false); setError(''); setNotice('');
    fetch(base, { credentials: 'include' }).then(r => r.ok ? r.json() : null)
      .then(data => { if (!cancelled) setState(data); }).catch(() => {
        if (!cancelled) setError('Nepavyko gauti prisijungimo patikros būsenos. Atidarykite vedlį iš naujo.');
      });
    return () => { cancelled = true; };
  }, [base]);
  const failure = async r => {
    const data = await r.json().catch(() => ({}));
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Patikra nepavyko. Bandykite iš naujo.');
  };
  const start = async (refreshMessages = false) => {
    setBusy(true); setError(''); setNotice(''); setStarted(false);
    setAction(refreshMessages ? 'Pranešimų sąrašo atnaujinimas' : 'Prisijungimo patikra');
    try {
      const r = await fetch(`${base}/start?refresh_messages=${refreshMessages}`, { method: 'POST', credentials: 'include', headers: { 'X-Bap-Action': 'test-login' } });
      if (!r.ok) await failure(r);
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement('a'); a.href = url; a.download = `BAP_${requestId}_pasirasymas.zip`; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000); setStarted(true);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); onChange?.(); }
  };
  const confirm = async file => {
    if (!file) return;
    setBusy(true); setError('');
    try {
      const form = new FormData(); form.append('file', file);
      const r = await fetch(`${base}/confirm`, { method: 'POST', credentials: 'include', headers: { 'X-Bap-Action': 'test-login' }, body: form });
      if (!r.ok) await failure(r);
      setState(old => ({ ...old, last_result: null, last_error: null }));
      const result = await r.json(); setState(old => ({ ...old, last_result: result })); setStarted(false); setNotice('Prisijungimo patikra baigta. Pranešimų atnaujinimo rezultatą, jei pasirinkote šį veiksmą, žiūrėkite suvestinėje.');
    } catch (e) { setError(e.message); }
    finally { setBusy(false); onChange?.(); }
  };
  async function refreshResult(){
    onChange?.();
    const r=await fetch(base,{credentials:'include'});if(r.ok)setState(await r.json());
  }
  async function startAutomatic(refreshMessages){
    setHelperBusy(true);setError('');
    try{
      const r=await fetch(`/api/admin/bap-cert-requests/${requestId}/helper/start?refresh_messages=${refreshMessages}`,{method:'POST',credentials:'include',headers:{'X-Bap-Action':'test-login'}});
      if(!r.ok)await failure(r);
      setHelper(old=>({...old,job_status:'queued'}));onChange?.();
    }catch(e){setError(e.message);}finally{setHelperBusy(false);}
  }
  if (!state?.available) return <>{error && <p role="alert">{error}</p>}<AutomaticResponseReadSettings requestId={requestId}/></>;
  const result = state.last_result;
  const automaticDisabled = !helper?.connected || helperBusy || ['queued','signing','confirming'].includes(helper?.job_status);
  const automaticReason = helperBusy || ['queued','signing','confirming'].includes(helper?.job_status)
    ? 'Pasirašymo užduotis vykdoma. Palaukite jos rezultato.'
    : !helper ? 'Tikrinamas Windows pagalbininko pasiekiamumas.'
    : !helper.paired ? 'Automatiniai veiksmai nepasiekiami: Windows pagalbininkas nesusietas. Susiekite jau įdiegtą pagalbininką arba naudokite rankinį pasirašymą failais.'
    : !helper.connected ? 'Pagalbininkas susietas, bet nepasiekiamas. Paleiskite jį tame Windows vartotojuje arba naudokite rankinį pasirašymą failais.'
    : 'Windows pagalbininkas pasiekiamas. Šie veiksmai tikrina prisijungimą arba gauna pranešimų sąrašą.';
  const actionStyle = disabled => ({ background: disabled ? '#e2e8f0' : '#175e42', color: disabled ? '#334155' : '#ffffff', border: '1px solid '+(disabled ? '#94a3b8' : '#175e42'), opacity: 1, cursor: disabled ? 'not-allowed' : 'pointer' });
  const automaticStatusId = `bap-automatic-status-${requestId}`;
  return <section style={{ marginTop: 20, padding: 18, background: '#fff', color: '#212529', border: '1px solid #ced4da', borderRadius: 8 }}>
    <h3>Prisijungimas prie muitinės testinės sistemos</h3>
    <p>Patikrinamas naudotojas, įmonės atstovavimas ir muitinės suteiktos teisės. Deklaracijos nesiunčiamos.</p>
    <SignerConnection requestId={requestId} onStatus={setHelper} onCompleted={refreshResult}/>
    <AutomaticResponseReadSettings requestId={requestId}/>
    <div style={{display:'flex',gap:10,flexWrap:'wrap'}}>
      <button type="button" style={actionStyle(automaticDisabled)} disabled={automaticDisabled} aria-describedby={automaticStatusId} onClick={()=>startAutomatic(false)}>Prisijungti automatiškai</button>
      <button type="button" style={actionStyle(automaticDisabled)} disabled={automaticDisabled} aria-describedby={automaticStatusId} onClick={()=>startAutomatic(true)}>Atnaujinti pranešimų sąrašą automatiškai</button>
    </div>
    <p id={automaticStatusId} role="status">{automaticReason}</p>
    <details style={{marginTop:16}}><summary>Pagalbinis rankinis pasirašymas failais</summary>
    <button type="button" style={actionStyle(busy)} disabled={busy} onClick={() => start(false)}>{busy ? 'Vykdoma…' : 'Pradėti naują prisijungimo patikrą'}</button>
    <button type="button" style={{...actionStyle(busy),marginLeft: 10}} disabled={busy} onClick={() => start(true)}>Atnaujinti testinių pranešimų sąrašą (7 dienos)</button>
    <p>Atnaujinimui taip pat reikės pasirašyti prisijungimą. Gaunamas pranešimų skaičius; deklaracijų turinys neimportuojamas.</p>
    {(busy || started) && <p role="status"><strong>{action}:</strong> {busy ? 'vykdoma, palaukite…' : 'laukiama jūsų pasirašyto failo.'}</p>}
    {notice && <p role="status">{notice}</p>}
    {started && <ol>
      <li>Išskleiskite visą atsisiųstą ZIP paketą („Extract All“).</li>
      <li>Paleiskite <strong>1_PASIRASYTI.cmd</strong> kompiuteryje, kuriame įdiegtas šis sertifikatas. Privatus raktas lieka kompiuteryje.</li>
      <li>Per 10 minučių įkelkite sukurtą <strong>…_pasirasyta.xml</strong> failą:
        <input aria-label="Pasirašytas prisijungimo failas" type="file" accept=".xml" disabled={busy} onChange={e => { confirm(e.target.files?.[0]); e.target.value = ''; }} />
      </li>
    </ol>}
    </details>
    {(error || state.last_error) && <p role="alert" style={{ color: '#a11' }}>{error || state.last_error}</p>}
    {showResult && result && <div>
      <p><strong>Paskutinė sėkminga patikra:</strong> {new Date(result.checked_at_utc).toLocaleString('lt-LT')}</p>
      <p>Prisijungimas ir atstovavimas patvirtinti: <strong>{result.company}</strong>, EORI {result.eori}.</p>
      <p><strong>IMDAS teisės:</strong> {result.imdas_profiles?.join(', ') || 'Negrąžintos.'}</p>
      <p><strong>NTKS teisės:</strong> {result.ntks_profiles?.join(', ') || 'Muitinės atsakyme negrąžintos — prieiga nepatvirtinta.'}</p>
      <p>Pranešimų siuntimas ir sinchronizacija šia patikra netikrinami.</p>
    </div>}
  </section>;
}
