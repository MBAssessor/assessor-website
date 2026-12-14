import React, { useEffect, useRef, useState } from 'react';
import { apiGet, apiPost } from './api';
import { useAuth } from './auth';
import CustomsForm from './CustomsForm';

const RECORD_TYPES = ['EX', 'IM', 'TR', 'LSD', 'TIR', 'CMR'];

export default function NewRecordForm({onCreated,preferredType='',initiallyOpen=false}) {
  const {me} = useAuth();
  const [type, setType] = useState(RECORD_TYPES.includes(preferredType) ? preferredType : '');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const pending = useRef(false);
  const typeChosen = useRef(false), profileChosen = useRef(false);
  const [catalog,setCatalog]=useState([]),[profile,setProfile]=useState(''),[opened,setOpened]=useState('');
  const newProfiles = catalog.filter(p=>p.mode==='new_declaration');
  const selectedProfile = newProfiles.find(p=>p.id===profile);
  useEffect(()=>{let active=true;apiGet('/api/record-templates/forms/catalog').then(d=>{if(active)setCatalog(d.items)}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[]);
  useEffect(()=>{
    const contextType = RECORD_TYPES.includes(preferredType) ? preferredType : '';
    if (!typeChosen.current) setType(contextType);
    if (!profileChosen.current) {
      const matches = catalog.filter(p=>p.mode==='new_declaration' && p.record_type===contextType);
      setProfile(contextType && matches.length===1 ? matches[0].id : '');
    }
  },[preferredType,catalog]);
  async function create(e) {
    e.preventDefault();
    if (pending.current || !RECORD_TYPES.includes(type)) return;
    pending.current = true; setBusy(true); setError('');
    try {
      const record = await apiPost('/api/records', {record_type:type, status:'draft'});
      onCreated(record);
    } catch (err) { setError(String(err.message || err)); }
    finally { pending.current = false; setBusy(false); }
  }
  return <details open={initiallyOpen||undefined} style={{border:'1px solid #475569', borderRadius:10, padding:18, marginBottom:16}}>
    <summary style={{cursor:'pointer', fontWeight:700}}>Naujas dokumentas</summary>
    <p>Vidinį LRN sistema suteikia išsaugodama įrašą. Formatas: metai + L + 303317642 + 90 + penkių skaitmenų seka.</p>
    <p>Klientas: jūsų paskyros klientas (ID {me?.client_id ?? '—'}). Sukuriamas juodraštis; muitinei niekas nesiunčiama.</p>
    <h3>Pildyti pagal muitinės šabloną</h3>
    {!opened?<><label>Dokumento šablonas <select value={profile} onChange={e=>{profileChosen.current=true;setProfile(e.target.value)}}><option value="">Pasirinkite dokumento šabloną</option>{newProfiles.map(p=><option value={p.id} key={p.id}>{p.record_type} · {p.label} · {p.message} v{p.version}</option>)}</select></label> <button disabled={!selectedProfile} onClick={()=>{if(selectedProfile)setOpened(selectedProfile.id)}}>Pradėti pildyti</button></>:<CustomsForm key={opened} profileId={opened} onCancel={()=>setOpened('')} onSaved={r=>{setOpened('');onCreated(r)}}/>}
    <details style={{marginTop:18}}><summary>Visų muitinės dokumentų ir pranešimų laukų katalogas ({catalog.length})</summary><p>Naujas deklaracijas pildykite aukščiau. Taisymus ir kitus susijusius pranešimus renkame konkrečios deklaracijos kortelėje. Muitinės atsakymų formos skirtos duomenų peržiūrai.</p><MessageCatalog catalog={catalog}/></details>
    <details style={{marginTop:18}}><summary>Sukurti tik archyvo kortelę be muitinės laukų</summary>
    <form onSubmit={create} style={{display:'flex', gap:12, flexWrap:'wrap', alignItems:'center'}}>
      <label>Deklaracijos tipas <select value={type} disabled={busy} onChange={e=>{typeChosen.current=true;setType(e.target.value)}}>
        <option value="">Pasirinkite deklaracijos tipą</option>
        <option value="EX">EX — eksportas</option><option value="IM">IM — importas</option><option value="TR">TR — tranzitas</option>
        <option value="LSD">LSD</option><option value="TIR">TIR</option><option value="CMR">CMR</option>
      </select></label>
      <button disabled={busy || !RECORD_TYPES.includes(type)}>{busy ? 'Išsaugoma…' : 'Sukurti ir suteikti LRN'}</button>
    </form>
    </details>
    {error && <p role="alert" style={{color:'#991b1b'}}>{error}</p>}
  </details>;
}

export function MessageCatalog({catalog}){
 const [query,setQuery]=useState(''),[chosen,setChosen]=useState('');
 const rows=catalog.filter(p=>(p.message+' '+p.label+' '+(p.record_type||'')).toLowerCase().includes(query.toLowerCase()));
 return <><label>Ieškoti tipo arba pavadinimo<input value={query} onChange={e=>setQuery(e.target.value)}/></label><p>Rodoma {rows.length} iš {catalog.length}</p><select aria-label="Pranešimų katalogas" value={chosen} onChange={e=>setChosen(e.target.value)} style={{maxWidth:'100%'}}><option value="">Pasirinkite pranešimą</option>{rows.map(p=><option key={p.id} value={p.id}>{p.message} · {p.label} · {p.direction==='incoming'?'Gaunamas':p.direction==='outgoing'?'Siunčiamas':'Paskirtis tikslinama'}</option>)}</select>{chosen&&<CustomsForm key={chosen} profileId={chosen} readOnly/>}</>;
}
