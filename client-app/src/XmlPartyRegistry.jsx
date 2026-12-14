import React,{useEffect,useRef,useState} from 'react';
import {apiPost} from './api';
import FieldDialog from './FieldDialog';
import PartyArchiveCreate from './PartyArchiveCreate';
import {xmlParties} from './xmlParties';
const statusText={created:'Įtraukta į registrą',existing:'Jau yra registre – nepakeista',missing_name:'Trūksta pavadinimo',invalid:'Reikia patikslinti rekvizitus'};
export default function XmlPartyRegistry({tree}){
 const [selected,setSelected]=useState(null),[guard,setGuard]=useState({dirty:false,busy:false}),[results,setResults]=useState({}),[error,setError]=useState(''),[busy,setBusy]=useState(false),[revision,setRevision]=useState(0);
 const generation=useRef(0),parties=xmlParties(tree);
 useEffect(()=>{
  const id=++generation.current;let alive=true;setResults({});setError('');setBusy(true);
  (async()=>{try{
   const rows=xmlParties(tree);
   for(let i=0;i<rows.length;i+=500){
    const response=await apiPost('/api/reference-data/parties/import-xml',{items:rows.slice(i,i+500).map(p=>({source_key:p.path,...p.party}))});
    if(!alive||id!==generation.current)return;
    setResults(prev=>({...prev,...Object.fromEntries(response.items.map(r=>[r.source_key,r]))}));
   }
  }catch(e){if(alive)setError(e.message)}finally{if(alive)setBusy(false)}})();
  return()=>{alive=false};
 },[tree,revision]);
 if(!parties.length)return null;
 function close(){if(!guard.busy&&(!guard.dirty||window.confirm('Yra neišsaugotų organizacijos duomenų. Uždaryti neišsaugojus?')))setSelected(null)}
 async function save(party){
  const {name,eori,country,city,street,postcode}=party;
  const response=await apiPost('/api/reference-data/parties/import-xml',{items:[{source_key:selected.path,name,eori,country,city,street,postcode}]});
  const row=response.items[0];
  if(!['created','existing'].includes(row.status))throw new Error(row.message||'Papildykite trūkstamą pavadinimą.');
  return row;
 }
 return <section aria-label="XML dalyviai ir organizacijų registras"><h3>XML dalyviai · bendras organizacijų registras</h3>
 <p>Dalyviai su pavadinimu automatiškai įtraukiami į jūsų kliento registrą. Pagal identifikavimo numerį jau esantys įrašai neperrašomi; jei numerio nėra, tikrinamas pavadinimas. XML ir deklaracijos duomenys nekeičiami.</p>
 {busy&&<p role="status">Tikrinamas ir papildomas organizacijų registras…</p>}
 {error&&<p role="alert">{error} <button type="button" disabled={busy} onClick={()=>setRevision(r=>r+1)}>Pakartoti registro patikrą</button></p>}
 <div className="customs-party-table"><table><thead><tr><th>Vaidmuo XML</th><th>Pavadinimas</th><th>Identifikavimo numeris / EORI</th><th>Adresas</th><th>Registras</th><th>Veiksmas</th></tr></thead><tbody>{parties.map(p=>{const result=results[p.path];return <tr key={p.path}><td>{p.label}<details><summary>Vieta XML</summary>{p.path}</details></td><td>{p.party.name||'Nenurodytas'}</td><td>{p.party.eori||'Nenurodytas'}</td><td>{[p.party.country,p.party.city,p.party.street,p.party.postcode].filter(Boolean).join(', ')||'Nenurodytas'}</td><td>{statusText[result?.status]||'Nepatikrinta'}{result?.name&&<small style={{display:'block'}}>{result.name}{result.active===false?' · Neaktyvus':''}</small>}</td><td>{!['created','existing'].includes(result?.status)&&<button type="button" disabled={busy} onClick={()=>setSelected(p)}>Papildyti ir išsaugoti registre</button>}</td></tr>})}</tbody></table></div>
 {selected&&<FieldDialog title={selected.label+' – išsaugoti organizacijų registre'} className="customs-party-dialog" onClose={close}>
 <PartyArchiveCreate initialValues={selected.party} saveRequest={save} onGuard={setGuard} standalone saveLabel="Patikrinti ir išsaugoti registre" onCancel={()=>setSelected(null)} onSaved={p=>{setResults(prev=>({...prev,[selected.path]:p}));setSelected(null)}}/>
 </FieldDialog>}
 </section>;
}
