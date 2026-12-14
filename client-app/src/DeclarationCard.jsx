import XmlPartyRegistry from './XmlPartyRegistry';
import CustomsMessages from './CustomsMessages';
import React, { useRef, useState } from 'react';
import NewFromTemplate, {SavedTemplate} from './NewFromTemplate';
import RecordLinks from './RecordLinks';
import { readDeclarationXml } from './declarationXml';
import {apiGet} from './api';

const panel = {border:'1px solid #475569', borderRadius:10, padding:18, marginBottom:16, background:'var(--declaration-panel, #0f172a)', color:'var(--declaration-text, #e2e8f0)'};
const grid = {display:'grid', gridTemplateColumns:'repeat(auto-fit, minmax(min(220px, 100%), 1fr))', gap:16};
function Field({label, value, note}) {
  return <div><div style={{color:'var(--declaration-muted, #94a3b8)', fontSize:13}}>{label}</div><div style={{fontWeight:600, overflowWrap:'anywhere'}}>{value ?? 'Nenurodyta'}</div>{note && <small style={{color:'var(--declaration-muted, #cbd5e1)'}}>{note}</small>}</div>;
}
function Party({title, data}) {
  return <section style={panel}><h4 style={{marginTop:0}}>{title}</h4><Field label="Pavadinimas" value={data?.name}/><Field label="Identifikavimo numeris / EORI" value={data?.eori || data?.identificationNumber}/></section>;
}
export function DeclarationCard({data, local = false, onSaved, onCreated}) {
  return <section aria-label="Deklaracijos suvestinė" style={panel}>
    <h3 style={{marginTop:0}}>{local&&data.message_type==='IE513'?'IE513 · eksporto deklaracijos taisymo pranešimo šaltinis':data.record_type === 'EX' ? 'Eksporto deklaracija' : data.record_type === 'IM' ? 'Importo deklaracija' : 'Deklaracijos kortelė'}</h3>
    {local && <p role="status" style={{color:'var(--declaration-notice, #fde68a)'}}>Vietinė XML peržiūra. Duomenys neįrašyti į archyvą, vidinis LRN dar nesuteiktas. Muitinės būsena šiuo failu nepatvirtinama.</p>}
    {local&&data.message_type==='IE513'&&<p role="status" className="declaration-source-purpose">IE513 yra prašymas taisyti eksporto deklaraciją. Čia peržiūrimas jo duomenų šaltinis. Toliau galima sukurti naują nepateiktą juodraštį iš deklaracijos duomenų; originalus IE513 pranešimas, jo MRN, apvalkalas ir priedai į archyvą neįkeliami. Tai nėra priimtos deklaracijos taisymo registravimas ar siuntimas muitinei.</p>}
    <div style={grid}>
      <Field label="MRN" value={data.mrn} note={local ? 'Šaltinis: Declaration/mrn' : 'Šaltinis: archyvo įrašas'}/>
      <Field label={local ? "Šaltinio LRN (XML)" : "LRN"} value={data.lrn} note={local ? 'Šaltinis: Declaration/lrn' : 'Šaltinis: archyvo įrašas'}/>
      {data.suggested_lrn && <Field label="Šaltinio LRN iš failo pavadinimo" value={data.suggested_lrn} note="XML lauko nėra. Reikia operatoriaus patvirtinimo."/>}
      <Field label="Pranešimo tipas" value={data.message_type || data.last_message_type}/>
      {!local && <Field label="Archyvo būsena" value={data.status}/>}
      <Field label="Klientas sistemoje" value={data.client_id ? `Kliento ID: ${data.client_id}` : 'Nesusietas'} note="Deklaranto ar atstovo numeris savaime nenustato kliento."/>
      {local && <Field label="Susijęs užsakymas" value="Nesusietas"/>}
    </div>
    {!local && data.id && <SavedTemplate recordId={data.id} onSaved={onSaved} onCreated={onCreated}/>}
    <div style={{...grid, marginTop:20}}><Party title="Deklarantas pagal XML" data={data.declarant || data.declarant_snapshot_json}/>{local && <Party title="Atstovas" data={data.representative}/>}</div>
    {data.representation_status && <p>Atstovavimo būdo kodas XML: <strong>{data.representation_status}</strong></p>}
    {local && data.message_type !== 'IE515' && <XmlPartyRegistry key={data.source+'-'+data.message_id} tree={data.template}/>}
    {local && <details open={data.message_type === 'IE515' || undefined}><summary>{data.message_type==='IE515'?'Naršyklės pateikta XML importo kilmė ir neperkeliami laukai':'Duomenų kilmė ir neperkeliami laukai'}</summary><p style={{overflowWrap:'anywhere'}}>Failas: {data.source}</p>{data.sha256&&<p style={{overflowWrap:'anywhere'}}>Naršyklėje apskaičiuota SHA-256: {data.sha256}</p>}<p>Pranešimo ID: {data.message_id || 'Nenurodytas'}</p><p>Parengimo laikas XML: {data.prepared_at || 'Nenurodytas'}</p><p>Šalys skaitomos iš atskirų Declaration/Declarant ir Declaration/Representative elementų.</p>{data.message_type==='IE515'&&<><p>Serveris originalaus XML failo netikrino. Jis neįkeliamas ir nesaugomas serveryje.</p><p>Šaltinio LRN, MRN, pranešimo apvalkalas, parašas ir priedai į naują juodraštį nekopijuojami. Šalių registras automatiškai nekeičiamas.</p><p>Šiame faile praleisti keliai:</p><ul>{data.omitted_paths.map(path=><li key={path} style={{overflowWrap:'anywhere'}}>{path}</li>)}</ul></>}</details>}
    {!local && data.id && <><RecordLinks key={'links-'+data.updated_at} recordId={data.id}/><CustomsMessages key={'messages-'+data.updated_at} recordId={data.id} onSaved={onSaved}/></>}
    {!local && <p>Susietų dokumentų: {data.documents?.length ?? 0}. Naujausi muitinės pranešimai pateikti skiltyje „Pranešimai“.</p>}
  </section>;
}
export default function DeclarationXmlPreview({onCreated,initiallyOpen=false}) {
  const [data, setData] = useState(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  async function readFile(e) {
    const file = e.target.files?.[0]; const id = ++sequence.current;
    setData(null); setError(''); setBusy(Boolean(file));
    if (!file) return;
    try {
      if (file.size > 12 * 1024 * 1024) throw new Error('XML failas per didelis (iki 12 MB).');
      const bytes = await file.arrayBuffer();
      let text;
      try { text = new TextDecoder('utf-8', {fatal:true}).decode(bytes); }
      catch { throw new Error('XML koduotė nepalaikoma arba failas nėra taisyklingas UTF-8.'); }
      const declaredEncoding = text.match(/^\s*<\?xml\s+[^?]*encoding\s*=\s*["']([^"']+)["']/i)?.[1];
      if (declaredEncoding && !/^utf-8$/i.test(declaredEncoding)) throw new Error('Palaikoma tik UTF-8 XML koduotė.');
      const ie515 = /<(?:[A-Za-z_][\w.-]*:)?IE515(?:\s|>)/.test(text);
      const schema = ie515 ? (await apiGet('/api/record-templates/forms/catalog/ex-ie515-3.10')).tree : null;
      const result = readDeclarationXml(text, file.name, schema);
      if (result.message_type === 'IE515') {
        const digest = await crypto.subtle.digest('SHA-256', bytes);
        result.sha256 = Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('');
      }
      if (id === sequence.current) setData(result);
    } catch (err) { if (id === sequence.current) setError(err.message); }
    finally { if (id === sequence.current) setBusy(false); }
  }
  return <details className="declaration-xml-preview" open={initiallyOpen||undefined} style={panel}><summary style={{cursor:'pointer', fontWeight:700}}>Peržiūrėti Avildos deklaracijos XML</summary>
    <p>Pasirinkite IE413 (importas), IE513 arba IE515 (eksportas). XML skaitomas naršyklėje. IE413 ir IE513 dalyviai su pavadinimu įtraukiami į organizacijų registrą pagal esamą tvarką. IE515 importas registro nekeičia; prieš naujo juodraščio išsaugojimą galėsite redaguoti laukus. Muitinei niekas nesiunčiama.</p>
    <label>Avildos XML failas <input type="file" accept=".xml,application/xml,text/xml" onChange={readFile}/></label>
    {busy && <p role="status">Skaitomas dokumentas…</p>}{error && <p role="alert" style={{color:'#fecaca'}}>{error}</p>}
    {data && <div style={{marginTop:16}}><DeclarationCard data={data} local/><NewFromTemplate key={sequence.current} source={data} onCreated={onCreated}/></div>}
  </details>;
}
