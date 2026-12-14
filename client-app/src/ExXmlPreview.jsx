import React, {useEffect, useRef, useState} from 'react';
import {apiPost} from './api';
import {exXsdIssuePath} from './exXsdNavigation';

export default function ExXmlPreview({recordId, datasetId, version, declaration, onNavigate}) {
  const [xml, setXml] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const request = useRef(0);
  const [check, setCheck] = useState(null);
  useEffect(() => {
    ++request.current; setXml(''); setError(''); setBusy(false); setCheck(null);
    return () => { ++request.current; };
  }, [recordId, datasetId, version]);
  async function preview() {
    const id = ++request.current;
    setBusy(true); setError(''); setXml(''); setCheck(null);
    try {
      const out = await apiPost(`/api/records/${recordId}/dataset/${datasetId}/xml_preview`);
      if (id === request.current) { setXml(String(out.xml_text || '')); setCheck(out.xsd_validation || null); }
    } catch (e) { if (id === request.current) setError(e.message); }
    finally { if (id === request.current) setBusy(false); }
  }
  return <section aria-label="Išsaugoto EX blanko XML peržiūra">
    <button disabled={busy || !datasetId} onClick={preview}>{busy ? 'Rengiama XML peržiūra…' : 'Peržiūrėti išsaugoto blanko XML'}</button>
    {error && <p role="alert">{error}</p>}
    {xml && <details open><summary>XML · išsaugota {version} versija</summary>
      <p role="status">Juodraščio duomenų peržiūra. Tai nėra muitinei teikiamas IE515 pranešimas. Duomenys nepakeisti ir muitinei nesiunčiami.</p>
      {check && <section aria-label="EX XSD struktūros patikra">
        <strong>{!check.checked ? 'XSD patikra neatlikta' : check.valid ? 'Deklaracijos duomenų XSD struktūra atitinka' : 'Deklaracijos duomenų XSD struktūra neatitinka'}</strong>
        <p>Tikrinama išsaugota duomenų struktūra su archyvo LRN pagal iMDAS 3.10. Pranešimo apvalkalas, parašas ir perdavimo taisyklės netikrinti. Atitinkanti struktūra savaime nepatvirtina pasirengimo deklaruoti.</p>
        {check.empty_optional_elements_omitted > 0 && <p>Patikros kopijoje praleisti tušti neprivalomi elementai: {check.empty_optional_elements_omitted}. Originalūs blanko duomenys ir žemiau rodoma XML peržiūra nepakeisti.</p>}
        {Array.isArray(check.issues) && check.issues.length > 0 && <details open><summary>XSD pastabos ({check.total_issues})</summary><ul style={{maxHeight:230,overflow:'auto'}}>{check.issues.map((issue,i)=>{const path=exXsdIssuePath(issue,declaration);return <li key={i}>{issue}{path&&onNavigate&&<button type="button" onClick={()=>onNavigate(path)}>Atverti blanko lauką</button>}</li>})}</ul>{check.issues_truncated && <p>Rodomos pirmos 100 pastabų.</p>}</details>}
      </section>}
      <pre tabIndex={0} style={{maxHeight:420, overflow:'auto', whiteSpace:'pre-wrap', overflowWrap:'anywhere'}}>{xml}</pre>
      <button onClick={() => setXml('')}>Uždaryti XML peržiūrą</button>
    </details>}
  </section>;
}
