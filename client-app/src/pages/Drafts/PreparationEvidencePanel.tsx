import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useCallback, useEffect, useRef, useState } from "react";
import { preparationGet, preparationPost } from "../../api/orderDrafts";
import { preparationEvidenceErrorText as errorText } from "../../preparationEvidenceErrors";
import PreparationDeclarationProposal from "./PreparationDeclarationProposal";
import PreparationGroupingProposal from "./PreparationGroupingProposal";
import PreparationBusinessReview from "./PreparationBusinessReview";
import PreparationManualAnswer from "./PreparationManualAnswer";
import PreparationFinalAuthority from "./PreparationFinalAuthority";
import "./PreparationEvidence.css";

const labels = { carrier_name: "Vežėjo pavadinimas", carrier_address: "Vežėjo adresas", carrier_eori: "Vežėjo EORI (tik pateiktas numeris)", invoice_number: "Sąskaitos numeris", proforma_number: "Išankstinės sąskaitos numeris", date: "Data",
  currency: "Valiuta", total_amount: "Sąskaitos suma", incoterm: "Pristatymo sąlygos", incoterm_place: "Pristatymo sąlygų vieta",
  vehicle: "Transporto numeris", temperature: "Temperatūra", delivery_address: "Iškrovimo adresas", permit_reference: "Leidimo numeris",
  gross_weight: "Bruto masė", net_weight: "Neto masė", package_count: "Pakuotės", transport_doc_number: "Transporto dokumentas",
  seller: "Pardavėjas", buyer: "Pirkėjas", shipper: "Siuntėjas", consignee: "Gavėjas", total_qty: "Kiekis", dimensions: "Matmenys" };
const statuses = { question_prepared: "Klausimas parengtas", answer_received: "Atsakymas susietas", answer_reviewed: "Atsakymas peržiūrėtas",
  answer_rejected: "Reikia kito atsakymo", stale: "Šaltiniai pasikeitė — reikia peržiūros" };
const applyFields = new Set(["invoice_number", "date", "currency", "total_amount", "incoterm", "incoterm_place",
  "gross_weight", "net_weight", "package_count", "vehicle", "temperature", "delivery_address", "permit_reference", "carrier_name", "carrier_address", "carrier_eori"]);

