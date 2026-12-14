import React, { useEffect, useRef, useState } from "react";
import { preparationGet, preparationPost } from "../../api/orderDrafts";
import PreparationApprovalPrerequisites from "./PreparationApprovalPrerequisites";

type Gap = {
  gap_id: string;
  kind: string;
  label?: string;
  classifier_list?: string;
  rules: string[];
  source_pages?: number[];
  path?: string | null;
  reason: string;
};
type Report = { fingerprint: string; binding_fingerprint: string; gaps: Gap[] };
type Receipt = {
  request_id: string;
  gap_id: string;
  gap_rules: string[];
  actor_id: number;
  recorded_at: string;
  request: { result: string; applicable_rule: string; authority_title: string; authority_version: string;
    authority_section: string; rationale: string; evidence_refs: { document_id: number; sha256: string; locator: string }[] };
};
type History = { draft_id: number; record_id: number; dataset_id: number; binding_fingerprint: string;
  report_fingerprint: string; can_record_assessment: boolean; hard_blockers: string[];
  items: { receipt: Receipt; state: "current" | "stale" | "superseded" }[]; approval_prerequisites?: unknown };

const resultLabels: Record<string, string> = {
  satisfied: "Sąlyga tenkinama", not_applicable: "Netaikoma",
  failed: "Sąlyga netenkinama", unresolved: "Nepavyko nustatyti",
};
const stateLabels: Record<string, string> = {
  current: "Aktualus įvertinimas", stale: "Pasenęs įvertinimas", superseded: "Pakeistas vėlesniu įvertinimu",
};

