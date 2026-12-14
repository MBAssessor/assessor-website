import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from "react";
import PreparationDescriptionEditorial from "./PreparationDescriptionEditorial";
import { preparationGet, preparationPost } from "../../api/orderDrafts";
import {
  DESCRIPTION_PROPERTIES, DESCRIPTION_SOURCE_ROLES, buildDescriptionLink, buildReviewRequest, canRetryPending,
  buildTextEvidence, captureTextSelection, captureUniqueLiteralLine, validateDocuments, validateEvidence,
  validateFreshness, validateLedger, validatePreview, validateTargets, exactJson, isDefiniteReviewRejection,
} from "../../descriptionReview.js";

type Pending = { identity: string; draftId: number; recordId: number; payload: any };
type Props = { draftId: number; preflight: any; disabled?: boolean; pendingRequests?: Map<string, Pending>; onApplied?: (value: any) => Promise<void> | void };
const propertyLabels: Record<string, string> = {
  name: "Pavadinimas", article: "Artikulas", model: "Modelis", material: "Medžiaga",
  composition: "Sudėtis", specification: "Specifikacija", purpose: "Paskirtis", packaging: "Pakuotė",
};
const sourceLabels: Record<string, string> = {
  invoice: "Sąskaita faktūra", manufacturer_spec: "Gamintojo specifikacija", packing: "Pakavimo dokumentas",
};
const caution = "Ši peržiūra fiksuoja darbuotojo atskiras išvadas apie ištraukos atitikimą, dokumento vaidmenį ir savybę. Ji netvirtina galutinio prekės aprašymo ar muitinės pateikimo.";