export default function PreparationEvidencePanel({ draft, onChanged }) {
  const [sources, setSources] = useState(null);
  const [ledger, setLedger] = useState(null);
  const [choices, setChoices] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [fields, setFields] = useState([]);
  const [question, setQuestion] = useState("");
  const [replyOptions, setReplyOptions] = useState([]);
  const [replySelections, setReplySelections] = useState({});
  const [answerTexts, setAnswerTexts] = useState({});
  const [replyBodies, setReplyBodies] = useState({});
  const [declarationQuery, setDeclarationQuery] = useState("");
  const [declarations, setDeclarations] = useState([]);
  const [declarationKey, setDeclarationKey] = useState("");
  const [senderRole, setSenderRole] = useState("");
  const [bindingReviewed, setBindingReviewed] = useState(false);
  const [artifact, setArtifact] = useState(null);
  const artifactLoad = useRef(0);
  const activeDraft = useRef(draft.id);
  const manualPendingRequests = useRef(new Map());
  const finalAuthorityPendingRequests = useRef(new Map());
  activeDraft.current = draft.id;
  const [selectedCandidates, setSelectedCandidates] = useState([]);
  const [choiceReason, setChoiceReason] = useState("");
  const disabled = busy || draft.status !== "draft";
  const reload = useCallback(async () => {
    if (activeDraft.current !== draft.id) return;
    const load = ++artifactLoad.current;
    setArtifact(null);
    try {
      const [a, b, c, verified] = await Promise.all([preparationGet(draft.id, "sources"), preparationGet(draft.id, "clarifications"),
        preparationGet(draft.id, "source_choices"), preparationGet(draft.id, "review_artifact?missing_ok=true")]);
      if (load !== artifactLoad.current || activeDraft.current !== draft.id) return;
      setSources(a); setLedger(b); setChoices(c);
      setArtifact(verified ? { ...verified, ledgerRevision: b.revision } : null);
    } catch (err) { if (load === artifactLoad.current && activeDraft.current === draft.id) throw err; }
  }, [draft.id]);

  useEffect(() => {
    if (draft.status !== "draft") { ++artifactLoad.current; setArtifact(null); return; }
    reload().catch(err => setError(errorText(err)));
    return () => { ++artifactLoad.current; };
  }, [draft, draft.id, draft.updated_at, draft.status, reload]);

  async function act(operation) {
    ++artifactLoad.current; setArtifact(null); setBusy(true); setError("");
    try { await operation(); await reload(); if (onChanged) await onChanged(); }
    catch (err) { setError(errorText(err)); }
    finally { setBusy(false); }
  }

  async function selectReply(questionId, rawIdentity) {
    setReplySelections(prev => ({ ...prev, [questionId]: rawIdentity }));
    if (!rawIdentity) return;
    await act(async () => {
      const result = await preparationGet(draft.id, `replies/${Number(rawIdentity)}`);
      setReplyBodies(prev => ({ ...prev, [questionId]: result.body_text }));
    });
  }

  function sourceLabel(source) {
    if (source.kind === "manual_clarification_answer") return "Operatoriaus rankinis papildymas · atskirai peržiūrėtas";
    if (source.kind === "email_body") return `Laiško ${source.line} eilutė${source.quoted ? " · ankstesnio susirašinėjimo citata" : ""}${source.incomplete ? " · nepilna ištrauka" : ""}`;
    if (source.kind === "clarification_answer") return `Peržiūrėto kliento atsakymo ${source.line} eilutė`;
    const doc = (draft.documents || []).find(d => d.id === source.document_id);
    const pages = (source.locations || []).filter(p => p.page).map(p => p.page);
    return `${doc?.filename || "Dokumentas"}${pages.length ? ` · psl. ${pages.join(", ")}` : ""} · nuskaitymo sritis`;
  }

  useWorkWindowGuard({dirty: !!question.trim() || Object.values(answerTexts).some(value => !!String(value).trim()) || !!choiceReason.trim(), pending: manualPendingRequests.current.size > 0 || finalAuthorityPendingRequests.current.size > 0, label: 'Parengimo papildymai'});
  return <section className="preparation-evidence" style={{ border: "1px solid #64748b", padding: 12, margin: "14px 0", borderRadius: 8 }}>
    <h3>Duomenų šaltiniai ir patikslinimai</h3>
    <p>Reikšmės pateiktos peržiūrai. Jos automatiškai neįrašomos į deklaraciją; vien ankstesnė laiško citata nelaikoma patvirtintu nurodymu.</p>
    <button disabled={disabled} onClick={() => act(async () => {})}>Atnaujinti patikras</button>
    {sources?.warnings?.length ? <p>Laiško tekstas šiai bylai neprieinamas arba laiškas dar nesusietas. Tai nėra patvirtinimas, kad informacijos laiške nėra.</p> : null}
    {sources?.inventory?.conflicts?.length ? <p role="status">Rasta prieštaringų reikšmių: {sources.inventory.conflicts.map(c => labels[c.field] || c.field).join(", ")}. Reikia patikslinimo.</p> : null}
    <div style={{ overflowX: "auto", maxHeight: 340 }}><table style={{ width: "100%" }}>
      <thead><tr><th>Pasirinkti</th><th>Laukas</th><th>Rasta reikšmė</th><th>Šaltinis</th></tr></thead>
      <tbody>{(sources?.inventory?.candidates || []).map((c, i) => <tr key={i}><td><input type="checkbox"
        aria-label={`Pasirinkti ${labels[c.field] || c.field}: ${String(c.value)}`} disabled={disabled || !applyFields.has(c.field) || c.source.incomplete}
        checked={selectedCandidates.includes(c.candidate_id)} onChange={e => setSelectedCandidates(prev => e.target.checked
          ? [...prev, c.candidate_id] : prev.filter(identity => identity !== c.candidate_id))} /></td><td>{labels[c.field] || c.field}</td>
        <td>{String(c.value)}</td><td>{sourceLabel(c.source)}</td></tr>)}</tbody>
    </table></div>
    <label>Pasirinkimo pagrindimas <input disabled={disabled} value={choiceReason} maxLength={1000} onChange={e => setChoiceReason(e.target.value)} /></label>
    <button disabled={disabled || !selectedCandidates.length || !choiceReason.trim()} onClick={() => act(async () => {
      await preparationPost(draft.id, "source_choices", { candidate_ids: selectedCandidates,
        expected_evidence_fingerprint: sources.evidence_fingerprint, reason: choiceReason });
      setSelectedCandidates([]); setChoiceReason("");
    })}>Taikyti pasirinktus duomenis suvestinei</button>
    <p>Kiekvienam laukui pasirinkite vieną šaltinį. Taikymas keičia tik juodraščio suvestinę; deklaracijos versiją ir priedų paketą reikės peržiūrėti iš naujo.</p>
    {choices && choices.evidence_fingerprint === sources?.evidence_fingerprint && (choices.fields.length || choices.requires_review) ? <div>
      <h4>Suvestinės pasirinkimų aktualumas</h4>
      {choices.requires_review ? <p role="status">Yra pasenusių arba nepatikrinamų pasirinkimų. Reikšmės išsaugotos, tačiau jų šaltinius reikia peržiūrėti ir pasirinkti iš naujo.</p> : null}
      <table><thead><tr><th>Laukas</th><th>Suvestinės reikšmė</th><th>Šaltinio būsena</th></tr></thead><tbody>
        {choices.fields.map(item => <tr key={item.field}><td>{labels[item.field] || item.field}</td><td>{String(item.value ?? "—")}</td>
          <td>{item.state === "current" ? "Šaltinis aktualus" : item.state === "stale" ? "Reikia naujos peržiūros" : "Šaltinio pasirinkimas neužfiksuotas"}</td></tr>)}
      </tbody></table>
    </div> : null}
    <fieldset disabled={disabled} style={{ marginTop: 10 }}><legend>Parengti klausimą dėl trūkstamų arba prieštaringų duomenų</legend>
      <label>Laukai <select multiple value={fields} onChange={e => setFields(Array.from(e.target.selectedOptions, o => o.value))}>
        {Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label style={{ display: "block" }}>Klausimas <textarea value={question} maxLength={2000} onChange={e => setQuestion(e.target.value)} /></label>
      <button disabled={!sources || !fields.length || !question.trim()} onClick={() => act(async () => {
        await preparationPost(draft.id, "clarifications", { fields, question, expected_source_fingerprint: ledger.source_fingerprint });
        setQuestion(""); setFields([]);
      })}>Išsaugoti klausimą peržiūrai</button>
      <p>Klausimas čia išsaugomas. Laiškas klientui automatiškai nesiunčiamas.</p>
    </fieldset>
    <button disabled={disabled} onClick={() => act(async () => setReplyOptions(await preparationGet(draft.id, "replies")))}>Rodyti gautus kliento laiškus</button>
    {(ledger?.items || []).map(item => <fieldset key={item.id} disabled={disabled} style={{ marginTop: 10 }}>
      <legend>{statuses[item.effective_status] || "Reikia peržiūros"}</legend><p>{item.question}</p>
      {item.answer ? <blockquote>{item.answer.text}</blockquote> : null}
      <PreparationManualAnswer draftId={draft.id} item={item} ledger={ledger} labels={labels}
        disabled={disabled} pendingRequests={manualPendingRequests} onSaved={() => act(async () => {})} />
      {["question_prepared", "answer_rejected"].includes(item.effective_status) ? <>
        <label>Atsakymo laiškas <select value={replySelections[item.id] || ""} onChange={e => selectReply(item.id, e.target.value)}>
          <option value="">Pasirinkite gautą laišką</option>{replyOptions.map(r => <option key={r.id} value={r.id}>{r.subject || "Be temos"} · {r.from_email}</option>)}
        </select></label>
        {replyBodies[item.id] ? <details><summary>Peržiūrėti laiško tekstą</summary><pre style={{ whiteSpace: "pre-wrap", maxHeight: 240, overflow: "auto" }}>{replyBodies[item.id]}</pre></details> : null}
        <label style={{ display: "block" }}>Tiksli atsakymo ištrauka iš pasirinkto laiško
          <textarea value={answerTexts[item.id] || ""} maxLength={4000} onChange={e => setAnswerTexts(prev => ({ ...prev, [item.id]: e.target.value }))} /></label>
        <button disabled={!replySelections[item.id] || !answerTexts[item.id]?.trim()} onClick={() => act(() => preparationPost(draft.id,
          `clarifications/${item.id}/answer`, { inbound_message_id: Number(replySelections[item.id]), answer_text: answerTexts[item.id], expected_revision: ledger.revision }))}>Susieti atsakymą</button>
      </> : null}
      {item.effective_status === "answer_received" ? <>
        <button onClick={() => act(() => preparationPost(draft.id, `clarifications/${item.id}/review`, { expected_revision: ledger.revision, accept: true }))}>Patvirtinti atsakymo peržiūrą</button>
        <button onClick={() => act(() => preparationPost(draft.id, `clarifications/${item.id}/review`, { expected_revision: ledger.revision, accept: false }))}>Prašyti kito atsakymo</button>
      </> : null}
      <small>Peržiūrėto atsakymo aiškiai įvardytos reikšmės pasiūlomos šaltinių lentelėje. Joms pritaikyti pasirinkite lauką ir pagrįskite pasirinkimą.</small>
    </fieldset>)}
    <PreparationGroupingProposal draftId={draft.id} sources={sources} disabled={disabled} />
    <PreparationDeclarationProposal draftId={draft.id} sources={sources} disabled={disabled} />
    <h3>Galutinės deklaracijos peržiūros įrodymai</h3>
    <p>Pasirinkite išsaugotą galutinę deklaracijos versiją. Priedų paketas turi būti patvirtintas, o jo LRN ir dokumentų nuorodos — sutapti.</p>
    <label>Ieškoti pagal LRN <input disabled={disabled} value={declarationQuery} maxLength={64} onChange={e => setDeclarationQuery(e.target.value)} /></label>
    <button disabled={disabled || declarationQuery.trim().length < 2} onClick={() => act(async () => {
      setDeclarations(await preparationGet(draft.id, `declarations?q=${encodeURIComponent(declarationQuery.trim())}`));
      setDeclarationKey(""); setBindingReviewed(false);
    })}>Rasti galutines versijas</button>
    <div><label>Deklaracija <select disabled={disabled} value={declarationKey} onChange={e => { setDeclarationKey(e.target.value); setBindingReviewed(false); }}>
      <option value="">Pasirinkite</option>{declarations.map(r => <option key={r.dataset_id} value={String(r.dataset_id)}>{r.lrn} · versija {r.version_no}</option>)}</select></label>{" "}
      <label>Siuntėjo rolė <select disabled={disabled} value={senderRole} onChange={e => { setSenderRole(e.target.value); setBindingReviewed(false); }}>
        <option value="">Pasirinkite</option><option value="declarant">Deklarantas</option><option value="representative">Atstovas</option></select></label></div>
    <label><input type="checkbox" disabled={disabled} checked={bindingReviewed} onChange={e => setBindingReviewed(e.target.checked)} /> Patikrinau, kad pasirinkta deklaracija priklauso šiai bylai</label>
    <button disabled={disabled || !bindingReviewed || !declarationKey || !senderRole || !sources} onClick={() => act(async () => {
      const selected = declarations.find(r => String(r.dataset_id) === declarationKey);
      await preparationPost(draft.id, "review_artifact", { record_id: selected.record_id, dataset_id: selected.dataset_id,
        sender_role: senderRole, expected_source_fingerprint: sources.source_fingerprint, reviewed_binding: true });
    })}>Parengti peržiūros įrodymus</button>
    {sources && !artifact ? <p role="status">Galutinės deklaracijos peržiūros išvestis dar neparengta. Dokumentų šaltiniai ir išsaugota deklaracija peržiūrimi atskirai.</p> : null}
    {artifact && artifact.draft_id === draft.id && artifact.binding.source_fingerprint === sources?.source_fingerprint && artifact.ledgerRevision === ledger?.revision ? <div role="status"><p>XML patikrintas pagal viso pranešimo XSD, susietas su dokumentų paketu. Tai dar nėra patvirtinimas, kad visos verslo taisyklės patikrintos, ir nesuteikia leidimo siųsti.</p>
      <details><summary>Peržiūrėti XML</summary><pre style={{ whiteSpace: "pre-wrap", maxHeight: 300, overflow: "auto" }}>{artifact.xml_text}</pre></details>
      <p>Verslo taisyklių pastabų: {artifact.profile_inspection.issue_count}. Pateikimas lieka išjungtas.</p>
      <PreparationBusinessReview draftId={draft.id} artifact={artifact} />
    </div> : null}
    <PreparationFinalAuthority draftId={draft.id} draftStatus={draft.status} clientId={draft.extracted_data?.client_id}
      artifact={artifact} pendingRequests={finalAuthorityPendingRequests} />
    {error ? <p role="alert" style={{ color: "#991b1b" }}>{error}</p> : null}
  </section>;
}
