import { useWorkWindowGuard } from '../../WorkWindowContext';
import React, { useEffect, useState } from "react";
import { getAttachmentPlan, getPreparationStatus, saveAttachmentPlan, approveAttachmentPackage,
  buildDeclarationAttachments, downloadDeclarationAttachments } from "../../api/orderDrafts";
import { readAttachmentPanel } from '../../attachmentPanelRead';

const blankReference = () => ({ kind: "supporting", logical_type: "", code: "", number: "", date: "", files: [], missing_reason: "" });
const states = { unplanned: "Neparengtas sąrašas", planned: "Sąrašas išsaugotas", prepared: "Paketas parengtas",
  approved: "Paketas patvirtintas", stale: "Duomenys pasikeitė — reikia peržiūros", blocked: "Reikia pašalinti trūkumus" };
const messages = {
  reference_without_file: "Trūksta bent vieno nurodyto dokumento failo.",
  document_scan_required: "Dokumentas dar nebaigė saugos patikros.",
  document_scan_or_digest_required: "Failas nepatikrintas arba pasikeitė. Reikia pakartotinės saugos patikros.",
  document_package_scan_required: "Paketo vientisumo patikra nepraėjo. Reikia peržiūros.",
  attachment_plan_stale: "Deklaracija arba dokumentai pasikeitė. Peržiūrėkite ir išsaugokite sąrašą iš naujo.",
  attachment_plan_changed: "Kitas veiksmas pakeitė sąrašą. Atnaujinkite peržiūrą prieš išsaugodami.",
  attachment_package_stale_or_missing: "Aktualus paketas dar neparengtas.",
  previous_package_stale: "Ankstesnis paketas pasenęs. Parenkite naują.",
  page_out_of_range: "Nurodyto puslapio faile nėra.",
  pdf_page_inspection_failed: "PDF puslapių nepavyko patikrinti. Reikia dokumento peržiūros.",
  pdf_page_inspection_busy: "PDF patikra šiuo metu užimta. Pabandykite dar kartą.",
  page_binding_requires_pdf: "Puslapių nuorodas galima nurodyti PDF failams.",
  file_format_mismatch: "Failo turinys neatitinka nurodyto formato.",
  every_document_must_be_selected_or_excluded_once: "Kiekvieną failą pasirinkite arba nurodykite neįtraukimo priežastį.",
};
const explain = code => messages[code] || "Patikrinkite dokumentų sąrašą, nuorodas ir privalomus laukus.";

