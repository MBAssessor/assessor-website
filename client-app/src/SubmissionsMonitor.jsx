import React, { useEffect, useMemo, useState } from "react";
import { api, apiPost } from "./api";
import CustomsMonitor from "./CustomsMonitor";
import EmDeclarationJournal from "./EmDeclarationJournal";
import AvildaParameters from "./AvildaParameters";
import "./EmVartaiWorkspace.css";

function formatDate(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "-";
  return d.toLocaleString();
}

function formatCountdown(iso, nowMs) {
  if (!iso) return "-";
  const target = new Date(iso).getTime();
  if (Number.isNaN(target)) return "-";
  const delta = target - nowMs;
  if (delta <= 0) return "ready";
  const totalSec = Math.floor(delta / 1000);
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `${min}m ${sec}s`;
}

export default function SubmissionsMonitor() {
  const [activeView,setActiveView]=useState("journal");
  const [parametersOpen,setParametersOpen]=useState(false);
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [syncBusy, setSyncBusy] = useState(false);
  const [savedMessage, setSavedMessage] = useState("");
  const [syncErr, setSyncErr] = useState("");
  const [syncResult, setSyncResult] = useState(null);
  const [tickNow, setTickNow] = useState(Date.now());
  const [modules, setModules] = useState([]);
  const [modulesDraft, setModulesDraft] = useState({});
  const [modulesLoading, setModulesLoading] = useState(false);
  const [modulesErr, setModulesErr] = useState("");
  const [modulesSaving, setModulesSaving] = useState("");

  const [statusFilter, setStatusFilter] = useState("");
  const [hasErrorFilter, setHasErrorFilter] = useState(false);
  const [retryableFilter, setRetryableFilter] = useState(false);

  const query = useMemo(() => {
    const params = new URLSearchParams();
    params.set("limit", "100");
    if (statusFilter) params.set("status", statusFilter);
    if (hasErrorFilter) params.set("has_error", "true");
    if (retryableFilter) params.set("retryable", "true");
    return params.toString();
  }, [statusFilter, hasErrorFilter, retryableFilter]);

  async function loadRows() {
    setLoading(true);
    setErr("");
    try {
      const data = await api(`/api/v1/admin/order_submissions?${query}`);
      setRows(Array.isArray(data) ? data : []);
    } catch (e) {
      setErr(String(e?.message || e));
    } finally {
      setLoading(false);
    }
  }

  async function runSyncOnce() {
    if (syncBusy) return;
    setSyncBusy(true);
    setSyncErr("");
    setSyncResult(null);
    try {
      const out = await apiPost("/api/v1/admin/em_vartai/sync/run_once");
      setSyncResult(out);
      await loadRows();
    } catch (e) {
      setSyncErr(String(e?.message || e));
    } finally { setSyncBusy(false); }
  }

  async function loadModules() {
    setModulesLoading(true);
    setModulesErr("");
    try {
      const data = await api("/api/v1/admin/integrations/modules");
      const list = Array.isArray(data) ? data : [];
      setModules(list);
      const draft = {};
      for (const row of list) {
        draft[row.module_name] = {
          enabled: !!row.enabled,
          sync_enabled: !!row.sync_enabled,
          network_enabled: !!row.network_enabled,
          comment: row.comment || "",
        };
      }
      setModulesDraft(draft);
    } catch (e) {
      setModulesErr(String(e?.message || e));
    } finally {
      setModulesLoading(false);
    }
  }

  function updateModuleDraft(moduleName, patch) {
    setModulesDraft((prev) => {
      const before = prev[moduleName] || { enabled: false, sync_enabled: false, network_enabled: false, comment: "" };
      return { ...prev, [moduleName]: { ...before, ...patch } };
    });
  }

  async function saveModule(moduleName) {
    const patch = modulesDraft[moduleName];
    if (!patch) return;
    if (patch.network_enabled) {
      const ok = window.confirm("Įjungti šio eilės modulio tinklą? Serverio apribojimai vis tiek bus taikomi.");
      if (!ok) return;
    }
    setSavedMessage("");
    setModulesSaving(moduleName);
    setModulesErr("");
    try {
      await apiPost(`/api/v1/admin/integrations/modules/${encodeURIComponent(moduleName)}`, patch);
      await loadModules();
      setSavedMessage("Modulio nustatymai išsaugoti. Faktinį režimą žiūrėkite suvestinėje.");
    } catch (e) {
      setModulesErr(String(e?.message || e));
    } finally {
      setModulesSaving("");
    }
  }

  useEffect(() => {
    loadRows();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query]);

  useEffect(() => { loadModules(); }, []);

  useEffect(() => {
    const t = setInterval(() => setTickNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  return (
    <section className="em-workspace em-avilda-workspace" data-em-view={activeView} aria-label="EM-Vartai darbo langas">
      {parametersOpen&&<AvildaParameters onClose={()=>setParametersOpen(false)} onDiagnose={()=>{setParametersOpen(false);setActiveView('connection');}}/>}
      <header className="em-window-title"><h2>EM-Vartai</h2><span>Muitinės pranešimai ir ryšys</span></header>
      <div className="em-layout"><nav className="em-sidebar" aria-label="EM-Vartai skiltys">
        {[["journal","Deklaracijų žurnalas"],["queue","Siuntimų eilė"],["connection","Ryšys ir sertifikatas"]].map(([id,label])=><button type="button" key={id} className="em-nav-button" aria-current={activeView===id?'page':undefined} onClick={()=>setActiveView(id)}>{label}</button>)}
      </nav><div className="em-content">
      <div hidden={activeView!=="journal"}><EmDeclarationJournal onQueue={()=>setActiveView('queue')} onConnection={()=>setParametersOpen(true)}/></div>
      <section hidden={activeView!=="connection"} aria-label="Esamas ryšio skydelis"><CustomsMonitor revision={JSON.stringify(syncResult) + JSON.stringify(modules)} /></section>
      <section hidden={activeView!=="queue"} aria-label="Esama užsakymų siuntimų eilė">
      <h3>Siuntimų eilė</h3>
      <p>Transporto įrašo būsena pati savaime nepatvirtina muitinės priėmimo. Deklaracijų ir jų konkrečių atsakymų žurnalas — atskiroje skiltyje.</p>

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 12, alignItems: "center" }}>
        <label>
          Būsena{" "}
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">Visos</option>
            <option value="queued">Laukia eilėje</option>
            <option value="sending">Siunčiama</option>
            <option value="submitted">Pateikta</option>
            <option value="awaiting_response">Laukiama muitinės atsakymo</option>
            <option value="accepted">Transporto įrašas: accepted</option>
            <option value="rejected">Transporto įrašas: rejected</option>
            <option value="failed">Nepavyko</option>
          </select>
        </label>
        <label>
          <input type="checkbox" checked={hasErrorFilter} onChange={(e) => setHasErrorFilter(e.target.checked)} /> Tik su klaidomis
        </label>
        <label>
          <input
            type="checkbox"
            checked={retryableFilter}
            onChange={(e) => setRetryableFilter(e.target.checked)}
          />{" "}
          Galima kartoti
        </label>
        <button onClick={loadRows} disabled={loading}>
          Atnaujinti eilę
        </button>
        <button disabled={syncBusy} onClick={runSyncOnce}>{syncBusy ? "Tikrinama…" : "Tikrinti siuntimų eilę vieną kartą"}</button>
      </div>

      {syncResult ? (
        <div style={{ marginBottom: 10, color: "#93c5fd" }}>
          {syncResult.mode === "disabled" ? "Eilės tikrinimas išjungtas serverio nustatymuose." : `Eilės tikrinimo režimas: ${syncResult.mode}.`} Apdorota įrašų: {syncResult.processed_count}.
        </div>
      ) : null}
      {syncErr ? <div style={{ marginBottom: 10, color: "#fca5a5" }}>{syncErr}</div> : null}
      {err ? <div style={{ marginBottom: 10, color: "#fca5a5" }}>{err}</div> : null}
      {savedMessage && <p role="status">{savedMessage}</p>}
      {modulesErr ? <div style={{ marginBottom: 10, color: "#fca5a5" }}>{modulesErr}</div> : null}

      <div style={{ border: "1px solid #334155", padding: 12, marginBottom: 16 }}>
        <h3 id="integration-settings" style={{ marginTop: 0 }}>Eilės modulio nustatymai</h3>
        <p>Šie jungikliai bendri visai sistemai. Pakeitimus įrašo „Išsaugoti“. Faktinį režimą papildomai riboja aukščiau parodyti serverio nustatymai.</p>
        {modulesLoading ? <div>Įkeliami modulio nustatymai…</div> : null}
        {!modulesLoading && modules.length === 0 ? <div>Integracijos modulių nėra.</div> : null}
        {!modulesLoading && modules.length > 0 ? (
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <thead>
                <tr>
                  <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Modulis</th>
                  <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Įjungtas</th>
                  <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Eilės tikrinimas</th>
                  <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Tinklas</th>
                  <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Atnaujinta</th>
                  <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Kas atnaujino</th>
                  <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Veiksmas</th>
                </tr>
              </thead>
              <tbody>
                {modules.map((m) => {
                  const draft = modulesDraft[m.module_name] || {
                    enabled: !!m.enabled,
                    sync_enabled: !!m.sync_enabled,
                    network_enabled: !!m.network_enabled,
                    comment: m.comment || "",
                  };
                  const disabledChildren = !draft.enabled;
                  return (
                    <tr key={m.module_name}>
                      <td style={{ borderBottom: "1px solid #1f2937" }}>{m.module_name}</td>
                      <td style={{ borderBottom: "1px solid #1f2937" }}>
                        <input
                          type="checkbox"
                          checked={!!draft.enabled}
                          onChange={(e) =>
                            updateModuleDraft(m.module_name, {
                              enabled: e.target.checked,
                              sync_enabled: e.target.checked ? draft.sync_enabled : false,
                              network_enabled: e.target.checked ? draft.network_enabled : false,
                            })
                          }
                        />
                      </td>
                      <td style={{ borderBottom: "1px solid #1f2937" }}>
                        <input
                          type="checkbox"
                          checked={!!draft.sync_enabled}
                          disabled={disabledChildren}
                          onChange={(e) => updateModuleDraft(m.module_name, { sync_enabled: e.target.checked })}
                        />
                      </td>
                      <td style={{ borderBottom: "1px solid #1f2937" }}>
                        <input
                          type="checkbox"
                          checked={!!draft.network_enabled}
                          disabled={disabledChildren}
                          onChange={(e) => updateModuleDraft(m.module_name, { network_enabled: e.target.checked })}
                        />
                      </td>
                      <td style={{ borderBottom: "1px solid #1f2937" }}>{formatDate(m.updated_at)}</td>
                      <td style={{ borderBottom: "1px solid #1f2937" }}>{m.updated_by || "-"}</td>
                      <td style={{ borderBottom: "1px solid #1f2937" }}>
                        <button onClick={() => saveModule(m.module_name)} disabled={modulesSaving === m.module_name}>
                          {modulesSaving === m.module_name ? "Saugoma…" : "Išsaugoti"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>

      {loading ? <div>Įkeliama…</div> : null}
      {!loading && rows.length === 0 ? <div>Siuntimų eilė tuščia. Prisijungimo ir pranešimų gavimo patikros rodomos aukščiau.</div> : null}

      {!loading && rows.length > 0 ? (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>ID</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Šaltinis</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Būsena</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Kartojimai</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Kitas bandymas</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Liko</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Klaidos kodas</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Paaiškinimas</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Atnaujinta</th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #334155" }}>Paskutinis bandymas</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{r.id}</td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{r.record_submission_id != null ? <span>Archyvo deklaracija {r.record_id ?? "—"} · pateikimas {r.record_submission_id}</span> : <a href={`/client/orders/${r.order_id}`}>{r.order_id}</a>}</td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{r.submission_status === "awaiting_response" ? "Laukiama muitinės atsakymo" : r.submission_status}</td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>
                    {r.retry_count}/{r.max_retries}
                  </td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{formatDate(r.next_retry_at)}</td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{formatCountdown(r.next_retry_at, tickNow)}</td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>
                    {r.last_error_code || "-"} {r.last_error_retryable ? "(retryable)" : ""}
                  </td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{r.last_error_user_message || "-"}</td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{formatDate(r.updated_at)}</td>
                  <td style={{ borderBottom: "1px solid #1f2937" }}>{formatDate(r.last_attempt_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      </section></div></div>
    </section>
  );
}
