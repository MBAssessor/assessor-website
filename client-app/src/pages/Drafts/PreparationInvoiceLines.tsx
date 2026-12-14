import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from "react";
import { preparationGet, preparationPost } from "../../api/orderDrafts";
import PreparationLineValues from "./PreparationLineValues";
import {lineChoicePayload, validLineChoiceState} from '../../lineChoiceReview.js';

const labels = { description: "Aprašymas", quantity: "Kiekis", unit: "Vienetas", unit_price: "Vieneto kaina", line_amount: "Eilutės suma", currency: "Valiuta", net_weight: "Neto masė", gross_weight: "Bruto masė", mass_unit: "Masės vienetas" };
const notices = {
  structured_rows_invalid: "Lentelės duomenų patikrinti nepavyko.",
  structured_rows_limited: "Pasiekta lentelių peržiūros riba. Šio dokumento eilutės nepateikiamos kaip pilnas sąrašas.",
  table_structure_uncertain: "Yra sujungtų langelių ar neaiškių lentelės ribų; jų eilutės neinterpretuotos.",
  table_headers_ambiguous: "Lentelės stulpelių pavadinimai dviprasmiai.",
  logical_document_boundaries_unverified: "Viename faile esančių dokumentų ribos dar nepatvirtintos.",
  invoice_line_limit: "Pasiekta bendra prekių eilučių peržiūros riba.",
  line_quantity_unavailable: "Eilutės be aiškaus kiekio neinterpretuotos kaip prekių eilutės.",
  line_description_unavailable: "Daliai eilučių trūksta aiškaus prekės aprašymo.",
};
export default function PreparationInvoiceLines({ draftId, sources, disabled, onSelectionChange }) {
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [choices, setChoices] = useState(null);
  const [choiceBusy, setChoiceBusy] = useState(false);
  const [choiceMessage, setChoiceMessage] = useState('');
  const pendingChoice = useRef(null);
  const generation = useRef(0);
  const activeKey = useRef("");
  const sourceKey = `${draftId}:${sources?.evidence_fingerprint || ""}`;
  activeKey.current = sourceKey;
  useEffect(() => { ++generation.current; setResult(null); setSelected([]); setError(""); setBusy(false);
    setChoices(null); setChoiceBusy(false); setChoiceMessage(''); pendingChoice.current = null;
  }, [draftId, sources?.evidence_fingerprint]);
  useEffect(() => {
    onSelectionChange?.(result && result.evidence_fingerprint === sources?.evidence_fingerprint && selected.length
      ? { candidate_ids: selected, line_evidence_fingerprint: result.line_evidence_fingerprint,
          evidence_fingerprint: result.evidence_fingerprint } : null);
  }, [selected, result, sources?.evidence_fingerprint, onSelectionChange]);
  async function load() {
    const request = ++generation.current, key = sourceKey;
    setBusy(true); setSelected([]); setResult(null); setError(""); setChoices(null); setChoiceMessage('');
    try {
      const [response, journal] = await Promise.allSettled([
        preparationGet(draftId, "invoice_lines"), preparationGet(draftId, "line_choices")]);
      if (request === generation.current && key === activeKey.current) {
        if (response.status !== 'fulfilled') throw new Error('invoice_lines_unavailable');
        setResult(response.value);
        if (journal.status === 'fulfilled') setChoices(journal.value);
      }
    }
    catch { if (request === generation.current && key === activeKey.current) setError("Prekių eilučių peržiūros gauti nepavyko. Atnaujinkite šaltinių patikras."); }
    finally { if (request === generation.current && key === activeKey.current) setBusy(false); }
  }
  const current = result?.evidence_fingerprint === sources?.evidence_fingerprint ? result : null;
  const currentChoices = validLineChoiceState(choices, current?.line_evidence_fingerprint) ? choices : null;
  async function recordChoice(candidateId, observationId, notation, reason, reviewed) {
    if (!current || !currentChoices || choiceBusy || disabled) return;
    const key = sourceKey, request = generation.current;
    const input = {candidateId, observationId, notation, reason, reviewed,
      fingerprint: current.line_evidence_fingerprint, revision: currentChoices.revision};
    const requestKey = JSON.stringify(input);
    if (pendingChoice.current?.key !== requestKey) pendingChoice.current = {key: requestKey, id: crypto.randomUUID()};
    setChoiceBusy(true); setChoiceMessage('');
    try {
      const payload = lineChoicePayload(input, pendingChoice.current.id);
      await preparationPost(draftId, 'line_choices', payload);
      const journal = await preparationGet(draftId, 'line_choices');
      if (request !== generation.current || key !== activeKey.current) return;
      setChoices(journal); pendingChoice.current = null;
      setChoiceMessage('Skaičiaus interpretacija ir jos kilmė užfiksuota. Deklaracijos duomenys nepakeisti.');
    } catch {
      if (request === generation.current && key === activeKey.current)
        setChoiceMessage('Pasirinkimo užfiksuoti arba jo rezultato patikrinti nepavyko. Atnaujinkite peržiūrą; šaltiniai ar pasirinkimų versija galėjo pasikeisti.');
    } finally { if (request === generation.current && key === activeKey.current) setChoiceBusy(false); }
  }
  useWorkWindowGuard({dirty: selected.length > 0, pending: !!pendingChoice.current, busy: choiceBusy, label: 'Prekių eilučių peržiūra'});
  return <section style={{ borderTop: "1px solid #64748b", marginTop: 14, paddingTop: 10 }}>
    <h3>Dokumentų lentelėse rastos prekių eilutės</h3>
    <p>Peržiūra remiasi aiškiai įvardytais gretimų lentelės stulpelių duomenimis. Pasirinktų eilučių aprašymus galima perkelti į naują deklaracijos ruošinį. Kiekiai, sumos ir kodai automatiškai neperkeliami.</p>
    <button disabled={disabled || busy || choiceBusy || !sources} onClick={load}>Rodyti rastas prekių eilutes</button>
    {current ? <div>
      <p>Rodomos originalios langelių reikšmės. Skaičių formatai neperskaičiuoti; kiekius, eilučių sumas ir jų priklausymą reikia sutikrinti su originalu.</p>
      {current.issues.length ? <ul>{current.issues.map(code => <li key={code}>{notices[code] || "Reikia papildomos dokumento peržiūros."}</li>)}</ul> : null}
      {current.candidates.map(item => <fieldset key={item.candidate_id} style={{ margin: "10px 0" }}>
        <legend>{item.filename} · {item.location.sheet || `lentelė ${item.location.table}`} · eilutė {item.location.row}</legend>
        <label style={{ display: "block", marginBottom: 8 }}><input type="checkbox"
          checked={selected.includes(item.candidate_id)}
          disabled={disabled || !item.description_transfer_available || (!selected.includes(item.candidate_id) && (selected.length >= 100 ||
            current.candidates.some(other => selected.includes(other.candidate_id) && other.document_id !== item.document_id)))}
          onChange={e => setSelected(previous => e.target.checked ? [...previous, item.candidate_id] : previous.filter(id => id !== item.candidate_id))} />
          Pasirinkti tik šios eilutės aprašymą ruošiniui</label>
        {item.issues.includes("legacy_cached_value") ? <p>Senajame Excel faile gali būti išsaugoti formulių rezultatai. Jų patikimumas nepatvirtintas.</p> : null}
        <table style={{ width: 760, maxWidth: "100%", tableLayout: "fixed" }}><thead><tr><th>Laukas</th><th>Langelyje rasta reikšmė</th><th>Vieta</th></tr></thead><tbody>
          {item.observations.filter(cell => cell.field !== 'unit_price').map(cell => <tr key={cell.field}><td>{labels[cell.field]}</td><td>{cell.value === null ? "Formulės reikšmė nenuskaityta" : cell.value || "Tuščia"}</td><td>{cell.coordinate || `stulpelis ${cell.column}`}</td></tr>)}
        </tbody></table>
        <PreparationLineValues value={item.value_proposals} disabled={disabled || busy || choiceBusy}
          onRecord={currentChoices && item.description_transfer_available ?
            (observationId, notation, reason, reviewed) => recordChoice(item.candidate_id, observationId, notation, reason, reviewed) : undefined} />
      </fieldset>)}
      {selected.length ? <p>Pasirinkta aprašymų: {selected.length}. Visi turi būti iš vieno sąskaitos dokumento; prekių eiliškumas bus toks, kokia tvarka juos pasirinkote. Prieš rengdami ruošinį patvirtinkite jo apimtį žemiau.</p> : null}
      {!current.candidates.length ? <p>Pagal dabartines patikras aiškių prekių lentelės eilučių nerasta.</p> : null}
      {currentChoices ? <p>Užfiksuotų interpretacijų įrašų: {currentChoices.entries.length}. Tai nėra patvirtinti prekių, matavimo vienetų ar dokumentų ryšiai.</p> :
        <p>Pasirinkimų registro būsena neprieinama arba pasenusi; skaičiai rodomi tik peržiūrai.</p>}
      {currentChoices?.entries.length ? <details><summary>Užfiksuotų skaičių interpretacijų istorija</summary>
        <p>Rodomi naujausi 20 įrašų. Aktualumas reiškia šaltinio nepasikeitimą; tai nėra deklaracijos patvirtinimas.</p>
        {[...currentChoices.entries].reverse().slice(0,20).map((entry,index) => <div key={index}>
          <strong>{entry.state === 'current' ? 'Šaltiniai aktualūs' : 'Šaltiniai pasenę — reikia naujos peržiūros'}</strong>
          <ul>{entry.receipt.choices.map((choice,number) => <li key={number}>
            {labels[choice.field]} · dokumentas {choice.source.document_id} · {choice.coordinate || `stulpelis ${choice.column}`}:
            {' '}{choice.raw_value} → {choice.decimal_value}. Pagrindimas: {choice.reason}
          </li>)}</ul>
        </div>)}
      </details> : null}
      {current.documents.some(doc => doc.issue) ? <details><summary>Dokumentai, kurių eilučių peržiūra ribota</summary><ul>
        {current.documents.filter(doc => doc.issue).map(doc => <li key={doc.document_id}>{doc.filename} — {doc.available ? "aiški lentelės struktūra nepateikta arba šis dokumento tipas neįtrauktas į šią peržiūrą" : "šaltinis dar neprieinamas patikimam nuskaitymui"}</li>)}
      </ul></details> : null}
      <p>Ši peržiūra nepatvirtina, kad nuskaitytos visos sąskaitos prekės, ir nekeičia deklaracijos duomenų.</p>
    </div> : null}
    {result && !current ? <p>Šaltiniai pasikeitė. Atnaujinkite patikras ir prekių eilučių peržiūrą.</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    {choiceMessage ? <p role="status">{choiceMessage}</p> : null}
  </section>;
}
