import React, { useEffect, useState } from "react";
import { preparationGet } from "../../api/orderDrafts";

const fieldNames = { invoice_number: "Sąskaitos numeris", proforma_number: "Išankstinės sąskaitos numeris",
  date: "Data", currency: "Valiuta", total_amount: "Dokumente rasta suma", seller: "Pardavėjas", buyer: "Pirkėjas" };
const issueNames = {
  same_number_multiple_sources: "Tas pats numeris rastas keliuose failuose; reikia atskirti kopijas ir versijas.",
  possible_duplicate_bytes: "Yra vienodo turinio failų. Jie automatiškai nepriskiriami vienai sąskaitai.",
  multiple_invoice_identities_in_one_file: "Viename faile rasti keli sąskaitos tapatybės variantai; reikia patikrinti dokumentų ribas.",
  logical_document_boundaries_unverified: "Failo loginių dokumentų ir puslapių ribos nepatvirtintos.",
  different_currencies_require_review: "Rastos skirtingos valiutos. Sumos nejungiamos ir valiutos nekonvertuojamos.",
  conflicting_header_values: "Rastos prieštaringos sąskaitos antraštės reikšmės.",
  source_inventory_truncated: "Ne visi šaltiniai gali būti įvertinti pagal dabartines nuskaitymo ribas.",
  source_unavailable: "Yra dokumentų, kurių patikra arba nuskaitymas dar nebaigti.",
  source_context_unavailable: "Dalis pirminio laiško ar kitų šaltinių konteksto neprieinama.",
  document_membership_unverified: "Kitų dokumentų priklausymas sąskaitoms nepatvirtintas.",
  invoice_identity_missing: "Dalyje failų aiškios sąskaitos tapatybės nerasta.",
  invoice_identity_unverified: "Sąskaitos numeris nepakankamai aiškus grupavimo pasiūlymui.",
};

export default function PreparationGroupingProposal({ draftId, sources, disabled }) {
  const [proposal, setProposal] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setProposal(null); setError(""); }, [draftId, sources?.evidence_fingerprint]);
  async function load() {
    setBusy(true); setError("");
    try { setProposal(await preparationGet(draftId, "grouping_proposal")); }
    catch { setError("Dokumentų susiejimo pasiūlymo gauti nepavyko. Atnaujinkite šaltinių patikras."); }
    finally { setBusy(false); }
  }
  const current = proposal?.evidence_fingerprint === sources?.evidence_fingerprint ? proposal : null;
  function issues(codes) {
    return [...new Set(codes || [])].map(code => <li key={code}>{issueNames[code] || "Reikia papildomos dokumentų peržiūros."}</li>);
  }
  return <section style={{ borderTop: "1px solid #64748b", marginTop: 14, paddingTop: 10 }}>
    <h3>Sąskaitų ir kitų dokumentų susiejimo pasiūlymas</h3>
    <p>Rastos sąskaitos rodomos atskirai. Tai nėra patvirtinimas, kiek turi būti deklaracijų, ar kurie priedai priklauso vienai siuntai.</p>
    <button disabled={disabled || busy || !sources} onClick={load}>Rodyti dokumentų susiejimo pasiūlymą</button>
    {current ? <div>
      <p role="status">Pasiūlymas nepatvirtintas. Sumos nesujungtos, deklaracijos nesukurtos. Packing, CMR ir kiti dokumentai nepriskiriami pagal failo vardą ar eiliškumą.</p>
      {current.issues?.length ? <ul>{issues(current.issues)}</ul> : null}
      {current.groups.map(group => <fieldset key={group.id} style={{ margin: "10px 0" }}>
        <legend>{group.identity_field === "proforma_number" ? "Išankstinė sąskaita" : "Sąskaita"}: {String(group.identity_value)}</legend>
        <p>Šaltinis: {group.filename}</p>
        {group.issues?.length ? <ul>{issues(group.issues)}</ul> : null}
        <table><thead><tr><th>Laukas</th><th>Rasta reikšmė</th><th>Nuskaitymo sritis</th></tr></thead><tbody>
          {group.observations.map((item, index) => <tr key={item.candidate_id || index}><td>{fieldNames[item.field] || "Sąskaitos duomuo"}</td>
            <td>{String(item.value)}</td><td>{(item.source?.locations || []).filter(p => p.page).map(p => p.page).join(", ") || "Visas nuskaitytas dokumentas"}</td></tr>)}
        </tbody></table>
      </fieldset>)}
      {!current.groups.length ? <p>Pagal dabartinius šaltinius aiškios sąskaitos tapatybės nerasta.</p> : null}
      {current.unassigned_documents.length ? <><h4>Dokumentai be patvirtinto priklausymo sąskaitai</h4><ul>
        {current.unassigned_documents.map(doc => <li key={doc.document_id}>{doc.filename} — {doc.available
          ? "priklausymą reikia nustatyti peržiūroje" : "šaltinis dar neprieinamas patikimam vertinimui"}</li>)}
      </ul></> : null}
      <p>Puslapių žymos rodo nuskaitymo sritį; jos nepatvirtina atskirų loginių dokumentų ribų.</p>
    </div> : null}
    {proposal && !current ? <p role="status">Šaltinių peržiūra pasikeitė. Atnaujinkite patikras prieš vertindami dokumentų susiejimą.</p> : null}
    {error ? <p role="alert">{error}</p> : null}
  </section>;
}
