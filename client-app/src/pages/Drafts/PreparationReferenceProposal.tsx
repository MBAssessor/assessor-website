import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useState } from "react";
import { preparationPost } from "../../api/orderDrafts";

const kindLabel = kind => kind === "transport" ? "Transporto dokumentas" : kind === "supporting" ? "Pagrindžiantis dokumentas" : "Papildomas priedas";
const placeLabel = path => {
  const item = path.match(/GoodsItem\[(\d+)\]$/);
  return item ? `Prekės pozicija ${item[1]}` : path.endsWith("/Consignment[1]") ? "Siuntos transporto duomenys" : "Siunta";
};

export default function PreparationReferenceProposal({ draftId, preflight, disabled, onApplied }) {
  const [options, setOptions] = useState(null);
  const [placements, setPlacements] = useState([]);
  const [refIndex, setRefIndex] = useState("");
  const [parent, setParent] = useState("");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const [reason, setReason] = useState("");
  const [requestId, setRequestId] = useState(null);
  const context = `${draftId}:${preflight.record_id}:${preflight.fingerprint}`;
  useEffect(() => {
    setOptions(null); setPlacements([]); setRefIndex(""); setParent(""); setResult(null); setError("");
  }, [context]);
  const currentOptions = options?.context === context ? options : null;
  const refs = currentOptions?.plan_references || [];
  const selectedRef = refs.find(ref => String(ref.index) === refIndex);
  const targets = (currentOptions?.target_options || []).filter(target => target.kind === selectedRef?.kind);
  const selectionKey = JSON.stringify(placements);
  const currentResult = result?.context === context && result.selectionKey === selectionKey ? result : null;
  useEffect(() => { setReviewed(false); setReason(""); setRequestId(null); }, [context, selectionKey, result?.proposal_fingerprint]);
  useEffect(() => { setRequestId(null); }, [reason]);
  async function apply() {
    if (!currentResult || currentResult.state !== "proposed" || !reviewed || reason.trim().length < 3) return;
    const id = requestId || crypto.randomUUID();
    setRequestId(id); setBusy(true); setError("");
    try {
      const value = await preparationPost(draftId, `saved_forms/${preflight.record_id}/reference_proposal/apply`, {
        request_id: id, expected_dataset_id: preflight.dataset_id,
        expected_dataset_sha256: preflight.dataset_sha256, expected_preflight_fingerprint: preflight.fingerprint,
        expected_plan_fingerprint: preflight.attachment_preflight.plan.fingerprint,
        expected_proposal_fingerprint: currentResult.proposal_fingerprint,
        placements, reviewed_placements: reviewed, reason: reason.trim() });
      setResult(null);
      await onApplied?.(value);
    } catch (err) {
      setError(err?.status === 409 ? "Versija, pasiūlymas arba šaltiniai pasikeitė. Atnaujinkite parengties patikrą ir peržiūrėkite pasirinkimus iš naujo."
        : "Saugojimo patvirtinimo negavome. Galite pakartoti tą patį veiksmą; pakartotinė užklausa neturi kurti antros versijos.");
    } finally { setBusy(false); }
  }
  async function preview(selected) {
    setBusy(true); setError(""); setResult(null);
    try {
      const value = await preparationPost(draftId, `saved_forms/${preflight.record_id}/reference_proposal`, {
        expected_dataset_id: preflight.dataset_id, expected_dataset_sha256: preflight.dataset_sha256,
        expected_preflight_fingerprint: preflight.fingerprint,
        expected_plan_fingerprint: preflight.attachment_preflight.plan.fingerprint, placements: selected });
      if (!selected.length) setOptions({ ...value, context });
      else setResult({ ...value, context, selectionKey: JSON.stringify(selected) });
    } catch (err) {
      setError(err?.status === 409 ? "Deklaracija, priedų planas arba šaltiniai pasikeitė. Atnaujinkite parengties patikrą."
        : "Priedų nuorodų pasiūlymo parengti nepavyko. Patikrinkite planą, dokumentų prieinamumą ir pasirinktą vietą.");
    } finally { setBusy(false); }
  }
  function add() {
    if (!selectedRef || !parent || placements.length >= 100) return;
    const value = { reference_index: selectedRef.index, parent_path: parent };
    if (placements.some(row => row.reference_index === value.reference_index && row.parent_path === parent)) return;
    setPlacements([...placements, value]); setResult(null);
  }
  const planAvailable = !!preflight.attachment_preflight?.plan;
  useWorkWindowGuard({dirty: placements.length > 0 || !!reason.trim() || reviewed, pending: !!requestId && !!currentResult, busy: busy && !!requestId, label: 'Dokumentų nuorodų perkėlimas'});
  return <section aria-label="Priedų nuorodų perkėlimo pasiūlymas" style={{ maxWidth: 900, overflowWrap: "anywhere" }}>
    <h5>Priedų nuorodų perkėlimo pasiūlymas</h5>
    <p>Pasirinkite plano dokumentą ir jo vietą deklaracijoje. Peržiūra parodys siūlomą papildymą. Tik atskirai patvirtinus pasirinkimus bus išsaugota nauja juodraščio versija; ankstesnė versija ir esamos nuorodos išlieka.</p>
    <p>Dokumentų datos neperkeliamos į galiojimo datos laukus. Vietos pasirinkimas dar nepatvirtina dokumento taikymo prekei ar visų verslo taisyklių.</p>
    <button disabled={disabled || busy || !planAvailable} onClick={() => preview([])}>{busy ? "Rengiama peržiūra…" : "Rodyti plano dokumentus ir galimas vietas"}</button>
    {!planAvailable ? <p>Pirmiausia reikia aktualaus, su šia deklaracija susieto priedų plano.</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    {currentOptions ? <>
      <label>Plano dokumentas <select value={refIndex} disabled={disabled || busy} onChange={e => { setRefIndex(e.target.value); setParent(""); }}>
        <option value="">Pasirinkite dokumentą</option>
        {refs.filter(ref => ref.kind !== "additional").map(ref => <option key={ref.index} value={ref.index}>{ref.index}. {kindLabel(ref.kind)} · {ref.code} · {ref.number}</option>)}
      </select></label>
      <label>Dokumento vieta <select value={parent} disabled={disabled || busy || !selectedRef} onChange={e => setParent(e.target.value)}>
        <option value="">Pasirinkite vietą</option>
        {targets.map(target => <option key={`${target.kind}:${target.parent_path}`} value={target.parent_path}>{placeLabel(target.parent_path)}</option>)}
      </select></label>
      <button disabled={disabled || busy || !selectedRef || !parent || placements.length >= 100} onClick={add}>Pridėti prie pasiūlymo</button>
      {refs.some(ref => ref.kind === "additional") ? <p>Papildomi priedai lieka priedų plane; jų paskirtis deklaracijos dokumentų laukams automatiškai neparenkama.</p> : null}
      {placements.length ? <>
        <ul>{placements.map((row, index) => {
          const ref = refs.find(ref => ref.index === row.reference_index);
          return <li key={`${row.reference_index}:${row.parent_path}`}>{ref?.code} · {ref?.number} → {placeLabel(row.parent_path)} <button disabled={disabled || busy} onClick={() => { setPlacements(placements.filter((_, i) => i !== index)); setResult(null); }}>Atšaukti pasirinkimą</button></li>;
        })}</ul>
        <button disabled={disabled || busy} onClick={() => preview(placements)}>Peržiūrėti nuorodų papildymo pasiūlymą</button>
      </> : null}
    </> : null}
    {currentResult ? <>
      <p role="status">{currentResult.state === "unavailable" ? "Viso pasirinkto pasiūlymo parengti negalima. Patikrinkite failų prieinamumą, dokumentų kodų ir numerių ribas bei esamas nuorodas pasirinktoje vietoje." : "Parengtas peržiūros pasiūlymas. Deklaracijos duomenys nepakeisti."}</p>
      <table><thead><tr><th>Dokumentas</th><th>Vieta</th><th>Rezultatas</th></tr></thead><tbody>
        {(currentResult.placements || []).map((row, index) => <tr key={index}><td>{row.code} · {row.number}</td><td>{placeLabel(row.parent_path)}</td><td>{row.state === "would_add" ? "Siūloma papildyti" : row.state === "already_present" ? "Šioje vietoje jau įrašyta" : "Papildymas negalimas; reikia peržiūros"}</td></tr>)}
      </tbody></table>
      {currentResult.state === "proposed" && currentResult.placements?.some(row => row.state === "would_add") ? <>
        <label><input type="checkbox" checked={reviewed} disabled={disabled || busy} onChange={e => setReviewed(e.target.checked)} />Patikrinau pasirinktų dokumentų vietas ir sutinku išsaugoti papildymus naujoje juodraščio versijoje</label>
        <label>Nuorodų papildymo pagrindimas <input value={reason} maxLength={500} disabled={disabled || busy} onChange={e => setReason(e.target.value)} /></label>
        <button disabled={disabled || busy || !reviewed || reason.trim().length < 3} onClick={apply}>{busy ? "Saugoma nauja versija…" : "Išsaugoti nuorodas naujoje juodraščio versijoje"}</button>
      </> : currentResult.state === "proposed" ? <p>Visos pasirinktos nuorodos šiose vietose jau yra. Naujos versijos kurti nereikia.</p> : null}
      <p>Šis pasiūlymas nesuteikia leidimo pateikti deklaraciją muitinei.</p>
    </> : null}
  </section>;
}
