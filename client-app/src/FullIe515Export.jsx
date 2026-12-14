import {useEffect, useRef, useState} from 'react';
import {apiPost} from './api';

const senderRoles = [
  {value: 'declarant', label: 'Deklarantas', tag: 'Declarant'},
  {value: 'representative', label: 'Atstovas', tag: 'Representative'},
];

function savedIdentification(declaration, tag) {
  const party = declaration?.children?.find(child => child.tag === tag);
  const value = party?.children?.find(child => child.tag === 'identificationNumber')?.text;
  return typeof value === 'string' ? value.trim() : '';
}

function issueText(issue) {
  if (typeof issue === 'string') return issue;
  if (!issue || typeof issue !== 'object') return 'Nežinoma XSD pastaba.';
  const message = issue.message || issue.detail || issue.reason || 'Nežinoma XSD pastaba.';
  return issue.path ? `${issue.path}: ${message}` : String(message);
}

function downloadXml(xml, recordId, versionNo) {
  const url = URL.createObjectURL(new Blob([xml], {type: 'application/xml;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = `ie515-${recordId}-v${versionNo}.xml`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function Ie515Export({recordId, datasetId, versionNo, declaration}) {
  const [senderRole, setSenderRole] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [downloadStarted, setDownloadStarted] = useState(false);
  const request = useRef(0);

  useEffect(() => {
    request.current += 1;
    setSenderRole('');
    setBusy(false);
    setError('');
    setResult(null);
    setDownloadStarted(false);
    return () => { request.current += 1; };
  }, [recordId, datasetId]);

  const available = Object.fromEntries(senderRoles.map(role => [
    role.value, Boolean(savedIdentification(declaration, role.tag)),
  ]));

  async function exportFullIe515() {
    if (!recordId || !datasetId || !senderRole || !available[senderRole]) return;
    const current = ++request.current;
    setBusy(true);
    setError('');
    setResult(null);
    setDownloadStarted(false);
    try {
      const out = await apiPost(
        `/api/records/${recordId}/dataset/${datasetId}/ie515_export`,
        {sender_role: senderRole},
      );
      if (request.current !== current) return;
      setResult(out && typeof out === 'object' ? out : {});
      const check = out?.xsd_validation;
      if (typeof out?.xml_text === 'string' && out.xml_text.trim() &&
          check?.checked === true && check?.valid === true &&
          check?.scope === 'IE515_FULL_DOCUMENT') {
        downloadXml(out.xml_text, recordId, versionNo);
        setDownloadStarted(true);
      }
    } catch (cause) {
      if (request.current === current) setError(cause.message || 'Nepavyko parengti IE515 XML.');
    } finally {
      if (request.current === current) setBusy(false);
    }
  }

  const check = result?.xsd_validation;
  const downloadable = typeof result?.xml_text === 'string' && Boolean(result.xml_text.trim()) &&
    check?.checked === true && check?.valid === true && check?.scope === 'IE515_FULL_DOCUMENT';
  let checkLabel = '';
  if (result) {
    if (downloadable) checkLabel = downloadStarted
      ? 'Pilno IE515 XML XSD patikra sėkminga. Atsisiuntimas pradėtas.'
      : 'Pilno IE515 XML XSD patikra sėkminga. Failo atsisiųsti nepavyko.';
    else if (check?.scope !== 'IE515_FULL_DOCUMENT') checkLabel = 'Pilno IE515 dokumento patikra nepatvirtinta. Failas neatsisiųstas.';
    else if (check.checked !== true) checkLabel = 'XSD patikra neatlikta. Failas neatsisiųstas.';
    else if (check.valid !== true) checkLabel = 'IE515 XML neatitinka XSD. Failas neatsisiųstas.';
    else checkLabel = 'Serveris negrąžino pilno IE515 XML. Failas neatsisiųstas.';
  }

  return <section aria-label="Pilno IE515 XML eksportas" style={{borderTop: '1px solid #475569', marginTop: 20, paddingTop: 16}}>
    <h3>Pilnas IE515 XML</h3>
    <p>Eksportuojama išsaugota {versionNo} versija pagal 3.10 schemą. Failas yra nepasirašytas ir skirtas vietiniam naudojimui arba pakartotiniam importui. Šis veiksmas nieko automatiškai nesiunčia muitinei.</p>
    <label style={{display: 'block', marginBottom: 8}}>Siuntėjas
      <select value={senderRole} onChange={event => {
        request.current += 1;
        setSenderRole(event.target.value);
        setBusy(false);
        setError('');
        setResult(null);
        setDownloadStarted(false);
      }} style={{display: 'block', marginTop: 4}}>
        <option value="">Pasirinkite siuntėją</option>
        {senderRoles.map(role => <option key={role.value} value={role.value} disabled={!available[role.value]}>{role.label}{available[role.value] ? '' : ' — nėra išsaugoto identifikavimo numerio'}</option>)}
      </select>
    </label>
    <p style={{marginTop: 4}}>Siuntėjo nuoroda į išsaugotą deklarantą arba atstovą. Nuoroda naudojama pasirinktam išsaugotos deklaracijos identifikavimo laukui.</p>
    {!available.declarant && !available.representative && <p role="status">Eksportui reikia išsaugoto deklaranto arba atstovo identifikavimo numerio.</p>}
    <button type="button" disabled={busy || !senderRole || !available[senderRole]} onClick={exportFullIe515}>{busy ? 'Ruošiamas pilnas IE515 XML…' : 'Atsisiųsti pilną IE515 XML'}</button>
    {error && <p role="alert">{error}</p>}
    {result && <section aria-label="Pilno IE515 XML patikros rezultatas" aria-live="polite">
      <p><strong>{checkLabel}</strong></p>
      {check?.schema_version && <p>Naudota XSD versija: {check.schema_version}.</p>}
      {result.envelope && <dl>
        <dt>Siuntėjas pagal išsaugotą deklaraciją</dt><dd>{result.envelope.messageSender || 'Nenurodytas'}</dd>
        <dt>LRN iš išsaugoto įrašo</dt><dd>{result.envelope.lrn || 'Nenurodytas'}</dd>
        <dt>Serverio parengimo laikas</dt><dd>{result.envelope.preparationDateAndTime || 'Nenurodytas'}</dd>
        <dt>Serverio pranešimo numeris</dt><dd>{result.envelope.messageIdentification || 'Nenurodytas'}</dd>
      </dl>}
      <p>XSD tikrina XML struktūrą. Ji nepatvirtina visų verslo taisyklių ar muitinės priėmimo. Šis eksportas nėra paruoštas automatiškai pateikti muitinei.</p>
      {Array.isArray(check?.issues) && check.issues.length > 0 && <details open>
        <summary>XSD pastabos ({check.total_issues ?? check.issues.length})</summary>
        <ul>{check.issues.map((issue, index) => <li key={index} style={{overflowWrap: 'anywhere'}}>{issueText(issue)}</li>)}</ul>
      </details>}
    </section>}
  </section>;
}
