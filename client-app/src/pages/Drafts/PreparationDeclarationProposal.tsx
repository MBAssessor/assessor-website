import { useWorkWindow, useWorkWindowGuard } from '../../WorkWindowContext';
import { openExistingDeclaration } from '../../existingDeclarationNavigation.js';
import React, { useCallback, useEffect, useRef, useState } from "react";
import { preparationPost, preparationGet } from "../../api/orderDrafts";
import PreparationInvoiceLines from "./PreparationInvoiceLines";
import PreparationRuleChecks from "./PreparationRuleChecks";
import PreparationIe515Preview from "./PreparationIe515Preview";
import PreparationReferenceProposal from "./PreparationReferenceProposal";
import PreparationMassProposal from "./PreparationMassProposal";
import PreparationDescriptionReview from "./PreparationDescriptionReview";
import PreparationMassFreshness from "./PreparationMassFreshness";
import PreparationFormReviewCompletion from "./PreparationFormReviewCompletion";
import CustomsForm from "../../CustomsForm";
import { SavedTemplate } from "../../NewFromTemplate";

const fields = { currency: "Valiuta", total_amount: "Deklaruojamų prekių sąskaitos suma",
  incoterm: "Pristatymo sąlygos", incoterm_place: "Pristatymo sąlygų vieta (kartu su sąlygomis)", gross_weight: "Visos siuntos bruto masė" };
const reviewNotes = { business_rule_coverage_incomplete: "Nepilna verslo taisyklių patikra",
  full_declaration_review_required: "Reikalinga galutinė deklaracijos peržiūra", canonical_form_issues: "Formoje yra pastabų",
  dataset_validation_failed: "Bendra duomenų patikra nepraeita", goods_projection_mismatch: "Prekių sąrašai nesutampa",
  initial_sources_require_review: "Pradiniai šaltiniai reikalauja peržiūros", goods_projection_source_changed: "Prekių sąrašo kilmės peržiūra paseno",
  mass_sources_require_review: "Išsaugotų masių kilmė reikalauja peržiūros",
  attachment_presence_requires_review: "Priedų nuorodas reikia sutikrinti", attachment_package_approval_required: "Priedų paketas dar nepatvirtintas",
  conditional_rule_coverage_incomplete: "Nepilna sąlyginių taisyklių aprėptis", conditional_rules_pending: "Yra neužbaigtų sąlygų patikrų",
  classifier_lists_unavailable: "Neprieinami patikrai reikalingi žinynai",
  form_catalog_changed_since_initial_save: "Pasikeitė formos patikrų katalogas" };
const reviewScopes = { reference_level_and_goods_membership: "Dokumentų taikymas konkrečioms prekėms ir deklaracijos lygmeniui",
  date_and_page_binding: "Dokumentų datų ir puslapių atitiktis", business_rules: "Pilna verslo taisyklių patikra" };

