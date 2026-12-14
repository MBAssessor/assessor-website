import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useRef, useState } from "react";
import PreparationDescriptionApply from "./PreparationDescriptionApply";
import { preparationGet, preparationPost } from "../../api/orderDrafts";
import { exactJson, validateLedger } from "../../descriptionReview.js";
import {
  availableReviews, buildChoiceRequest, buildCompositionRequest, buildReviewSelection,
  canRetryPendingChoice, isDefiniteChoiceRejection, slotKey, validateChoiceFreshness,
  validateChoiceLedger, validateComposition, validateEditorialTargets, validateFactPolicy,
} from "../../descriptionEditorial.js";

type Pending = { draftId: number; recordId: number; payload: any };
type Props = { draftId: number; preflight: any; targets: any; ledger: any;
  disabled?: boolean; pendingRequests?: Map<string, Pending>; onApplied?: (value: any) => Promise<void> | void };
const labels: Record<string, string> = {
  name: "Pavadinimas", article: "Artikulas", model: "Modelis", material: "Medžiaga",
  composition: "Sudėtis", specification: "Specifikacija", purpose: "Paskirtis",
  packaging: "Pakuotė",
};
const roles: Record<string, string> = { invoice: "Sąskaita faktūra",
  manufacturer_spec: "Gamintojo specifikacija", packing: "Pakavimo dokumentas" };
const states: Record<string, string> = { missing: "Teiginių nėra",
  observed_requires_review: "Vienas pažodinis teiginys; reikia žmogaus pasirinkimo",
  differing_literals_require_review: "Skirtingi teiginiai; reikia kiekvienos alternatyvos pagrindimo" };
const policyReasons: Record<string, string> = {
  source_claimed_stale: "Šaltinio aktualumas nepatvirtintas",
  same_item_review_claim_missing: "Neperžiūrėtas prekės atitikimas",
  article_mismatch: "Nesutampa artikulas", model_mismatch: "Nesutampa modelis",
  article_literal_mismatch: "Nesutampa artikulo tekstas", model_literal_mismatch: "Nesutampa modelio tekstas",
  exact_nonempty_model_required: "Trūksta tikslaus modelio atitikimo",
  catalogue_identity_review_claim_missing: "Neperžiūrėta katalogo tapatybė",
  catalogue_freshness_review_claim_missing: "Neperžiūrėtas katalogo aktualumas",
  catalogue_common_identity_required: "Nėra bendros tapatybės su katalogu",
  question_item_property_binding_required: "Klausimas nesusietas su šia preke ir savybe",
  answer_review_claim_missing: "Atsakymas neperžiūrėtas",
};
const reasonLabel = (value: string) => policyReasons[value] || "Reikia papildomos patikros";
const blockerLabel = (value: string) => value.startsWith("differing_literals:")
  ? `Skirtingi ${labels[value.split(":")[1]] || "savybės"} teiginiai neįvertinti`
  : value === "identity_claims_require_review" ? "Prieštarauja tapatybės teiginiai"
    : value === "review_selection_incomplete" ? "Ne visos prekės peržiūros įtrauktos"
      : "Reikia papildomos patikros";
function locationLabel(value: any) {
  if (value?.kind === "extraction_text") return `teksto simboliai ${value.start}–${value.end}`;
  if (value?.kind === "cell" && value.source?.kind === "xlsx")
    return `lapas ${value.source.sheet}, eilutė ${value.source.row}, stulpelis ${value.column}`;
  if (value?.kind === "cell" && value.source?.kind === "docx")
    return `lentelė ${value.source.table}, eilutė ${value.source.row}, stulpelis ${value.column}`;
  return "Vietą reikia papildomai patikrinti";
}
const warning = "Tai tik aiškiai pasirinktų, nepatvirtintų dokumentų teiginių redakcinis pasiūlymas. " +
  "Jo pritaikymui reikia atskiro darbuotojo veiksmo; galutinė peržiūra lieka atskira.";