export default function PreparationBusinessAssessment({ draftId, artifact, report, currentIdentity }: {
  draftId: number; artifact: any; report: Report; currentIdentity: string;
}) {
  const identity = `${currentIdentity}:${report.fingerprint}`;
  const activeIdentity = useRef(identity);
  activeIdentity.current = identity;
  const generation = useRef(0);
  const pending = useRef<{ key: string; payload: any } | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [retryAvailable, setRetryAvailable] = useState(false);
  const [gapId, setGapId] = useState("");
  const [result, setResult] = useState("");
  const [rule, setRule] = useState("");
  const [authorityTitle, setAuthorityTitle] = useState("");
  const [authorityVersion, setAuthorityVersion] = useState("");
  const [authoritySection, setAuthoritySection] = useState("");
  const [rationale, setRationale] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [locator, setLocator] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const [replaceCurrent, setReplaceCurrent] = useState(false);

  const documents: { id: number; sha256: string; filename: string }[] = [];
  for (const item of artifact.attachment_manifest?.accepted || []) {
    if (!Array.isArray(item.document_ids)) continue;
    for (const id of item.document_ids) {
      if (Number.isInteger(id) && id > 0 && !documents.some(doc => doc.id === id)) {
        documents.push({ id, sha256: item.sha256, filename: item.original_filename || "Dokumentas" });
      }
    }
  }
  const selectedGap = report.gaps.find(gap => gap.gap_id === gapId);
  const current = history?.items.find(item => item.state === "current" && item.receipt.gap_id === gapId);
  const selectedDocument = documents.find(doc => String(doc.id) === documentId);
  const positive = result === "satisfied" || result === "not_applicable";
  const valid = Boolean(selectedGap && result && rule.trim().length >= 2 && authorityTitle.trim().length >= 3 &&
    authorityVersion.trim() && authoritySection.trim() && rationale.trim().length >= 3 && reviewed &&
    (!positive || (selectedDocument && locator.trim().length >= 3)) &&
    (!documentId || (selectedDocument && locator.trim().length >= 3)) && (!current || replaceCurrent));

  function checkHistory(value: History): History {
    if (value?.draft_id !== draftId || value.record_id !== artifact.binding.record_id ||
        value.dataset_id !== artifact.binding.dataset_id || value.binding_fingerprint !== report.binding_fingerprint ||
        value.report_fingerprint !== report.fingerprint || !Array.isArray(value.items) ||
        !Array.isArray(value.hard_blockers)) {
      throw new Error("assessment_history_binding_changed");
    }
    return value;
  }

  useEffect(() => {
    const request = ++generation.current;
    pending.current = null;
    setHistory(null); setBusy(true); setError(""); setRetryAvailable(false);
    setGapId(""); setResult(""); setRule(""); setAuthorityTitle(""); setAuthorityVersion("");
    setAuthoritySection(""); setRationale(""); setDocumentId(""); setLocator("");
    setReviewed(false); setReplaceCurrent(false);
    preparationGet(draftId, "business_assessments").then(value => {
      if (request === generation.current && activeIdentity.current === identity) setHistory(checkHistory(value));
    }).catch(() => {
      if (request === generation.current && activeIdentity.current === identity)
        setError("Įvertinimų istorijos nepavyko gauti. Atnaujinkite ją prieš vertindami spragą.");
    }).finally(() => {
      if (request === generation.current && activeIdentity.current === identity) setBusy(false);
    });
    return () => { ++generation.current; };
  }, [identity]);

  function changed() {
    pending.current = null;
    setRetryAvailable(false);
    setError("");
    setReviewed(false);
  }

  async function reloadHistory() {
    const request = ++generation.current;
    setHistory(null); setBusy(true); setError("");
    try {
      const value = checkHistory(await preparationGet(draftId, "business_assessments"));
      if (request !== generation.current || activeIdentity.current !== identity) return;
      setHistory(value);
      if (pending.current && value.items.some(item => item.receipt.request_id === pending.current?.payload.request_id)) {
        pending.current = null;
        setRetryAvailable(false);
      }
    } catch {
      if (request === generation.current && activeIdentity.current === identity)
        setError("Įvertinimų istorijos nepavyko gauti. Atnaujinkite ją prieš vertindami spragą.");
    } finally {
      if (request === generation.current && activeIdentity.current === identity) setBusy(false);
    }
  }

  async function post(payload: any) {
    const request = ++generation.current;
    setHistory(null); setBusy(true); setError(""); setRetryAvailable(true);
    try {
      checkHistory(await preparationPost(draftId, "business_assessments", payload));
      const value = checkHistory(await preparationGet(draftId, "business_assessments"));
      if (request !== generation.current || activeIdentity.current !== identity) return;
      setHistory(value);
      pending.current = null;
      setRetryAvailable(false);
    } catch {
      if (request === generation.current && activeIdentity.current === identity) {
        setError("Įrašymo rezultatas nepatvirtintas. Galite pakartoti tą patį prašymą su tuo pačiu numeriu arba atnaujinti istoriją.");
      }
    } finally {
      if (request === generation.current && activeIdentity.current === identity) setBusy(false);
    }
  }

  function save() {
    if (!history?.can_record_assessment || !valid || !selectedGap) return;
    const intent = {
      expected_report_fingerprint: report.fingerprint,
      expected_binding_fingerprint: report.binding_fingerprint,
      gap_id: selectedGap.gap_id, result, applicable_rule: rule.trim(),
      authority_title: authorityTitle.trim(), authority_version: authorityVersion.trim(),
      authority_section: authoritySection.trim(), rationale: rationale.trim(),
      evidence_refs: selectedDocument ? [{ document_id: selectedDocument.id,
        sha256: selectedDocument.sha256, locator: locator.trim() }] : [],
      reviewed_gap: true, supersedes_request_id: current ? current.receipt.request_id : null,
    };
    const key = JSON.stringify({ identity, intent });
    const payload = pending.current?.key === key ? pending.current.payload : { request_id: crypto.randomUUID(), ...intent };
    pending.current = { key, payload };
    post(payload);
  }

  const historyReady = Boolean(history?.can_record_assessment) && !busy;
  return <section aria-label="Konkrečių verslo patikrų įvertinimai" style={{ minWidth: 0, maxWidth: "100%", overflowWrap: "anywhere", whiteSpace: "normal" }}>
    <h4>Darbuotojo įvertinimas konkrečiai spragai</h4>
    <p>Įvertinimas apima tik pasirinktą spragą. Jis nekeičia automatinių pastabų, nepatvirtina visų verslo taisyklių ir nesuteikia leidimo perduoti ar siųsti deklaraciją.</p>
    {busy ? <p role="status">Tikrinama įvertinimų istorija…</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    {!history && !busy ? <button type="button" onClick={reloadHistory}>Atnaujinti įvertinimų istoriją</button> : null}
    {retryAvailable && pending.current && !busy ? <button type="button" onClick={() => post(pending.current?.payload)}>
      Pakartoti tą patį prašymą</button> : null}
    {history ? <div>
      <PreparationApprovalPrerequisites value={history.approval_prerequisites} history={history} report={report} />
      <p>Blokuojančios pastabos lieka galioti ({history.hard_blockers.length}); perdavimas ir pateikimas išjungti.</p>
      {history.items.length ? <details><summary>Įvertinimų istorija ({history.items.length})</summary><ul>
        {history.items.map((item, index) => <li key={`${item.receipt.request_id}:${index}`}>
          {report.gaps.find(gap => gap.gap_id === item.receipt.gap_id)?.label || "Įvardyta spraga"}: {resultLabels[item.receipt.request.result] || "Įvertinta"};
          {" "}{stateLabels[item.state] || "Būsena nenustatyta"}; darbuotojas {item.receipt.actor_id}; {item.receipt.recorded_at}.
          <div>Pradinės spragos taisyklės: {item.receipt.gap_rules.join(", ") || "nenurodytos"}.
            Darbuotojo nurodyta taisyklė: {item.receipt.request.applicable_rule}. Pagrindimas: {item.receipt.request.rationale}</div>
        </li>)}
      </ul></details> : null}
    </div> : null}
    <fieldset disabled={!historyReady} style={{ minWidth: 0 }}>
      <legend>Įrašyti vienos spragos vertinimą</legend>
      <label>Spraga <select value={gapId} onChange={event => { changed(); setGapId(event.target.value); setReplaceCurrent(false); }}>
        <option value="">Pasirinkite spragą</option>
        {report.gaps.map((gap, index) => <option key={gap.gap_id} value={gap.gap_id}>
          {index + 1}. {gap.label || (gap.kind === "classifier_unavailable" ? `Žinynas ${gap.classifier_list || ""}` : "Neužbaigta sąlyga")} · {gap.rules.join(", ") || gap.classifier_list || "žinyno patikra"}
        </option>)}
      </select></label>
      {selectedGap ? <div>
        <p>Pradinė taisyklė: {selectedGap.rules.join(", ") || "nenurodyta"}{selectedGap.source_pages?.length ? `; specifikacijos p. ${selectedGap.source_pages.join(", ")}` : ""}.</p>
        <p>Pradinė patikros pastaba: {selectedGap.reason}</p>
        {selectedGap.path ? <details><summary>Techninė šaltinio vieta</summary>{selectedGap.path}</details> : null}
      </div> : null}
      <label>Rezultatas <select value={result} onChange={event => { changed(); setResult(event.target.value); }}>
        <option value="">Pasirinkite rezultatą</option>
        {Object.entries(resultLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label style={{ display: "block" }}>Taikytina taisyklė <input value={rule} maxLength={160} onChange={event => { changed(); setRule(event.target.value); }} /></label>
      <label style={{ display: "block" }}>Šaltinio pavadinimas <input value={authorityTitle} maxLength={200} onChange={event => { changed(); setAuthorityTitle(event.target.value); }} /></label>
      <label style={{ display: "block" }}>Šaltinio versija <input value={authorityVersion} maxLength={100} onChange={event => { changed(); setAuthorityVersion(event.target.value); }} /></label>
      <label style={{ display: "block" }}>Šaltinio skyrius <input value={authoritySection} maxLength={160} onChange={event => { changed(); setAuthoritySection(event.target.value); }} /></label>
      <label style={{ display: "block" }}>Vertinimo pagrindimas <textarea value={rationale} maxLength={2000} onChange={event => { changed(); setRationale(event.target.value); }} /></label>
      <label style={{ display: "block" }}>Priedo įrodymas {positive ? "(privalomas)" : "(pasirenkamas)"} <select value={documentId} onChange={event => { changed(); setDocumentId(event.target.value); }}>
        <option value="">Pasirinkite dokumentą</option>
        {documents.map(doc => <option key={doc.id} value={String(doc.id)}>{doc.filename} · #{doc.id}</option>)}
      </select></label>
      {documentId ? <label style={{ display: "block" }}>Vieta dokumente <input value={locator} maxLength={500} onChange={event => { changed(); setLocator(event.target.value); }} /></label> : null}
      <p>Dokumento vietą nurodo darbuotojas. Sistema nepatvirtina, kad nurodytame puslapyje ar ištraukoje yra cituotas tekstas.</p>
      {current ? <label style={{ display: "block" }}><input type="checkbox" checked={replaceCurrent} onChange={event => { changed(); setReplaceCurrent(event.target.checked); }} /> Pakeičiu ankstesnį šios patikros įvertinimą</label> : null}
      <label style={{ display: "block" }}><input type="checkbox" checked={reviewed} onChange={event => { changed(); setReviewed(event.target.checked); }} /> Peržiūrėjau šią konkrečią spragą, pradinę pastabą ir nurodytą pagrindą</label>
      <button type="button" disabled={!valid} onClick={save}>Išsaugoti konkrečios patikros įvertinimą</button>
    </fieldset>
  </section>;
}