export default function PreparationDeclarationProposal({ draftId, sources, disabled }) {
  const workspace = useWorkWindow();
  const descriptionPending = useRef(new Map());
  const formReviewPending = useRef(new Map());
  const [goodsSelection, setGoodsSelection] = useState(null);
  const selectGoods = useCallback(value => setGoodsSelection(value), []);
  const [selected, setSelected] = useState([]);
  const [scope, setScope] = useState(false);
  const [busy, setBusy] = useState(false);
  const [writing, setWriting] = useState(false);
  const [proposal, setProposal] = useState(null);
  const [error, setError] = useState("");
  const [editor, setEditor] = useState(null);
  const [saved, setSaved] = useState(null);
  const [savedForms, setSavedForms] = useState(null);
  const [referenceSaved, setReferenceSaved] = useState(null);
  const [massSaved, setMassSaved] = useState(null);
  const [descriptionSaved, setDescriptionSaved] = useState(null);
  const [preflight, setPreflight] = useState(null);
  const [projectionReviewed, setProjectionReviewed] = useState(false);
  const [projectionReason, setProjectionReason] = useState("");
  const [projectionSaved, setProjectionSaved] = useState(null);
  const [correspondenceReviewed, setCorrespondenceReviewed] = useState(false);
  const [preflightBusy, setPreflightBusy] = useState(false);
  const [preflightError, setPreflightError] = useState("");
  const [savedFormsError, setSavedFormsError] = useState("");
  const [openedSaved, setOpenedSaved] = useState(null);
  const [savedEditing, setSavedEditing] = useState(false);
  const [savedRevision, setSavedRevision] = useState(0);
  const [draftReviews, setDraftReviews] = useState(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const [reviewAck, setReviewAck] = useState(false);
  const [reviewReason, setReviewReason] = useState("");
  const [reviewRequestId, setReviewRequestId] = useState(null);
  const [reviewSaved, setReviewSaved] = useState(false);
  useEffect(() => { setDraftReviews(null); setReviewAck(false); setReviewReason(""); setReviewRequestId(null); setReviewError(""); setReviewSaved(false); }, [draftId, preflight, savedEditing]);
  useEffect(() => { setReviewRequestId(null); setReviewSaved(false); }, [reviewReason, reviewAck]);
  useEffect(() => { setProjectionReviewed(false); setProjectionReason(""); setCorrespondenceReviewed(false); }, [preflight, savedEditing]);
  useEffect(() => {
    let active = true;
    setSavedForms(null); setSavedFormsError(""); setPreflight(null); setPreflightError(""); setProjectionSaved(null);
    if (sources) preparationGet(draftId, "saved_forms").then(result => { if (active) setSavedForms(result); })
      .catch(() => { if (active) setSavedFormsError("Išsaugotų šios bylos juodraščių patikrinti nepavyko."); });
    return () => { active = false; };
  }, [draftId, sources?.evidence_fingerprint, saved?.id, savedRevision]);
  useEffect(() => { setProposal(null); setScope(false); setError(""); }, [draftId, sources?.evidence_fingerprint]);
  useEffect(() => { setProposal(null); setError(""); }, [selected, scope, goodsSelection]);
  useEffect(() => { setScope(false); }, [goodsSelection]);
  async function checkSavedForm(recordId) {
    setPreflightBusy(true); setPreflight(null); setPreflightError("");
    try {
      const result = await preparationGet(draftId, `saved_forms/${recordId}/preflight`);
      const links = await preparationGet(draftId, "saved_forms");
      setSavedForms(links); setPreflight(result);
    } catch { setPreflightError("Išsaugotos versijos patikrinti nepavyko. Atnaujinkite bylą ir jos deklaracijų sąrašą."); }
    finally { setPreflightBusy(false); }
  }
  async function synchronizeGoods() {
    if (!currentPreflight) return;
    const refreshing = !!currentPreflight.can_refresh_goods;
    setWriting(true); setBusy(true); setPreflightError("");
    try {
      const result = await preparationPost(draftId, `saved_forms/${currentPreflight.record_id}/goods_projection${refreshing ? "/refresh" : ""}`, {
        expected_dataset_id: currentPreflight.dataset_id, expected_dataset_sha256: currentPreflight.dataset_sha256,
        expected_preflight_fingerprint: currentPreflight.fingerprint, reviewed_projection: projectionReviewed, reason: projectionReason,
        ...(refreshing ? { reviewed_correspondence: correspondenceReviewed } : {}) });
      setProjectionSaved({ ...result, is_refresh: refreshing }); setPreflight(null); setProjectionReviewed(false); setProjectionReason("");
      const links = await preparationGet(draftId, "saved_forms"); setSavedForms(links);
    } catch (err) {
      setPreflightError(err?.status === 409 ? "Versija arba jos patikros pasikeitė. Atnaujinkite patikrą ir peržiūrėkite iš naujo."
        : "Prekių sąrašo perkelti nepavyko. Patikrinkite įrašytus numerius, aprašymus ir pilnus kodus; esamas užpildytas sąrašas neperrašomas.");
    } finally { setWriting(false); setBusy(false); }
  }
  async function loadDraftReviews() {
    if (!currentPreflight) return;
    setReviewBusy(true); setReviewError("");
    try {
      const value = await preparationGet(draftId, `saved_forms/${currentPreflight.record_id}/draft_reviews`);
      setDraftReviews({ ...value, source_draft_id: draftId });
    } catch { setReviewError("Peržiūrų istorijos patikrinti nepavyko. Atnaujinkite parengties patikrą."); }
    finally { setReviewBusy(false); }
  }
  async function recordDraftReview() {
    if (!currentPreflight || !currentDraftReviews || !reviewAck) return;
    const requestId = reviewRequestId || crypto.randomUUID();
    setWriting(true); setReviewRequestId(requestId); setReviewBusy(true); setBusy(true); setReviewError("");
    try {
      const value = await preparationPost(draftId, `saved_forms/${currentPreflight.record_id}/draft_reviews`, {
        request_id: requestId, expected_dataset_id: currentPreflight.dataset_id,
        expected_dataset_sha256: currentPreflight.dataset_sha256,
        expected_preflight_fingerprint: currentPreflight.fingerprint, reviewed_snapshot: reviewAck, reason: reviewReason });
      setDraftReviews({ ...value, source_draft_id: draftId }); setReviewSaved(true);
    } catch (err) { setReviewError(err?.status === 409
      ? "Versija, šaltiniai arba peržiūros duomenys pasikeitė. Atnaujinkite parengties patikrą ir peržiūrėkite iš naujo."
      : "Peržiūros įrašo išsaugoti nepavyko. Pakartoti galima su tuo pačiu pagrindimu."); }
    finally { setWriting(false); setReviewBusy(false); setBusy(false); }
  }
  async function build() {
    setBusy(true); setError("");
    try {
      const result = await preparationPost(draftId, "declaration_proposal", { fields: selected,
        expected_evidence_fingerprint: sources.evidence_fingerprint, reviewed_scope: scope,
        ...(goodsSelection ? { goods_candidate_ids: goodsSelection.candidate_ids,
          expected_line_evidence_fingerprint: goodsSelection.line_evidence_fingerprint } : {}) });
      setProposal(result);
    } catch (err) {
      setError(err?.status === 409 ? "Šaltiniai arba pasirinkimai pasikeitė. Atnaujinkite patikras ir peržiūrėkite suvestinę."
        : "Pirmiausia pasirinktų laukų šaltinius pritaikykite suvestinei. Patikrinkite, ar reikšmės ir jų apimtis tinkamos.");
    } finally { setBusy(false); }
  }
  const currentPreflight = !savedEditing && preflight && preflight.source_draft_id === draftId && savedForms?.items?.some(item => item.available &&
    item.record_id === preflight.record_id && item.latest_dataset_id === preflight.dataset_id &&
    item.latest_version_no === preflight.version_no && item.latest_dataset_status === preflight.dataset_status) ? preflight : null;
  const current = proposal && proposal.evidence_fingerprint === sources?.evidence_fingerprint ? proposal : null;
  const currentDraftReviews = currentPreflight && draftReviews?.source_draft_id === draftId &&
    draftReviews.record_id === currentPreflight.record_id && draftReviews.current?.dataset_id === currentPreflight.dataset_id &&
    draftReviews.current?.preflight_fingerprint === currentPreflight.fingerprint ? draftReviews : null;
  useWorkWindowGuard({ dirty: selected.length > 0 || scope || !!projectionReason.trim() || projectionReviewed || correspondenceReviewed || !!reviewReason.trim() || reviewAck, busy: writing,
    pending: descriptionPending.current.size > 0 || formReviewPending.current.size > 0, label: 'Deklaracijos parengimas' });
  return <section style={{ borderTop: "1px solid #64748b", marginTop: 16, paddingTop: 12 }}>
    <PreparationInvoiceLines draftId={draftId} sources={sources} disabled={disabled || busy || !!editor || !!openedSaved} onSelectionChange={selectGoods} />
    <h3>Deklaracijos duomenų ruošinys</h3>
    {savedForms?.items?.length ? <div>
      <h4>Šiai bylai jau išsaugotos deklaracijos</h4>
      <p>Tai pradinių išsaugojimų istorija. Ji nepatvirtina dabartinės deklaracijos versijos ar šaltinių aktualumo.</p>
      <ul>{savedForms.items.map((item, index) => <li key={item.record_id || index}>{item.available
        ? `${item.lrn} · naujausia versija ${item.latest_version_no} · ${item.status === "draft" ? "juodraštis" : "būseną tikrinkite archyve"}`
        : "Ankstesnio susiejimo patikrinti nepavyko. Reikia darbuotojo peržiūros."}
        {item.available ? <button disabled={disabled || busy || !!editor || !!openedSaved} onClick={() => openExistingDeclaration(item.record_id, { openWindow: workspace.openWindow, onInline: recordId => setOpenedSaved({ draftId, recordId }) })}>Atverti deklaraciją {item.lrn}</button> : null}
        {item.available ? <button disabled={disabled || busy || preflightBusy || !!editor || savedEditing}
          onClick={() => checkSavedForm(item.record_id)}>Patikrinti parengties spragas · {item.lrn}</button> : null}</li>)}</ul>
      <a href="/client/records-archive">Atverti deklaracijų archyvą</a>
    </div> : null}
    {savedFormsError ? <p role="alert">{savedFormsError}</p> : null}
    {projectionSaved ? <p role="status">Bendras prekių sąrašas {projectionSaved.is_refresh ? "atnaujintas" : "sudarytas"} naujoje juodraščio versijoje {projectionSaved.version_no}. Ankstesnė versija išsaugota. Darbuotojo ir verslo taisyklių peržiūra dar privaloma; pateikimas neatliktas.</p> : null}
    {referenceSaved?.source_draft_id === draftId ? <p role="status">{referenceSaved.changed || referenceSaved.replayed ? `Dokumentų nuorodos išsaugotos juodraščio versijoje ${referenceSaved.version_no}. Ankstesnės versijos išsaugotos.` : "Pasirinktos nuorodos jau buvo įrašytos. Nauja versija nesukurta."} Galutinė deklaracijos peržiūra dar privaloma; pateikimas neatliktas.</p> : null}
    {preflightError ? <p role="alert">{preflightError}</p> : null}
    {currentPreflight ? <section aria-label="Išsaugotos versijos parengties patikra">
      <h4>Išsaugotos deklaracijos {savedForms.items.find(item => item.record_id === currentPreflight.record_id)?.lrn} parengties spragos · versija {currentPreflight.version_no}</h4>
      <p>Tikrinama konkreti išsaugota versija. Ši patikra nekeičia jos būsenos ir nesuteikia leidimo pateikti muitinei.</p>
      {currentPreflight.attachment_preflight ? <section aria-label="Juodraščio ir priedų nuorodų palyginimas">
        <h5>Juodraščio ir priedų nuorodų palyginimas</h5>
        <p>{currentPreflight.attachment_preflight.state === "matched"
          ? "Sutampa LRN, taikomas MRN ir dokumentų tipų, kodų bei numerių buvimas."
          : currentPreflight.attachment_preflight.state === "mismatch"
            ? "Deklaracijos ir priedų plano duomenys nesutampa. Reikia sutikrinti nuorodas ir LRN."
            : "Priedų palyginimas neprieinamas. Patikrinkite priedų planą, originalus ir paketą."}</p>
        <p>Šis palyginimas dar nepatvirtina dokumentų datų, jų taikymo konkrečiai prekei ar visų deklaracijos duomenų. Ta pati dokumento nuoroda gali kartotis prie kelių prekių.</p>
        <p>Priedų paketas: {currentPreflight.attachment_preflight.package?.state === "approved" ? "patvirtintas atskirai" : currentPreflight.attachment_preflight.package?.state === "prepared" ? "parengtas, dar nepatvirtintas" : "patikrinto paketo nėra"}. Paketo patvirtinimas nesuteikia leidimo pateikti deklaraciją.</p>
        {currentPreflight.attachment_preflight.canonical_occurrences?.length ? <details><summary>Deklaracijoje įrašytos dokumentų nuorodos</summary>
          <table style={{width:760,maxWidth:"100%",tableLayout:"fixed",overflowWrap:"anywhere"}}><thead><tr><th>Vieta</th><th>Paskirtis</th><th>Kodas</th><th>Numeris</th></tr></thead><tbody>
            {currentPreflight.attachment_preflight.canonical_occurrences.map((ref,index) => <tr key={index}>
              <td>{ref.path?.match(/GoodsItem\[(\d+)\]/) ? `Prekės pozicija ${ref.path.match(/GoodsItem\[(\d+)\]/)[1]}` : "Siunta"}</td>
              <td>{ref.kind === "transport" ? "Transporto dokumentas" : "Pagrindžiantis dokumentas"}</td><td>{ref.code || "Neįrašytas"}</td><td>{ref.number || "Neįrašytas"}</td>
            </tr>)}</tbody></table></details> : null}
        {currentPreflight.attachment_preflight.plan_references?.length ? <details><summary>Priedų plane įrašytos dokumentų nuorodos</summary>
          <table style={{width:760,maxWidth:"100%",tableLayout:"fixed",overflowWrap:"anywhere"}}><thead><tr><th>Paskirtis</th><th>Kodas</th><th>Numeris</th><th>Data</th><th>Susietų failų / kodėl nėra</th></tr></thead><tbody>
            {currentPreflight.attachment_preflight.plan_references.map((ref,index) => <tr key={index}>
              <td>{ref.kind === "transport" ? "Transporto dokumentas" : ref.kind === "additional" ? "Papildomas dokumentas" : "Pagrindžiantis dokumentas"}</td>
              <td>{ref.code || "Netaikomas"}</td><td>{ref.number}</td><td>{ref.date || "Neįrašyta"}</td><td>{ref.files.length ? ref.files.length : ref.missing_reason || "Failų nėra"}</td>
            </tr>)}</tbody></table></details> : null}
        {currentPreflight.attachment_preflight.comparison?.missing_in_plan?.length ? <p>Deklaracijos nuorodų, kurių nėra plane: {currentPreflight.attachment_preflight.comparison.missing_in_plan.length}.</p> : null}
        {currentPreflight.attachment_preflight.comparison?.missing_in_form?.length ? <p>Plano nuorodų, kurių nėra deklaracijoje: {currentPreflight.attachment_preflight.comparison.missing_in_form.length}.</p> : null}
      </section> : null}
      {currentPreflight.initial_source_freshness ? <section aria-label="Pradinio išsaugojimo šaltinių aktualumas">
        <h5>Pradinio išsaugojimo šaltinių aktualumas</h5>
        <p>{currentPreflight.initial_source_freshness.state === "current"
          ? "Pradinio išsaugojimo šaltiniai tebėra atkuriami ir sutampa."
          : currentPreflight.initial_source_freshness.state === "stale"
            ? "Pradinio išsaugojimo šaltiniai arba jų kilmės duomenys pasikeitė. Reikia peržiūros."
            : "Pradinio išsaugojimo šaltinių patikrinti nepavyko. Reikia peržiūros."}</p>
        <p>Tikrinami tik pirmą kartą išsaugant naudoti šaltiniai. Šis sutapimas nepatvirtina vėliau ranka pakeistų formos reikšmių ar visos deklaracijos teisingumo.</p>
        <ul><li>Bendrųjų laukų šaltiniai: {currentPreflight.initial_source_freshness.scalar_matches === true ? "sutampa" : currentPreflight.initial_source_freshness.scalar_matches === false ? "nesutampa" : "nepatikrinti"}.</li>
          {currentPreflight.initial_source_freshness.goods_matches !== null ? <li>Pasirinktų prekių aprašymų šaltiniai: {currentPreflight.initial_source_freshness.goods_matches === true ? "sutampa" : currentPreflight.initial_source_freshness.goods_matches === false ? "nesutampa" : "nepatikrinti"}.</li> : null}</ul>
      </section> : null}
      <p>Formos patikrų pastabų: {currentPreflight.form_inspection.issue_count}. Deklaracijos formoje prekių: {currentPreflight.goods_comparison.canonical_count}; bendrame duomenų sąraše: {currentPreflight.goods_comparison.dataset_count}.</p>
      {!currentPreflight.goods_comparison.matches ? <p>Formos prekės dar nesutampa su bendru deklaracijos duomenų sąrašu. Ši versija dar negali būti patvirtinta kaip galutinė.</p> : null}
      <ul><li>Privaloma darbuotojo peržiūra ir pilna verslo taisyklių patikra.</li>
        {!currentPreflight.dataset_validation.ok ? <li>Bendra duomenų patikra nepraeita; jos pastabos pateiktos žemiau.</li> : null}</ul>
      <table style={{width:760,maxWidth:"100%",tableLayout:"fixed"}}><thead><tr><th>Prekės numeris</th><th>Aprašymas</th><th>KN kodas iš formos</th><th>Peržiūra</th></tr></thead><tbody>
        {currentPreflight.goods_comparison.items.map((item,index) => <tr key={item.path || index}>
          <td>{item.goods_item_number || "Neįrašytas"}</td><td>{item.description || "Neįrašytas"}</td>
          <td>{item.commodity_code || "Trūksta pilno 6 + 2 ženklų kodo"}</td>
          <td>{item.issues.length ? "Reikia užpildyti arba patikslinti" : "Šie laukai yra; visos prekės parengtis nepatvirtinta"}</td></tr>)}
      </tbody></table>
      <PreparationFormReviewCompletion draftId={draftId} preflight={currentPreflight}
        disabled={disabled || busy || preflightBusy || !!editor || !!openedSaved}
        pendingRequests={formReviewPending.current} onCompleted={() => checkSavedForm(currentPreflight.record_id)} />
      <PreparationRuleChecks inspection={currentPreflight.form_inspection} fingerprint={currentPreflight.fingerprint} />
      <PreparationMassFreshness value={currentPreflight.mass_source_freshness} />
      <PreparationReferenceProposal draftId={draftId} preflight={currentPreflight} disabled={disabled || busy || preflightBusy || !!editor || !!openedSaved}
        onApplied={async value => { setReferenceSaved({ ...value, source_draft_id: draftId }); await checkSavedForm(value.record_id); }} />
      <PreparationIe515Preview draftId={draftId} preflight={currentPreflight} disabled={disabled || busy || preflightBusy || !!editor || !!openedSaved} />
      {massSaved?.source_draft_id === draftId ? <p role="status">{massSaved.provenance_only ? 'Masės kilmė atnaujinta nekeičiant reikšmės juodraščio versijoje' : 'Masė išsaugota juodraščio versijoje'} {massSaved.version_no}. Reikia tolesnės deklaracijos peržiūros.</p> : null}
      <PreparationMassProposal draftId={draftId} preflight={currentPreflight} disabled={disabled || busy || preflightBusy || !!editor || !!openedSaved}
        onRefresh={checkSavedForm}
        onApplied={async value => { setMassSaved({...value,source_draft_id:draftId}); await checkSavedForm(value.record_id); }} />
      <PreparationDescriptionReview draftId={draftId} preflight={currentPreflight}
        pendingRequests={descriptionPending.current}
        onApplied={async value => { setDescriptionSaved({ ...value, source_draft_id: draftId }); await checkSavedForm(value.record_id); }}
        disabled={disabled || busy || preflightBusy || !!editor || !!openedSaved} />
      {descriptionSaved?.source_draft_id === draftId ? <p role="status">Istorija patvirtino aprašymo pritaikymą versijai {descriptionSaved.version_no}. Dabartinė parengtis rodoma pagal naują patikrą. Prekių sąrašo, masių ir galutinės deklaracijos peržiūras reikia įvertinti iš naujo.</p> : null}
      <details><summary>Formos laukų patikrų pastabos</summary><ul>{currentPreflight.form_inspection.issues.map((issue,index) => <li key={index}>{issue.label || "Deklaracijos laukas"}: {issue.message}</li>)}</ul></details>
      <details><summary>Bendros duomenų patikros pastabos</summary><ul>{currentPreflight.dataset_validation.errors.map((issue,index) => <li key={index}>{issue.path === "metadata.template_review_required" ? "Reikalinga darbuotojo peržiūra." : issue.path === "goods_items" ? "Bendras prekių sąrašas dar neparengtas." : "Prekės eilutės numerį arba kodą reikia patikslinti."}</li>)}</ul></details>
      {currentPreflight.projection_state === "stale" ? <p>Anksčiau sudaryto sąrašo kilmės peržiūra paseno, nes forma pasikeitė. Vien sutampančių prekių reikšmių nepakanka naujam patvirtinimui.</p> : null}
      {currentPreflight.can_synchronize_goods ? <fieldset disabled={disabled || busy || preflightBusy || !!editor || !!openedSaved}>
        <legend>Pirmą kartą sudaryti bendrą prekių sąrašą iš formos</legend>
        <p>Bus kopijuojami tik lentelėje esantys prekių numeriai, aprašymai ir įrašyti pilni KN kodai. Kodų teisingumas šiuo veiksmu nepatvirtinamas.</p>
        <label style={{display:"block"}}><input type="checkbox" checked={projectionReviewed} onChange={e => setProjectionReviewed(e.target.checked)} />
          Sutikrinau šiuos duomenis ir noriu juos nukopijuoti į naujos juodraščio versijos bendrą sąrašą</label>
        <label style={{display:"block"}}>Perkėlimo pagrindimas <input value={projectionReason} maxLength={500} onChange={e => setProjectionReason(e.target.value)} /></label>
        <button disabled={!projectionReviewed || projectionReason.trim().length < 3} onClick={synchronizeGoods}>Sudaryti bendrą prekių sąrašą naujoje versijoje</button>
      </fieldset> : null}
      {currentPreflight.can_refresh_goods ? <fieldset disabled={disabled || busy || preflightBusy || !!editor || !!openedSaved}>
        <legend>Atnaujinti anksčiau sudarytą sąrašą naujoje versijoje</legend>
        <p>Sutikrinkite kiekvieną seną ir naują eilutę su dokumentais. Vien sutampantis numeris nepatvirtina, kad tai ta pati prekė. Prekių skaičiaus ir numerių tvarkos ši operacija nekeičia.</p>
        <table style={{width:760,maxWidth:"100%",tableLayout:"fixed"}}><thead><tr><th>Numeris</th><th>Anksčiau sąraše</th><th>Dabar formoje</th></tr></thead><tbody>
          {currentPreflight.projection_refresh_changes.map(item => <tr key={item.line_no}><td>{item.line_no}</td>
            <td>{item.before.description} · {item.before.commodity_code}</td><td>{item.after.description} · {item.after.commodity_code}</td></tr>)}
        </tbody></table>
        {currentPreflight.projection_refresh_changes.every(item => item.before.description === item.after.description && item.before.commodity_code === item.after.commodity_code)
          ? <p>Aprašymai ir kodai nepakito. Nauja peržiūra reikalinga dėl kitų formos arba katalogo pakeitimų.</p> : null}
        <label style={{display:"block"}}><input type="checkbox" checked={projectionReviewed} onChange={e => setProjectionReviewed(e.target.checked)} />
          Sutikrinau parodytus numerius, aprašymus ir įrašytus kodus</label>
        <label style={{display:"block"}}><input type="checkbox" checked={correspondenceReviewed} onChange={e => setCorrespondenceReviewed(e.target.checked)} />
          Patikrinau, kad kiekviena parodyta sena ir nauja eilutė atitinka tą pačią prekę</label>
        <label style={{display:"block"}}>Perkėlimo pagrindimas <input value={projectionReason} maxLength={500} onChange={e => setProjectionReason(e.target.value)} /></label>
        <button disabled={!projectionReviewed || !correspondenceReviewed || projectionReason.trim().length < 3} onClick={synchronizeGoods}>Atnaujinti bendrą prekių sąrašą naujoje versijoje</button>
      </fieldset> : null}
      <p>KN kodai neparenkami iš aprašymo; kiekiai ir kainos į kitokios paskirties muitinės laukus neperkeliami. Patikra nepakeičia deklaracijos ir nepatvirtina jos galutinės parengties.</p>
      <section aria-label="Darbuotojo juodraščio peržiūrų istorija" style={{maxWidth:760,overflowWrap:"anywhere"}}>
        <h5>Darbuotojo juodraščio peržiūrų istorija</h5>
        <p>Įrašas patvirtina tik tai, kad darbuotojas peržiūrėjo šią versiją ir matomas pastabas. Jis nepanaikina pastabų, neužfiksuoja galutinės deklaracijos ir nesuteikia leidimo pateikti muitinei.</p>
        <button disabled={disabled || busy || preflightBusy || reviewBusy || !!editor || !!openedSaved} onClick={loadDraftReviews}>Rodyti šios versijos peržiūrų istoriją</button>
        {reviewError ? <p role="alert">{reviewError}</p> : null}
        {draftReviews && !currentDraftReviews ? <p>Istorijos duomenys neatitinka rodomos patikros. Atnaujinkite parengties patikrą.</p> : null}
        {currentDraftReviews ? <>
          {currentDraftReviews.items.length ? <ul>{currentDraftReviews.items.map(item => <li key={item.receipt.request_id}>
            Versija {item.receipt.version_no} · {item.state === "current" ? "Atitinka dabartinę patikrą" : "Pasenusi peržiūra"} · darbuotojas #{item.receipt.reviewed_by} · {new Date(item.receipt.reviewed_at).toLocaleString("lt-LT")}
            <p>{item.receipt.reason}</p>
            <p>Peržiūros metu likusios pastabos: {item.receipt.observed.blockers.map(code => reviewNotes[code] || "Kitos parengties pastabos").join("; ") || "Šioje patikroje pastabų neužregistruota"}.</p>
            {item.receipt.observed.unresolved_scopes.length ? <p>Dar nepatikrinta: {item.receipt.observed.unresolved_scopes.map(scope => reviewScopes[scope] || "Kitos neatliktos patikros").join("; ")}.</p> : null}
            <p>Peržiūros įrašas nesuteikia galutinės parengties patvirtinimo.</p>
          </li>)}</ul> : <p>Šios deklaracijos peržiūrų dar neužregistruota.</p>}
          {currentDraftReviews.current.can_record_review ? <fieldset disabled={disabled || busy || preflightBusy || reviewBusy || !!editor || !!openedSaved}>
            <legend>Užregistruoti šios versijos peržiūrą su likusiomis pastabomis</legend>
            <label style={{display:"block"}}><input type="checkbox" checked={reviewAck} onChange={e => setReviewAck(e.target.checked)} />Peržiūrėjau šią versiją, šaltinių ir priedų patikras bei likusias pastabas; tai nėra leidimas pateikti deklaraciją</label>
            <label style={{display:"block"}}>Peržiūros pagrindimas ir tolesni darbai <input style={{display:"block",width:"100%",boxSizing:"border-box"}} value={reviewReason} maxLength={500} onChange={e => setReviewReason(e.target.value)} /></label>
            <button disabled={!reviewAck || reviewReason.trim().length < 3 || reviewSaved} onClick={recordDraftReview}>Užregistruoti peržiūrą</button>
          </fieldset> : <p>Šios būsenos deklaracijai naujos juodraščio peržiūros registruoti negalima.</p>}
          {reviewSaved ? <p role="status">Peržiūra užregistruota, likusios pastabos išsaugotos. Deklaracijos būsena nepakeista.</p> : null}
        </> : null}
      </section>
    </section> : null}

    {openedSaved ? <section>
      <h4>Išsaugotos deklaracijos peržiūra ir pildymas</h4>
      <p>Tęsiama esama deklaracija. Išsaugojimas sukurs naują jos duomenų versiją; pirmojo išsaugojimo kilmė liks istoriniu įrodymu.</p>
      <button disabled={savedEditing} onClick={() => setOpenedSaved(null)}>Uždaryti deklaracijos peržiūrą</button>
      {savedEditing ? <p>Prieš uždarydami išsaugokite pakeitimus arba atšaukite redagavimą formoje.</p> : null}
      <SavedTemplate key={`${openedSaved.draftId}-${openedSaved.recordId}`} recordId={openedSaved.recordId}
        preparationMode
        loadPath={`/api/admin/order_drafts/${openedSaved.draftId}/preparation/saved_forms/${openedSaved.recordId}`}
        onEditingChange={setSavedEditing} onSaved={() => setSavedRevision(value => value + 1)} />
    </section> : null}
    <p>Iš suvestinei pritaikytų šaltinių galima parengti eksporto formos ruošinį. Pasirinkite tik šiai deklaracijai tinkamus bendrus duomenis.</p>
    <fieldset disabled={disabled || busy || !!editor || !!openedSaved}><legend>Duomenys, kuriuos perkelti į ruošinį</legend>
      {Object.entries(fields).map(([key, label]) => <label key={key} style={{ display: "block" }}><input type="checkbox"
        checked={selected.includes(key)} onChange={e => setSelected(previous => e.target.checked
          ? [...previous, key] : previous.filter(field => field !== key))} /> {label}</label>)}
      <label style={{ display: "block", marginTop: 8 }}><input type="checkbox" checked={scope} onChange={e => setScope(e.target.checked)} />
        Patikrinau, kad pasirinkti bendri duomenys ir prekių aprašymai priklauso šiai deklaruojamai siuntai; pasirinkti aprašymai reiškia atskiras prekių eilutes</label>
      <button disabled={!scope || (!selected.length && !goodsSelection) || !sources} onClick={build}>Parengti deklaracijos duomenų ruošinį</button>
    </fieldset>
    <p>Atskirų prekių masės, kodai, procedūros, dalyvių duomenys ir dokumentų taikymo lygis lieka neužpildyti. Kelios sąskaitos nesumuojamos automatiškai.</p>
    <p>Pristatymo vieta perkeliama tik kartu su pasirinktomis pristatymo sąlygomis. Ilgesnę nei 35 ženklų vietą reikia patikslinti; šalies ir vietovės kodai iš teksto nenustatomi.</p>
    {current && !saved ? <div role="status">
      <p>Parengtas formos ruošinys. Archyvo deklaracija nesukurta; pateikimas muitinei išjungtas.</p>
      <table style={{ width: 760, maxWidth: "100%", tableLayout: "fixed" }}><thead><tr><th>Perkeltas laukas</th><th>Reikšmė</th></tr></thead><tbody>
        {current.applied_fields.map(item => <tr key={item.field}><td>{fields[item.field]}</td><td>{String(item.value)}</td></tr>)}
      </tbody></table>
      {current.applied_goods?.length ? <div><p>Perkelti tik pasirinkti prekių aprašymai:</p><ol>{current.applied_goods.map(item => <li key={item.candidate_id}>{item.description}</li>)}</ol></div> : null}
      <p>Formos patikrų pastabų: {current.inspection.issue_count}. Ruošinį dar reikia užpildyti ir peržiūrėti.</p>
      <details><summary>Peržiūrėti deklaracijos formos ruošinį</summary>
        <CustomsForm key={current.proposal_fingerprint} profileId={current.profile_id} initialTree={current.declaration} readOnly />
      </details>
      {!editor && !saved ? <button disabled={disabled || busy || !!openedSaved} onClick={() => setEditor(current)}>Atverti ruošinį pildymui ir išsaugojimui</button> : null}
    </div> : null}
    {editor ? <div>
      <h4>Deklaracijos juodraščio pildymas · byla #{editor.draft_id}</h4>
      <p>Išsaugant bus iš naujo patikrinti ruošinio šaltiniai. Pakeistos perkeltų laukų reikšmės bus pažymėtos kaip darbuotojo pakeitimai. Bus sukurtas tik juodraštis.</p>
      {editor.evidence_fingerprint !== sources?.evidence_fingerprint ? <p role="alert">Šaltinių peržiūra pasikeitė. Įvesti pakeitimai palikti ekrane; prieš išsaugojimą reikės peržiūrėti aktualius šaltinius.</p> : null}
      <CustomsForm key={`edit-${editor.proposal_fingerprint}`} profileId={editor.profile_id} initialTree={editor.declaration}
        preparationSource={{ draft_id: editor.draft_id, fields: editor.applied_fields.map(item => item.field),
          expected_evidence_fingerprint: editor.evidence_fingerprint, expected_proposal_fingerprint: editor.proposal_fingerprint, reviewed_scope: true,
          ...(editor.goods_candidate_ids?.length ? { goods_candidate_ids: editor.goods_candidate_ids,
            expected_line_evidence_fingerprint: editor.line_evidence_fingerprint } : {}) }}
        onSaved={result => { setSaved(result); setEditor(null); }} onCancel={() => setEditor(null)} />
    </div> : null}
    {saved ? <p role="status">Išsaugotas deklaracijos juodraštis {saved.lrn}. Jį rasite <a href="/client/records-archive">deklaracijų archyve</a>. Pateikimas muitinei neatliktas.</p> : null}
    {error ? <p role="alert" style={{ color: "#991b1b" }}>{error}</p> : null}
  </section>;
}
