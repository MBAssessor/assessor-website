import React, { useEffect, useState } from "react";
import { preparationPost } from "../../api/orderDrafts";

const messages = { sender_identity_required: "Pasirinktai siuntėjo rolei trūksta identifikacijos deklaracijoje.",
  ie515_build_rejected: "Iš išsaugotų duomenų nepavyko sudaryti bandomojo IE515 XML. Reikia deklaracijos peržiūros.",
  xsd_issue_unavailable: "Patikros pastabos nepavyko perskaityti. Reikia darbuotojo peržiūros.",
  ie515_preview_unavailable: "XML struktūros patikra neprieinama; reikia patikrinti deklaracijos duomenis ir schemas." };

export default function PreparationIe515Preview({ draftId, preflight, disabled }) {
  const [role, setRole] = useState("");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [visible, setVisible] = useState(10);
  useEffect(() => { setResult(null); setError(""); setVisible(10); }, [draftId, preflight.fingerprint, role]);
  async function check() {
    setBusy(true); setError(""); setResult(null); setVisible(10);
    try {
      const value = await preparationPost(draftId, `saved_forms/${preflight.record_id}/ie515_preview`, {
        expected_dataset_id: preflight.dataset_id, expected_dataset_sha256: preflight.dataset_sha256,
        expected_preflight_fingerprint: preflight.fingerprint, sender_role: role });
      setResult({ ...value, source_draft_id: draftId });
    } catch (err) { setError(err?.status === 409
      ? "Deklaracijos versija arba patikros duomenys pasikeitė. Atnaujinkite parengties patikrą ir bandykite iš naujo."
      : "XML struktūros patikros atlikti nepavyko. Reikia darbuotojo peržiūros."); }
    finally { setBusy(false); }
  }
  const current = result?.source_draft_id === draftId && result.record_id === preflight.record_id &&
    result.dataset_id === preflight.dataset_id && result.dataset_sha256 === preflight.dataset_sha256 &&
    result.base_preflight_fingerprint === preflight.fingerprint && result.sender_role === role ? result : null;
  return <section aria-label="Pilno IE515 XML struktūros patikra" style={{maxWidth:900,overflowWrap:"anywhere"}}>
    <h5>Pilno IE515 XML struktūros patikra</h5>
    <p>Tikrinama ši išsaugota versija kartu su bandomojo XML pranešimo struktūra. XSD rezultatas nepatvirtina visų verslo taisyklių ir nesuteikia leidimo pateikti muitinei.</p>
    <label>Siuntėjo rolė šiam patikrinimui <select value={role} disabled={disabled || busy} onChange={e => setRole(e.target.value)}>
      <option value="">Pasirinkite</option><option value="declarant">Deklarantas</option><option value="representative">Atstovas</option>
    </select></label>
    <button disabled={disabled || busy || !role} onClick={check}>{busy ? "Tikrinama XML struktūra…" : "Patikrinti pilno IE515 XML struktūrą"}</button>
    {error ? <p role="alert">{error}</p> : null}
    {current ? <>
      <p role="status">{current.state === "valid" && current.checked && current.valid && current.full_scope && current.envelope_checked
        ? "Pilno XML struktūros patikra praėjo. Deklaracijos verslo parengtis dar nepatvirtinta."
        : current.state === "invalid" && current.checked ? "XML struktūros patikra rado klaidų."
          : "Pilno XML struktūros patikrinti nepavyko."}</p>
      {current.issues?.length ? <>
        <p>Rodoma {Math.min(visible, current.issues.length)} iš {current.issues.length} grąžintų pastabų{current.issues_truncated ? "; visas sąrašas sutrumpintas" : ""}.</p>
        <ul>{current.issues.slice(0,visible).map((issue,index) => <li key={index}>
          {messages[issue.message] || issue.message}
          {issue.path ? <details><summary>Pastabos vieta</summary>{issue.path}</details> : null}
        </li>)}</ul>
        {visible < current.issues.length ? <button onClick={() => setVisible(visible + 10)}>Rodyti daugiau XML pastabų</button> : null}
      </> : null}
      <p>Patikra yra momentinė. Po deklaracijos ar šaltinių keitimų ją reikia vykdyti iš naujo. Bandomasis XML nėra išsaugota galutinė deklaracija.</p>
    </> : null}
  </section>;
}