export default function PreparationDescriptionEditorial({ draftId, preflight, targets,
  ledger, disabled = false, pendingRequests, onApplied }: Props) {
  const identity = `${draftId}:${preflight?.record_id}:${preflight?.dataset_id}:${preflight?.fingerprint}:${ledger?.revision}`;
  const pendingKey = `choice:${draftId}:${preflight?.record_id}`;
  const live = useRef<string | null>(identity);
  live.current = disabled ? null : identity;
  const serial = useRef(0);
  const [targetNumber, setTargetNumber] = useState(0);
  const [selectedReviews, setSelectedReviews] = useState<string[]>([]);
  const [reviewSelection, setReviewSelection] = useState<any>(null);
  const [facts, setFacts] = useState<any>(null);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [choiceReasons, setChoiceReasons] = useState<Record<string, string>>({});
  const [resolutionReasons, setResolutionReasons] = useState<Record<string, string>>({});
  const [rejectedReasons, setRejectedReasons] = useState<Record<string, string>>({});
  const [compositionRequest, setCompositionRequest] = useState<any>(null);
  const [proposal, setProposal] = useState<any>(null);
  const [journal, setJournal] = useState<any>(null);
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState<Pending | null>(() => pendingRequests?.get(pendingKey) || null);
  const [freshness, setFreshness] = useState<Record<string, any>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    ++serial.current;
    setTargetNumber(0); setSelectedReviews([]); setReviewSelection(null); setFacts(null);
    setChosen({}); setChoiceReasons({}); setResolutionReasons({}); setRejectedReasons({});
    setCompositionRequest(null); setProposal(null); setJournal(null); setReason("");
    setPending(pendingRequests?.get(pendingKey) || null); setFreshness({});
    setBusy(false); setError(""); setNotice("");
    return () => { ++serial.current; };
  }, [identity, disabled, pendingRequests]);

  const current = (ticket: number) => ticket === serial.current && live.current === identity;
  const validContext = validateLedger(ledger, draftId) && validateEditorialTargets(targets, preflight);
  const currentTarget = targets?.targets?.find((item: any) => item.goods_item_number === targetNumber);
  const matching = availableReviews(ledger, preflight?.record_id, targetNumber);
  const locked = disabled || busy || !!pending;
  const resetProposal = () => { setCompositionRequest(null); setProposal(null); setFreshness({}); };
  const resetFacts = () => { setReviewSelection(null); setFacts(null); setChosen({});
    setChoiceReasons({}); setResolutionReasons({}); setRejectedReasons({}); resetProposal(); };

  async function loadJournal() {
    if (disabled || busy) return;
    const ticket = ++serial.current;
    setBusy(true); setError(""); setNotice(""); setFreshness({});
    try {
      const value = await preparationGet(draftId, "description/choices");
      if (!current(ticket)) return;
      if (!validateChoiceLedger(value, draftId)) throw new Error("invalid_choice_journal");
      setJournal(value);
      const unresolved = pendingRequests?.get(pendingKey) || pending;
      if (unresolved) {
        const match = value.entries.find((entry: any) => entry.record_id === unresolved.recordId &&
          entry.request?.request_id === unresolved.payload.request_id);
        if (match) {
          if (!exactJson(match.request, unresolved.payload)) throw new Error("pending_choice_conflict");
          pendingRequests?.delete(pendingKey); setPending(null);
          setNotice("Ankstesnis pasirinkimas rastas istorijoje. Jo dabartinį tekstą tikrinkite atskirai.");
        }
      }
    } catch {
      if (current(ticket)) setError("Pasirinkimų istorijos saugiai įkelti nepavyko. Naujo pasirinkimo neįrašykite.");
    } finally { if (current(ticket)) setBusy(false); }
  }

  async function inspectFacts() {
    if (locked || !validContext || !currentTarget) return;
    const ticket = ++serial.current;
    setBusy(true); setError(""); setNotice(""); resetFacts();
    try {
      const request = buildReviewSelection(ledger, targets, draftId, preflight.record_id,
        targetNumber, selectedReviews);
      const value = await preparationPost(draftId,
        `saved_forms/${preflight.record_id}/description/facts`, request);
      if (!current(ticket)) return;
      if (!validateFactPolicy(value, request, draftId, preflight.record_id))
        throw new Error("invalid_fact_policy");
      setReviewSelection(request); setFacts(value);
      setNotice("Gauti tik pažymėtų peržiūrų teiginiai. Visus kandidatų skirtumus ir išimtis peržiūrėkite patys.");
    } catch {
      if (current(ticket)) setError("Teiginių peržiūra neprieinama arba kontekstas pasikeitė. Atnaujinkite šaltinius.");
    } finally { if (current(ticket)) setBusy(false); }
  }

  async function inspectComposition() {
    if (locked || !facts || !reviewSelection || !validContext) return;
    const ticket = ++serial.current;
    setBusy(true); setError(""); setNotice(""); resetProposal();
    try {
      const request = buildCompositionRequest(facts, reviewSelection, chosen,
        choiceReasons, resolutionReasons, rejectedReasons);
      const value = await preparationPost(draftId,
        `saved_forms/${preflight.record_id}/description/composition`, request);
      if (!current(ticket)) return;
      if (!validateComposition(value, request, facts)) throw new Error("invalid_composition");
      setCompositionRequest(request); setProposal(value);
      setNotice(value.state === "blocked"
        ? "Pasiūlymas blokuojamas. Peržiūrėkite visas priežastis; tekstas nerodomas kaip pasirinkimas."
        : "Dabartinis siūlomas tekstas pateiktas atskirai nuo originalo ir galutinio lauko.");
    } catch {
      if (current(ticket)) setError("Patikrinkite aiškius teiginių pasirinkimus ir visų alternatyvų pagrindimus. Pasenusias peržiūras įkelkite iš naujo.");
    } finally { if (current(ticket)) setBusy(false); }
  }

  async function saveChoice(override?: Pending) {
    const retry = !!override;
    if (disabled || busy || (!retry && pending) || (retry && pending !== override)) return;
    if (retry && !canRetryPendingChoice(override, draftId, preflight?.record_id)) return;
    let toSend: Pending;
    try {
      if (retry) toSend = override!;
      else {
        if (!journal || !proposal || !compositionRequest || !validContext)
          throw new Error("missing_current_preview");
        const payload = buildChoiceRequest(globalThis.crypto?.randomUUID?.(), journal,
          draftId, compositionRequest, proposal, reason);
        toSend = { draftId, recordId: preflight.record_id, payload };
      }
    } catch {
      setError("Įkelkite pasirinkimų istoriją, patikrinkite dabartinį pasiūlymą ir įrašykite atskirą pagrindimą.");
      return;
    }
    const ticket = ++serial.current;
    pendingRequests?.set(pendingKey, toSend); setPending(toSend);
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await preparationPost(toSend.draftId,
        `saved_forms/${toSend.recordId}/description/choices`, toSend.payload);
      if (!current(ticket)) return;
      if (!validateChoiceLedger(result, draftId) || !result.entries.some((entry: any) =>
        entry.record_id === toSend.recordId && exactJson(entry.request, toSend.payload)))
        throw new Error("uncertain_choice_response");
      pendingRequests?.delete(pendingKey); setPending(null); setJournal(result);
      resetProposal();
      setNotice("Redakcinis pasirinkimas įrašytas kaip istorinis ketinimas. Dabartinį tekstą tikrinkite atskirai; deklaracija nepakeista.");
    } catch (caught: any) {
      if (current(ticket)) {
        // Once an earlier attempt was uncertain, no later error proves that
        // it did not commit. Only an exact historical intent match clears it.
        if (!retry && isDefiniteChoiceRejection(caught)) {
          pendingRequests?.delete(pendingKey); setPending(null); resetFacts(); setJournal(null);
          setError("Serveris aiškiai atmetė pasirinkimą. Atnaujinkite peržiūras ir pradėkite iš naujo.");
        } else setError("Įrašymo baigtis neaiški. Įkelkite istoriją arba kartokite tiksliai tą patį įrašymo prašymą.");
      }
    } finally { if (current(ticket)) setBusy(false); }
  }

  async function checkFreshness(receipt: string) {
    if (disabled || busy) return;
    const ticket = ++serial.current;
    setBusy(true); setError("");
    setFreshness(previous => { const next = { ...previous }; delete next[receipt]; return next; });
    try {
      const value = await preparationGet(draftId, `description/choices/${receipt}/freshness`);
      if (!current(ticket)) return;
      if (!validateChoiceFreshness(value, receipt)) throw new Error("invalid_choice_freshness");
      setFreshness(previous => ({ ...previous, [receipt]: value }));
    } catch {
      if (current(ticket)) setError("Dabartinio teksto patikra nepavyko. Istorinis pasirinkimas nėra galutinis tekstas.");
    } finally { if (current(ticket)) setBusy(false); }
  }

  const candidateById = new Map((facts?.policy_report?.candidates || []).map((item: any) => [item.fact_id, item]));
  const candidate = (factId: string): any => candidateById.get(factId);
  const ownChoices = journal?.entries?.filter((entry: any) => entry.record_id === preflight?.record_id) || [];
  useWorkWindowGuard({dirty: Object.keys(chosen).length > 0 || !!reason.trim() || Object.values(choiceReasons).some(value => !!value.trim()) || Object.values(resolutionReasons).some(value => !!value.trim()) || Object.values(rejectedReasons).some(value => !!value.trim()), pending: !!pending, busy: busy && !!pending, label: 'Aprašymo redakcinis pasirinkimas'});
  return <section aria-label="Prekės aprašymo redakcinis pasiūlymas">
    <h5>Originalas, siūlomas tekstas ir galutinis laukas</h5>
    <p>{warning}</p>
    <p><strong>Išsaugotoje deklaracijoje dabar įrašytas aprašymas:</strong> {typeof currentTarget?.description === "string" ? currentTarget.description : "Pasirinkite prekę"}</p>
    <p><strong>Galutinis patvirtintas tekstas:</strong> nepatvirtintas. Šiame žingsnyje jis neįrašomas.</p>
    {error ? <p role="alert">{error}</p> : null}
    {notice ? <p role="status">{notice}</p> : null}
    {busy ? <p role="status">Tikrinama…</p> : null}
    {pending ? <div role="status"><p>Vieno pasirinkimo įrašymo baigtis neaiški. Naujas pasirinkimas blokuojamas.</p>
      <button type="button" disabled={disabled || busy} onClick={loadJournal}>Tikrinti istoriją</button>
      {canRetryPendingChoice(pending, draftId, preflight?.record_id) ?
        <button type="button" disabled={disabled || busy} onClick={() => saveChoice(pending)}>Pakartoti tą patį įrašymo prašymą</button> : null}
    </div> : null}
    <label>Prekė <select value={targetNumber} disabled={locked || !validContext}
      onChange={event => { setTargetNumber(Number(event.target.value)); setSelectedReviews([]); resetFacts(); }}>
      <option value={0}>Pasirinkite prekę</option>
      {(targets?.targets || []).map((item: any) => <option key={item.goods_item_number} value={item.goods_item_number}>
        Prekė {item.goods_item_number}</option>)}
    </select></label>
    {targetNumber > 0 ? <><p>Aiškiai pažymėkite kiekvieną dokumento peržiūros kvitą, kurio teiginius norite svarstyti. Nepažymėti kvitai gali blokuoti pasiūlymą.</p>
      {matching.length ? <ul>{matching.map((entry: any) => <li key={entry.receipt_sha256}>
        <label><input type="checkbox" disabled={locked} checked={selectedReviews.includes(entry.receipt_sha256)}
          onChange={event => { setSelectedReviews(previous => event.target.checked
            ? [...previous, entry.receipt_sha256] : previous.filter(id => id !== entry.receipt_sha256)); resetFacts(); }} />
          {labels[entry.request.link.property] || "Savybė"}: {entry.link_receipt?.content?.literal} · dokumentas {entry.link_receipt?.content?.document_id} · peržiūra {entry.recorded_at}</label>
      </li>)}</ul> : <p>Šiai prekei dokumentų teiginių peržiūrų nėra.</p>}
      <button type="button" disabled={locked || selectedReviews.length === 0 || !validContext} onClick={inspectFacts}>Peržiūrėti pasirinktų kvitų teiginius</button>
    </> : null}
    {facts ? <section aria-label="Nepatvirtinti teiginiai ir šaltiniai">
      <h6>Nepatvirtinti teiginiai, kilmė ir išimtys</h6>
      {facts.identity_conflicts.length ? <p role="alert">Dokumento tapatybės teiginiai prieštarauja vienas kitam; siūlomas tekstas blokuojamas.</p> : null}
      {facts.review_bundle.unselected_matching_receipt_sha256s.length ? <p role="alert">Yra nepasirinktų šios prekės peržiūrų. Galutinis pasiūlymas blokuojamas.</p> : null}
      <ul>{facts.policy_report.candidates.map((item: any) => <li key={item.fact_id}>
        {labels[item.property] || "Savybė"}{item.attribute ? ` / ${item.attribute}` : ""}: <q>{item.literal}</q> ·
        {item.policy_state === "excluded" ? " politikos atmestas" : " peržiūros kandidatas"} ·
        dokumentas {facts.fact_provenance[item.fact_id].document_id} ·
        peržiūrėjo darbuotojas {facts.fact_provenance[item.fact_id].review_actor_id} ·
        vieta {locationLabel(facts.fact_provenance[item.fact_id].verified_content_location_observation)}
        {item.policy_reasons.length ? <div>Priežastys: {item.policy_reasons.map(reasonLabel).join(", ")}</div> : null}
      </li>)}</ul>
      {facts.policy_report.properties.map((slot: any) => {
        const key = slotKey(slot.property, slot.attribute);
        return <fieldset key={key} disabled={locked}><legend>{labels[slot.property] || slot.property}{slot.attribute ? ` / ${slot.attribute}` : ""}</legend>
          <p>{states[slot.state] || "Reikia papildomos patikros"}. Pirmenybė šaltiniui nereiškia automatinio pasirinkimo.</p>
          <label>Aiškiai pasirinktas teiginys <select value={chosen[key] || ""}
            onChange={event => { setChosen(previous => ({ ...previous, [key]: event.target.value })); resetProposal(); }}>
            <option value="">Nepasirinkta</option>
            {slot.candidate_fact_ids.map((factId: string) => <option key={factId} value={factId}>
              {candidate(factId)?.literal} · {roles[candidate(factId)?.source?.kind] || "Dokumentas"} ·
              dokumentas {facts.fact_provenance[factId]?.document_id} ·
              {locationLabel(facts.fact_provenance[factId]?.verified_content_location_observation)}</option>)}
          </select></label>
          {chosen[key] ? <label>Pasirinkimo pagrindimas <textarea value={choiceReasons[key] || ""} maxLength={256}
            onChange={event => { setChoiceReasons(previous => ({ ...previous, [key]: event.target.value })); resetProposal(); }} /></label> : null}
          {slot.state === "differing_literals_require_review" && chosen[key] ? <>
            <label>Visų skirtingų alternatyvų įvertinimo pagrindimas <textarea value={resolutionReasons[key] || ""} maxLength={256}
              onChange={event => { setResolutionReasons(previous => ({ ...previous, [key]: event.target.value })); resetProposal(); }} /></label>
            {slot.candidate_fact_ids.filter((id: string) => id !== chosen[key]).map((id: string) =>
              <label key={id}>Kodėl nenaudoti <q>{candidate(id)?.literal}</q> (dokumentas {facts.fact_provenance[id]?.document_id})
                <textarea value={rejectedReasons[`${key}:${id}`] || ""} maxLength={256}
                  onChange={event => { setRejectedReasons(previous => ({ ...previous, [`${key}:${id}`]: event.target.value })); resetProposal(); }} />
              </label>)}</> : null}
        </fieldset>;
      })}
      <button type="button" disabled={locked} onClick={inspectComposition}>Patikrinti tik aiškiai pasirinktą formuluotę</button>
    </section> : null}
    {proposal ? <section aria-label="Dabartinis redakcinis pasiūlymas">
      <h6>Dabar atrinkti originalūs pavadinimo teiginiai (šaltinio teiginiai)</h6>
      {proposal.original_name_claims.length ? <ul>{proposal.original_name_claims.map((item: any) =>
        <li key={item.fact_id}><q>{item.literal}</q> · {roles[item.source.kind] || "Dokumentas"} ·
          {item.policy_state === "excluded" ? "neįtrauktas į siūlomą tekstą" : "peržiūros kandidatas"}
          {item.policy_reasons.length ? ` · ${item.policy_reasons.map(reasonLabel).join(", ")}` : ""}</li>)}</ul>
        : <p>Pavadinimo teiginių nėra.</p>}
      <p><strong>Siūlomas, dar nepatvirtintas tekstas:</strong> {proposal.state === "editorial_candidate_requires_review"
        ? <q>{proposal.proposed_wording}</q> : "nėra – pasiūlymas blokuojamas"}</p>
      {proposal.blockers.length ? <p role="alert">Blokavimo priežastys: {proposal.blockers.map(blockerLabel).join(", ")}</p> : null}
      <p><strong>Galutinis patvirtintas tekstas:</strong> nėra. Išsaugotos deklaracijos aprašymas nepakeistas.</p>
      {proposal.state === "editorial_candidate_requires_review" ? <>
        <button type="button" disabled={disabled || busy} onClick={loadJournal}>Įkelti pasirinkimų istoriją</button>
        {journal ? <><label>Atskiras redakcinio pasirinkimo pagrindimas <textarea value={reason} maxLength={1000}
          disabled={locked} onChange={event => setReason(event.target.value)} /></label>
          <button type="button" disabled={locked || reason.trim().length < 3} onClick={() => saveChoice()}>Įrašyti istorinį redakcinį ketinimą</button></> : null}
      </> : null}
    </section> : null}
    {!proposal ? <button type="button" disabled={disabled || busy} onClick={loadJournal}>Įkelti redakcinių pasirinkimų istoriją</button> : null}
    {journal ? <section aria-label="Istoriniai redakciniai pasirinkimai">
      <h6>Šios išsaugotos deklaracijos redakcinių pasirinkimų istorija</h6>
      <p>Istoriniai kvitai teksto nesaugo ir nėra aktyvus ar galutinis aprašymas.</p>
      {ownChoices.length ? <ul>{ownChoices.map((entry: any) => <li key={entry.receipt_sha256}>
        {entry.recorded_at} · darbuotojas {entry.actor_id} · prekė {entry.observation.target_goods_item_number}
        <button type="button" disabled={disabled || busy} onClick={() => checkFreshness(entry.receipt_sha256)}>Dabar iš naujo patikrinti tekstą</button>
        {freshness[entry.receipt_sha256]?.state === "current_editorial_candidate_requires_review"
          ? <p>Dabartinis, dar nepatvirtintas pasiūlymas: <q>{freshness[entry.receipt_sha256].proposed_wording}</q></p>
          : <p>{freshness[entry.receipt_sha256] ? "Pasenęs arba neprieinamas – tekstas nerodomas." : "Dabartinis tekstas nepatikrintas."}</p>}
      </li>)}</ul> : <p>Šiai deklaracijai redakcinių pasirinkimų nėra.</p>}
    </section> : null}
    <PreparationDescriptionApply draftId={draftId} preflight={preflight} targets={targets}
      choices={ownChoices} freshness={freshness} pendingRequests={pendingRequests}
      disabled={disabled || busy || !!pending} onApplied={onApplied} />
  </section>;
}