export default function PreparationDescriptionReview({ draftId, preflight, disabled = false, pendingRequests, onApplied }: Props) {
  const identity = `${draftId}:${preflight?.record_id}:${preflight?.dataset_id}:${preflight?.fingerprint}`;
  const pendingKey = `${draftId}:${preflight?.record_id}`;
  const live = useRef<string | null>(identity);
  live.current = disabled ? null : identity;
  const serial = useRef(0);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const [catalog, setCatalog] = useState<any>(null);
  const [targets, setTargets] = useState<any>(null);
  const [ledger, setLedger] = useState<any>(null);
  const [documentId, setDocumentId] = useState(0);
  const [targetNumber, setTargetNumber] = useState(0);
  const [literal, setLiteral] = useState("");
  const [selection, setSelection] = useState<any>(null);
  const [property, setProperty] = useState("");
  const [attribute, setAttribute] = useState("");
  const [sourceRole, setSourceRole] = useState("");
  const [preview, setPreview] = useState<any>(null);
  const [link, setLink] = useState<any>(null);
  const [checks, setChecks] = useState({ reviewed_correspondence: false, reviewed_source_role: false, reviewed_property: false });
  const [reasons, setReasons] = useState({ correspondence_reason: "", source_role_reason: "", property_reason: "" });
  const [pending, setPending] = useState<Pending | null>(() => pendingRequests?.get(pendingKey) || null);
  const [freshness, setFreshness] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    ++serial.current;
    setCatalog(null); setTargets(null); setLedger(null); setDocumentId(0); setTargetNumber(0);
    setLiteral(""); setSelection(null); setProperty(""); setAttribute(""); setSourceRole("");
    setPreview(null); setLink(null); setChecks({ reviewed_correspondence: false, reviewed_source_role: false, reviewed_property: false });
    setReasons({ correspondence_reason: "", source_role_reason: "", property_reason: "" });
    setPending(pendingRequests?.get(pendingKey) || null);
    setFreshness({}); setBusy(false); setError(""); setNotice("");
    return () => { ++serial.current; };
  }, [identity, disabled, pendingRequests]);

  const current = (ticket: number) => ticket === serial.current && live.current === identity;
  const change = (fn: () => void) => {
    if (pending) return;
    fn(); setPreview(null); setLink(null); setChecks({ reviewed_correspondence: false, reviewed_source_role: false, reviewed_property: false });
    setReasons({ correspondence_reason: "", source_role_reason: "", property_reason: "" });
    setError(""); setNotice("");
  };
  const selectedDocument = catalog?.documents?.find((item: any) => item.document_id === documentId && item.available === true);
  const selectedTarget = targets?.targets?.find((item: any) => item.goods_item_number === targetNumber);
  const locked = disabled || busy || !!pending;

  async function load() {
    if (disabled || busy || !Number.isSafeInteger(preflight?.record_id) || !preflight?.fingerprint) return;
    const ticket = ++serial.current;
    setBusy(true); setError(""); setNotice("");
    setCatalog(null); setTargets(null); setLedger(null); setPreview(null); setLink(null); setFreshness({});
    setChecks({ reviewed_correspondence: false, reviewed_source_role: false, reviewed_property: false });
    setReasons({ correspondence_reason: "", source_role_reason: "", property_reason: "" });
    try {
      const [docs, options, history] = await Promise.all([
        preparationGet(draftId, "description/documents"),
        preparationGet(draftId, `saved_forms/${preflight.record_id}/description/targets`),
        preparationGet(draftId, "description/reviews"),
      ]);
      if (!current(ticket)) return;
      if (!validateDocuments(docs) || !validateTargets(options, preflight) || !validateLedger(history, draftId)) throw new Error("invalid_response");
      setCatalog(docs); setTargets(options); setLedger(history);
      setDocumentId(0); setTargetNumber(0); setSelection(null); setLiteral("");
      const unresolved = pendingRequests?.get(pendingKey) || pending;
      const match = unresolved && history.entries.find((entry: any) => entry.record_id === unresolved.recordId &&
        entry.request?.request_id === unresolved.payload.request_id);
      if (match) {
        if (!exactJson(match.request, unresolved.payload)) throw new Error("pending_request_conflict");
        pendingRequests?.delete(pendingKey); setPending(null);
        setNotice("Ankstesnis įrašymas rastas peržiūrų istorijoje. Jo aktualumą patikrinkite atskirai.");
      }
    } catch {
      if (current(ticket)) setError("Aprašymo šaltinių ir peržiūrų nepavyko saugiai įkelti. Bandykite dar kartą.");
    } finally { if (current(ticket)) setBusy(false); }
  }

  function capture() {
    if (!selectedDocument || !textRef.current || pending) return;
    try {
      const { selectionStart, selectionEnd } = textRef.current;
      const value = captureTextSelection(selectedDocument.text, selectionStart, selectionEnd, literal);
      change(() => setSelection(value));
    } catch {
      setError("Pasirinkite vienos eilutės ištrauką ir tikslų joje esantį trumpą teiginį.");
    }
  }

  function captureUniqueLine() {
    if (!selectedDocument || locked) return;
    try {
      const value = captureUniqueLiteralLine(selectedDocument.text, literal);
      change(() => setSelection(value));
    } catch {
      setError("Teiginys turi būti vienoje originalo vietoje ir vienoje eilutėje. Jei jis kartojasi, pažymėkite tikslią ištrauką rankiniu būdu.");
    }
  }

  async function makePreview() {
    if (locked || !catalog || !targets || !ledger || !selectedDocument || !selectedTarget || !selection) return;
    const ticket = ++serial.current;
    setBusy(true); setError(""); setNotice(""); setPreview(null); setLink(null);
    setChecks({ reviewed_correspondence: false, reviewed_source_role: false, reviewed_property: false });
    setReasons({ correspondence_reason: "", source_role_reason: "", property_reason: "" });
    try {
      if (!validateTargets(targets, preflight) || !validateDocuments(catalog) || !validateLedger(ledger, draftId)) throw new Error("stale_context");
      const evidence = buildTextEvidence(selectedDocument, selection);
      const observed = await preparationPost(draftId, "description/evidence", { evidence });
      if (!current(ticket)) return;
      if (!validateEvidence(observed, evidence, draftId)) throw new Error("invalid_evidence_response");
      const nextLink = buildDescriptionLink(targets, selectedTarget, evidence, observed, property,
        property === "specification" ? attribute : null, sourceRole);
      const result = await preparationPost(draftId, `saved_forms/${preflight.record_id}/description/preview`, nextLink);
      if (!current(ticket)) return;
      if (!validatePreview(result, nextLink, draftId, preflight.record_id)) throw new Error("invalid_preview_response");
      setLink(nextLink); setPreview(result);
      setNotice("Ištrauka susieta tik kaip peržiūros kandidatas. Įvertinkite tris atskirus teiginius ir parašykite pagrindimus.");
    } catch {
      if (current(ticket)) setError("Nepavyko patikrinti ištraukos arba kontekstas pasikeitė. Atnaujinkite šaltinius ir bandykite iš naujo.");
    } finally { if (current(ticket)) setBusy(false); }
  }

  async function save(payloadOverride?: Pending) {
    const retry = !!payloadOverride;
    if (disabled || busy || (!retry && pending) || (retry && pending !== payloadOverride)) return;
    if (retry && !canRetryPending(payloadOverride, draftId, preflight?.record_id)) return;
    let toSend: Pending;
    try {
      if (retry) toSend = payloadOverride!;
      else {
        if (!ledger || !link || !preview || !validateLedger(ledger, draftId) ||
            !validatePreview(preview, link, draftId, preflight.record_id)) throw new Error("invalid_preview");
        const requestId = globalThis.crypto?.randomUUID?.();
        const payload = buildReviewRequest(requestId, ledger, preview, link, checks, reasons);
        toSend = { identity, draftId, recordId: preflight.record_id, payload };
      }
    } catch {
      setError("Pažymėkite visus tris patvirtinimus ir kiekvienam parašykite atskirą bent 3 ženklų pagrindimą."); return;
    }
    const ticket = ++serial.current;
    pendingRequests?.set(pendingKey, toSend);
    setPending(toSend); setBusy(true); setError(""); setNotice("");
    try {
      const response = await preparationPost(toSend.draftId, `saved_forms/${toSend.recordId}/description/reviews`, toSend.payload);
      if (!current(ticket)) return;
      if (!validateLedger(response, draftId) || !response.entries.some((entry: any) =>
          entry.record_id === toSend.recordId && exactJson(entry.request, toSend.payload))) throw new Error("uncertain_response");
      pendingRequests?.delete(pendingKey);
      if (retry) { setCatalog(null); setTargets(null); setLedger(null); }
      else setLedger(response);
      setPending(null); setPreview(null); setLink(null);
      setChecks({ reviewed_correspondence: false, reviewed_source_role: false, reviewed_property: false });
      setReasons({ correspondence_reason: "", source_role_reason: "", property_reason: "" });
      setNotice(retry
        ? "Istorinis prašymas rastas peržiūrų istorijoje. Įkelkite šaltinius iš naujo ir atskirai patikrinkite aktualumą."
        : "Peržiūra įrašyta į istoriją. Jos dabartinį aktualumą reikia patikrinti atskirai; galutinis aprašymas nepatvirtintas.");
    } catch (caught: any) {
      if (current(ticket)) {
        if (isDefiniteReviewRejection(caught)) {
          pendingRequests?.delete(pendingKey); setPending(null); setCatalog(null); setTargets(null); setLedger(null);
          setPreview(null); setLink(null);
          setChecks({ reviewed_correspondence: false, reviewed_source_role: false, reviewed_property: false });
          setReasons({ correspondence_reason: "", source_role_reason: "", property_reason: "" });
          setError("Serveris atmetė šią peržiūrą. Įkelkite naujausius dokumentus ir pradėkite iš naujo.");
        } else setError("Įrašymo baigtis neaiški. Tikrinkite istoriją arba kartokite tą patį prašymą; naujos peržiūros dabar nekurkite.");
      }
    } finally { if (current(ticket)) setBusy(false); }
  }

  async function checkFreshness(receipt: string) {
    if (disabled || busy) return;
    const ticket = ++serial.current;
    setBusy(true); setError("");
    setFreshness(previous => { const next = { ...previous }; delete next[receipt]; return next; });
    try {
      const result = await preparationGet(draftId, `description/reviews/${receipt}/freshness`);
      if (!current(ticket)) return;
      if (!validateFreshness(result, receipt)) throw new Error("invalid_freshness");
      setFreshness(previous => ({ ...previous, [receipt]: result.state }));
    } catch {
      if (current(ticket)) setError("Aktualumo patikros nepavyko gauti. Šios peržiūros nelaikykite aktualia.");
    } finally { if (current(ticket)) setBusy(false); }
  }

  const entries = ledger?.entries?.filter((entry: any) => entry.record_id === preflight?.record_id) || [];
  const documentNames = new Map((catalog?.documents || []).map((item: any) => [item.document_id, item.filename]));
  const canPreview = !!selectedDocument && !!selectedTarget && !!selection && !!property && !!sourceRole &&
    (property !== "specification" || !!attribute.trim());
  useWorkWindowGuard({dirty: !!selection || Object.values(reasons).some(value => !!value.trim()) || Object.values(checks).some(Boolean), pending: !!pending, busy: busy && !!pending, label: 'Aprašymo įrodymų peržiūra'});
  return <section aria-label="Prekės aprašymo įrodymų peržiūra">
    <h4>Prekės aprašymo įrodymų peržiūra</h4>
    <p>{caution}</p>
    <button type="button" disabled={disabled || busy} onClick={load}>Įkelti dokumentus, prekes ir peržiūrų istoriją</button>
    {busy ? <p role="status">Tikrinama…</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    {notice ? <p role="status">{notice}</p> : null}
    {pending ? <div role="status"><p>Vieno įrašymo baigtis dar nepatvirtinta. Kol ji neišaiškinta, naujos peržiūros negalima kurti.</p>
      {canRetryPending(pending, draftId, preflight?.record_id) ? <button type="button" disabled={disabled || busy} onClick={() => save(pending)}>Pakartoti tą patį istorinį įrašymo prašymą</button>
        : <p>Pasirinkta kita deklaracija. Grįžkite prie ankstesnės deklaracijos arba patikrinkite istoriją.</p>}</div> : null}
    {catalog && targets && ledger ? <>
      <label>Dokumentas <select value={documentId} disabled={locked} onChange={event => change(() => { setDocumentId(Number(event.target.value)); setSelection(null); setLiteral(""); })}>
        <option value={0}>Pasirinkite dokumentą</option>
        {catalog.documents.map((item: any) => <option key={item.document_id} value={item.document_id} disabled={!item.available}>
          {item.filename}{item.available ? "" : " — tekstas neprieinamas"}</option>)}
      </select></label>
      {selectedDocument ? <div><p>Visas patikrintas ištrauktas tekstas pateikiamas tik ištraukai pasirinkti.
        {selectedDocument.has_extraction_warnings ? " Ištraukimo metu buvo pastabų; sutikrinkite su originalu." : ""}</p>
        <textarea ref={textRef} readOnly value={selectedDocument.text} rows={10} style={{ width: "100%" }} aria-label="Dokumento ištrauktas tekstas" />
        <label>Tikslus trumpas teiginys iš pasirinktos ištraukos <input value={literal} maxLength={512} disabled={locked}
          onChange={event => change(() => { setLiteral(event.target.value); setSelection(null); })} /></label>
        <button type="button" disabled={locked} onClick={capture}>Užfiksuoti pažymėtą ištrauką</button>
        <button type="button" disabled={locked || !literal.trim()} onClick={captureUniqueLine}>Pasirinkti vienintelę eilutę su šiuo teiginiu</button>
      </div> : null}
      {selection ? <p>Pasirinkta originali ištrauka: <q>{selection.quote}</q>. Teiginys: <q>{selection.literal}</q>.</p> : null}
      <label>Prekė <select value={targetNumber} disabled={locked} onChange={event => change(() => setTargetNumber(Number(event.target.value)))}>
        <option value={0}>Pasirinkite prekę</option>
        {targets.targets.map((item: any) => <option key={item.goods_item_number} value={item.goods_item_number}>Prekė {item.goods_item_number}</option>)}
      </select></label>
      <label>Savybė <select value={property} disabled={locked} onChange={event => change(() => { setProperty(event.target.value); setAttribute(""); })}>
        <option value="">Pasirinkite savybę</option>{DESCRIPTION_PROPERTIES.map((key: string) => <option key={key} value={key}>{propertyLabels[key]}</option>)}
      </select></label>
      {property === "specification" ? <label>Specifikacijos požymis <input value={attribute} maxLength={128} disabled={locked}
        onChange={event => change(() => setAttribute(event.target.value))} /></label> : null}
      <label>Nurodoma dokumento paskirtis <select value={sourceRole} disabled={locked} onChange={event => change(() => setSourceRole(event.target.value))}>
        <option value="">Pasirinkite vaidmenį</option>{DESCRIPTION_SOURCE_ROLES.map((key: string) => <option key={key} value={key}>{sourceLabels[key]}</option>)}
      </select></label>
      <p>Siūloma savybė: {property ? propertyLabels[property] : "—"}; originalus teiginys: {selection?.literal || "—"}. Galutinė formuluotė čia netaikoma.</p>
      <button type="button" disabled={locked || !canPreview} onClick={makePreview}>Patikrinti įrodymo ryšį</button>
      {preview ? <fieldset disabled={locked}><legend>Trys atskiri žmogaus peržiūros sprendimai</legend>
        <label><input type="checkbox" checked={checks.reviewed_correspondence} onChange={event => setChecks(value => ({ ...value, reviewed_correspondence: event.target.checked }))} />
          Patikrinau, kad ištrauka atitinka pasirinktą prekę.</label>
        <label>Atitikimo pagrindimas <textarea value={reasons.correspondence_reason} maxLength={1000} onChange={event => setReasons(value => ({ ...value, correspondence_reason: event.target.value }))} /></label>
        <label><input type="checkbox" checked={checks.reviewed_source_role} onChange={event => setChecks(value => ({ ...value, reviewed_source_role: event.target.checked }))} />
          Patikrinau teigiamą dokumento vaidmenį.</label>
        <label>Dokumento vaidmens pagrindimas <textarea value={reasons.source_role_reason} maxLength={1000} onChange={event => setReasons(value => ({ ...value, source_role_reason: event.target.value }))} /></label>
        <label><input type="checkbox" checked={checks.reviewed_property} onChange={event => setChecks(value => ({ ...value, reviewed_property: event.target.checked }))} />
          Patikrinau pasirinktą savybę ir jos reikšmę.</label>
        <label>Savybės pagrindimas <textarea value={reasons.property_reason} maxLength={1000} onChange={event => setReasons(value => ({ ...value, property_reason: event.target.value }))} /></label>
        <button type="button" disabled={locked} onClick={() => save()}>Įrašyti tik šią žmogaus peržiūrą</button>
      </fieldset> : null}
      <h5>Šios išsaugotos deklaracijos peržiūrų istorija</h5>
      {entries.length ? <ul>{entries.map((entry: any) => <li key={entry.receipt_sha256}>
        {entry.recorded_at ? new Date(entry.recorded_at).toLocaleString("lt-LT") : "Laikas nežinomas"} · darbuotojas {entry.actor_id} · prekė {entry.request.link.target_goods_item_number} ·
        {" "}{propertyLabels[entry.request.link.property] || "Savybė"} · dokumentas {String(documentNames.get(entry.request.link.evidence.request.document_id) || "Dokumentas neprieinamas")}
        <div>Atitikimo pagrindimas: {entry.request.correspondence_reason}</div>
        <div>Vaidmens pagrindimas: {entry.request.source_role_reason}</div>
        <div>Savybės pagrindimas: {entry.request.property_reason}</div>
        <button type="button" disabled={disabled || busy} onClick={() => checkFreshness(entry.receipt_sha256)}>Patikrinti dabartinį aktualumą</button>
        {freshness[entry.receipt_sha256] ? <p role="status">{freshness[entry.receipt_sha256] === "snapshot_matches_requires_history_review"
          ? "Dabartinis momentinis vaizdas sutampa, tačiau istorijos ir galutinio aprašymo peržiūra vis dar reikalinga."
          : "Peržiūra pasenusi arba aktualumo neįmanoma patvirtinti; reikia naujos peržiūros."}</p> : <p>Istorinis įrašas; dabartinis aktualumas nepatikrintas.</p>}
      </li>)}</ul> : <p>Šiai deklaracijai peržiūrų dar nėra.</p>}
      <PreparationDescriptionEditorial draftId={draftId} preflight={preflight} targets={targets}
        ledger={ledger} pendingRequests={pendingRequests} disabled={disabled || busy} onApplied={onApplied} />
    </> : null}
  </section>;
}
