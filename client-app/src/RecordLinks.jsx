import React, {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {api, apiGet} from './api';

const blank = {source_lrn:'', source_lrn_origin:'', representative_name:'', representative_eori:'', representation_status:'', order_id:'', reason:''};
export default function RecordLinks({recordId}) {
  const [saved,setSaved]=useState(null), [form,setForm]=useState(blank), [editing,setEditing]=useState(false);
  const [error,setError]=useState(''), [busy,setBusy]=useState(false), [orders,setOrders]=useState([]), [query,setQuery]=useState('');
  function accept(value) {setSaved(value);setForm({...blank,...Object.fromEntries(Object.keys(blank).filter(k=>k!=='reason').map(k=>[k,value[k]??'']))});}
  useEffect(()=>{let alive=true;setSaved(null);setEditing(false);setError('');
    apiGet(`/api/records/${recordId}/links`).then(v=>{if(alive)accept(v)}).catch(e=>{if(alive)setError(e.message)});
    return ()=>{alive=false};
  },[recordId]);
  useEffect(()=>{if(!editing)return; let alive=true;
    const timer=setTimeout(()=>apiGet(`/api/records/${recordId}/link-options?q=${encodeURIComponent(query)}`).then(v=>{if(alive)setOrders(v)}).catch(e=>{if(alive)setError(e.message)}),250);
    return ()=>{alive=false;clearTimeout(timer)};
  },[editing,query,recordId]);
  const change=(key,value)=>setForm(old=>({...old,[key]:value}));
  async function save(e) {
    e.preventDefault();setBusy(true);setError('');
    try {
      const payload={...form,version:saved.version,order_id:form.order_id?Number(form.order_id):null};
      for(const k of Object.keys(blank))if(k!=='reason'&&k!=='order_id')payload[k]=String(form[k]).trim()||null;
      if(!payload.source_lrn)payload.source_lrn_origin=null;
      accept(await api(`/api/records/${recordId}/links`,{method:'PUT',body:JSON.stringify(payload)}));setEditing(false);
    } catch(e) {setError(e.message)} finally{setBusy(false)}
  }
  async function reload() {setError('');try{accept(await apiGet(`/api/records/${recordId}/links`));setEditing(false)}catch(e){setError(e.message)}}
  return <section style={{borderTop:'1px solid #475569',paddingTop:16}} aria-label="Deklaracijos ryšiai">
    <h4>Šaltinio duomenys ir ryšiai</h4>
    {error&&<p role="alert" style={{color:'#991b1b'}}>{error}</p>}
    {!saved&&!error&&<p role="status">Įkeliami ryšiai…</p>}
    {saved&&<>
      <p>Klientas: <strong>{saved.client_name||'Nenurodytas'}</strong></p>
      <p>Šaltinio LRN: <strong>{saved.source_lrn||'Nenurodytas'}</strong>{saved.source_lrn_origin&&` · Kilmė: ${{manual:'įvesta rankiniu būdu',xml:'XML laukas',filename:'failo pavadinimas'}[saved.source_lrn_origin]} (operatoriaus nurodyta)`}</p>
      <p>Atstovas: <strong>{saved.representative_name||'Pavadinimas nenurodytas'}</strong> · EORI: {saved.representative_eori||'Nenurodytas'} · Atstovavimo kodas: {saved.representation_status||'Nenurodytas'}</p>
      <p>Susijęs užsakymas: {saved.order_id&&saved.order_no?<Link to={`/orders/${saved.order_id}`}>{saved.order_no}</Link>:'Nesusietas'}</p>
      {saved.version>0&&<p>Pakeitimo versija: {saved.version} · Pakeitė naudotojas Nr. {saved.updated_by_user_id} · {saved.updated_at}</p>}
      {!editing&&saved.can_edit&&<button onClick={()=>setEditing(true)}>Redaguoti šaltinio duomenis ir ryšius</button>}
      {editing&&<form onSubmit={save}>
        <p>Vidinis LRN nekeičiamas. Šaltinio duomenys įrašomi pagal jūsų patvirtinimą.</p>
        <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(230px,1fr))',gap:12}}>
          <label>Šaltinio LRN<input value={form.source_lrn} maxLength={64} onChange={e=>change('source_lrn',e.target.value)}/></label>
          <label>LRN kilmė<select value={form.source_lrn_origin} required={Boolean(form.source_lrn.trim())} onChange={e=>change('source_lrn_origin',e.target.value)}><option value="">Pasirinkite</option><option value="xml">XML laukas</option><option value="filename">Failo pavadinimas</option><option value="manual">Įvesta rankiniu būdu</option></select></label>
          <label>Atstovo pavadinimas<input value={form.representative_name} maxLength={255} onChange={e=>change('representative_name',e.target.value)}/></label>
          <label>Atstovo EORI<input value={form.representative_eori} maxLength={64} onChange={e=>change('representative_eori',e.target.value)}/></label>
          <label>Atstovavimo kodas<select value={form.representation_status} onChange={e=>change('representation_status',e.target.value)}><option value="">Nenurodytas</option><option value="2">2</option><option value="3">3</option></select></label>
          <label>Ieškoti kliento užsakymo<input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Numeris arba pavadinimas"/></label>
          <label>Susijęs užsakymas<select value={form.order_id} onChange={e=>change('order_id',e.target.value)}><option value="">Nesusietas</option>{form.order_id&&!orders.some(o=>String(o.id)===String(form.order_id))&&<option value={form.order_id}>{saved.order_no||`Nr. ${form.order_id}`}</option>}{orders.map(o=><option key={o.id} value={o.id}>{o.order_no} — {o.title}</option>)}</select><small>Rodoma iki 50 to paties kliento užsakymų. Paieška susiaurina sąrašą.</small></label>
          <label>Pakeitimo priežastis<input required minLength={3} maxLength={500} value={form.reason} onChange={e=>change('reason',e.target.value)}/></label>
        </div>
        <div style={{display:'flex',gap:12,marginTop:12}}><button disabled={busy}>{busy?'Išsaugoma…':'Išsaugoti ryšius'}</button><button type="button" disabled={busy} onClick={()=>{accept(saved);setEditing(false)}}>Atšaukti</button></div>
      </form>}
    </>}
    <button type="button" disabled={busy} onClick={reload} style={{marginTop:12}}>Atnaujinti ryšių duomenis</button>
  </section>;
}