export default function AttachmentPackagePanel({ draft, onPlanChange = () => {} }) {
  const [state, setState] = useState(null);
  const [preparation, setPreparation] = useState(null);
  const [version, setVersion] = useState("");
  const [lrn, setLrn] = useState("");
  const [mrn, setMrn] = useState("");
  const [references, setReferences] = useState([blankReference()]);
  const [exclusions, setExclusions] = useState({});
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const [pageInputs, setPageInputs] = useState({});
  const [baseFingerprint, setBaseFingerprint] = useState(null);
  const [planLoading, setPlanLoading] = useState(true);
  const [planError, setPlanError] = useState("");
  const [readinessError, setReadinessError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const docs = draft.documents || [];
  const selected = new Set(references.flatMap(r => r.files.map(f => f.document_id)));

  useEffect(() => {
    let active = true;
    setPlanLoading(true); setPlanError(""); setReadinessError(""); setPreparation(null);
    readAttachmentPanel({
      plan: signal => getAttachmentPlan(draft.id, signal), readiness: signal => getPreparationStatus(draft.id, signal),
      onPlan: result => {
      if (!active) return;
      setState(result); setPlanLoading(false);
      // Background polling must not overwrite the reviewer's unsaved selection.
      if (!dirty) setBaseFingerprint(result.fingerprint || null);
      if (!dirty && result.selection) {
        const p = result.selection;
        setVersion(p.declaration_version); setLrn(p.lrn || ""); setMrn(p.mrn || "");
        setReferences(p.references.map(r => ({ ...r, code: r.code || "", date: r.date || "", missing_reason: r.missing_reason || "" })));
        setExclusions(Object.fromEntries(p.excluded.map(e => [e.document_id, e.reason])));
      }
      },
      onReadiness: readiness => { if (active) setPreparation(readiness); },
      onPlanError: () => { if (active) { setPlanLoading(false); setPlanError("Dokumentų sąrašo patikra nepavyko. Išsaugoti duomenys nepakeisti; atnaujinkite peržiūrą."); } },
      onReadinessError: () => { if (active) { setPreparation(null); setReadinessError("Bendros parengties patikra nepasiekiama. Dokumentų sąrašą galima peržiūrėti atskirai."); } },
    });
    return () => { active = false; };
  }, [draft, draft.id, draft.updated_at, dirty, refresh]);

  function changed() { setDirty(true); setReviewed(false); }
  function patch(index, value) {
    changed(); setReferences(prev => prev.map((r, i) => i === index ? { ...r, ...value } : r));
  }
  async function action(operation) {
    // Invalidate dependent selections before mutations, including unknown outcomes.
    onPlanChange();
    setBusy(true); setError("");
    try {
      await operation();
      setRefresh(value => value + 1);
    }
    catch (err) {
      const detail = err.detail?.detail || err.detail;
      setError(Array.isArray(detail?.errors) ? detail.errors.map(explain).join(" ") : explain(detail));
    } finally { onPlanChange(); setBusy(false); }
  }
  async function save() {
    await action(async () => {
      const selection = { declaration_version: version, lrn: lrn || null, mrn: mrn || null,
        references: references.map(r => ({ ...r, code: r.code || null, date: r.date || null,
          missing_reason: r.files.length ? null : r.missing_reason || null })),
        excluded: docs.filter(d => !selected.has(d.id)).map(d => ({ document_id: d.id, reason: exclusions[d.id] || "" })) };
      const result = await saveAttachmentPlan(draft.id, selection, baseFingerprint);
      setState(result); setBaseFingerprint(result.fingerprint); setDirty(false); setReviewed(false);
    });
  }
  const disabled = busy || planLoading || Boolean(planError) || draft.status !== "draft";
  useWorkWindowGuard({dirty, busy, label: 'Dokumentų paketas'});
  return <section style={{ border: "1px solid #64748b", padding: 12, margin: "14px 0", borderRadius: 8 }}>
    <div role="status">
      <strong>Parengimo būsena: </strong>
      {preparation ? (["declaration_review_required", "business_review_required"].includes(preparation.state)
        ? (preparation.state === "business_review_required" ? "XML ir priedai susieti; verslo taisyklių patikra dar neužbaigta."
          : "Priedai patvirtinti; reikia galutinės deklaracijos peržiūros įrodymų.")
        : "Vyksta parengimas ir peržiūra.") : readinessError ? "Parengtis nepatikrinta." : "Tikrinama…"}
      <p>Parengimo modulis baigiasi ties „Parengta pateikti muitinei“. Pateikimas vykdomas atskirame modulyje.</p>
    </div>
    <h3>Dokumentų nuorodos ir originalų archyvas</h3>
    <p>Čia tvarkomas dokumentų nuorodų sąrašas. Originalų ZIP archyve saugomi visi nepakeisti pasirinkti failai; puslapių numeriai yra nuorodos į originalą. Muitinei parengtos PDF dalys iki 2,5 MB rodomos skiltyje „Priedai ir deklaracijos versija“.</p>
    <div>Būsena: <strong>{planLoading ? "Tikrinama" : planError ? "Patikra nepavyko" : states[state?.state] || "Būsena nepatvirtinta"}</strong>{dirty ? " · Yra neišsaugotų pakeitimų" : ""}</div>
    <button type="button" disabled={busy || planLoading} onClick={() => setRefresh(value => value + 1)}>Atnaujinti paketo peržiūrą</button>
    {planError && <p role="alert">{planError}</p>}
    {readinessError && <p role="alert">{readinessError}</p>}
    <fieldset disabled={disabled} style={{ margin: "10px 0" }}>
      <legend>Deklaracijos versija</legend>
      <label>Versijos pavadinimas <input value={version} maxLength={80} onChange={e => { changed(); setVersion(e.target.value); }} /></label>{" "}
      <label>LRN <input value={lrn} maxLength={64} onChange={e => { changed(); setLrn(e.target.value); }} /></label>{" "}
      <label>MRN, jei jau suteiktas <input value={mrn} maxLength={64} onChange={e => { changed(); setMrn(e.target.value); }} /></label>
    </fieldset>
    {references.map((r, i) => <fieldset key={i} disabled={disabled} style={{ margin: "8px 0" }}>
      <legend>Dokumento nuoroda {i + 1}</legend>
      <label>Paskirtis <select value={r.kind} onChange={e => patch(i, { kind: e.target.value })}>
        <option value="supporting">Pagrindžiantis dokumentas</option><option value="transport">Transporto dokumentas</option>
        <option value="additional">Papildomas dokumentas</option></select></label>{" "}
      <label>Tipas <input value={r.logical_type} placeholder="CMR, INV, Packing…" maxLength={64} onChange={e => patch(i, { logical_type: e.target.value })} /></label>{" "}
      <label>Kodas <input value={r.code} maxLength={8} onChange={e => patch(i, { code: e.target.value.toUpperCase() })} /></label>{" "}
      <label>Numeris <input value={r.number} maxLength={128} onChange={e => patch(i, { number: e.target.value })} /></label>{" "}
      <label>Data <input type="date" value={r.date} onChange={e => patch(i, { date: e.target.value })} /></label>
      <div><label>Failai (galima pasirinkti kelis) <select multiple value={r.files.map(f => String(f.document_id))}
        onChange={e => patch(i, { files: Array.from(e.target.selectedOptions, o => {
          const identity = Number(o.value); return r.files.find(f => f.document_id === identity) || { document_id: identity, pages: [] };
        }) })}>{docs.map(d => <option key={d.id} value={d.id}>{d.filename || `Dokumentas ${d.id}`}</option>)}</select></label></div>
      {r.files.map(f => <label key={f.document_id} style={{ display: "block" }}>
        {docs.find(d => d.id === f.document_id)?.filename}: puslapiai (pvz., 1,2; tuščia — visas failas){" "}
        <input value={pageInputs[`${i}-${f.document_id}`] ?? f.pages.join(",")} onChange={e => {
          const raw = e.target.value;
          if (/^\d*(,\d*)*$/.test(raw)) {
            setPageInputs(prev => ({ ...prev, [`${i}-${f.document_id}`]: raw }));
            patch(i, { files: r.files.map(x => x.document_id === f.document_id
              ? { ...x, pages: raw ? raw.split(",").map(Number) : [] } : x) });
          }
        }} />
      </label>)}
      {!r.files.length ? <label>Kodėl failo nėra? <input value={r.missing_reason} maxLength={500}
        onChange={e => patch(i, { missing_reason: e.target.value })} /></label> : null}
      <button type="button" disabled={references.length === 1} onClick={() => { changed(); setPageInputs({}); setReferences(prev => prev.filter((_, n) => n !== i)); }}>Pašalinti nuorodą iš sąrašo</button>
    </fieldset>)}
    <button disabled={disabled || references.length >= 100} onClick={() => { changed(); setReferences(prev => [...prev, blankReference()]); }}>Pridėti nuorodą</button>
    {docs.filter(d => !selected.has(d.id)).map(d => <div key={d.id} style={{ margin: "8px 0" }}>
      <label>Neįtraukti „{d.filename}“. Priežastis <input disabled={disabled} value={exclusions[d.id] || ""} maxLength={500}
        onChange={e => { changed(); setExclusions(prev => ({ ...prev, [d.id]: e.target.value })); }} /></label>
    </div>)}
    <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
      <button disabled={disabled || !version.trim()} onClick={save}>Išsaugoti sąrašą</button>
      <button disabled={disabled || dirty || !state?.fingerprint || ["stale", "blocked"].includes(state?.state)}
        onClick={() => action(() => buildDeclarationAttachments(draft.id))}>Parengti originalų archyvą</button>
      <button disabled={disabled || dirty || !state?.package_ready}
        onClick={() => action(() => downloadDeclarationAttachments(draft.id))}>Atsisiųsti originalų archyvą</button>
    </div>
    <label style={{ display: "block", marginTop: 10 }}><input type="checkbox" checked={reviewed} disabled={disabled || dirty || !state?.package_ready}
      onChange={e => setReviewed(e.target.checked)} /> Peržiūrėjau originalų archyvą ir dokumentų nuorodas</label>
    <button disabled={disabled || dirty || !reviewed || state?.state !== "prepared"}
      onClick={() => action(() => approveAttachmentPackage(draft.id, state.fingerprint))}>Patvirtinti originalų archyvą</button>
    <p>Originalų archyvo patvirtinimas nėra galutinio muitinės PDF paketo ar deklaracijos pateikimo patvirtinimas. Nieko neišsiunčiama.</p>
    {state?.issues?.length ? <p role="status">{state.issues.map(explain).join(" ")}</p> : null}
    {error ? <p role="alert" style={{ color: "#991b1b" }}>{error}</p> : null}
  </section>;
}
