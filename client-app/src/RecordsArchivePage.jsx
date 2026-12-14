import RecordOriginalTest from './RecordOriginalTest';
import {useLocation,useNavigate,useParams} from 'react-router-dom';
import {useWorkWindow,useWorkWindowGuard} from './WorkWindowContext';
import './DeclarationWorkspace.css';
import './ArchiveGrid.css';
import {archives, archiveLabel} from './ArchiveSections';
import TemplateVersionView from './TemplateVersionView';
import TemplateHistory from './TemplateHistory';
import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, apiGet, apiPost } from "./api";
import { useAuth } from "./auth";
import NewRecordForm from "./NewRecordForm";
import DeclarationXmlPreview, { DeclarationCard } from "./DeclarationCard";

function toErrorMessage(err) {
  const msg = String(err?.message || err || "");
  if (msg.startsWith("401")) return "Prisijunkite iš naujo";
  if (msg.startsWith("403")) return "Prieiga nesuteikta";
  if (msg.startsWith("404")) return "Prieiga nesuteikta";
  return msg || "Nežinoma klaida";
}

function fmtDateTime(v) {
  if (!v) return "-";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return String(v);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function submissionBadge(status) {
  const value = String(status || "").toLowerCase();
  if (!value) return { label: "none", bg: "#1f2937", fg: "#cbd5e1" };
  if (value === "accepted") return { label: "accepted", bg: "#14532d", fg: "#bbf7d0" };
  if (value === "awaiting_response") return { label: "Laukiama muitinės atsakymo", bg: "#1e3a8a", fg: "#bfdbfe" };
  if (value === "armed") return { label: "armed", bg: "#1e3a8a", fg: "#bfdbfe" };
  if (value === "failed") return { label: "failed", bg: "#7f1d1d", fg: "#fecaca" };
  return { label: value, bg: "#374151", fg: "#e5e7eb" };
}

function buildQuery(filters) {
  const p = new URLSearchParams();
  const entries = [
    ["record_type", filters.record_type],
    ["status", filters.status],
    ["is_archived", filters.is_archived],
    ["dataset_status", filters.dataset_status],
    ["submission_status", filters.submission_status],
    ["q", filters.q],
    ["date_from", filters.date_from],
    ["date_to", filters.date_to],
    ["limit", String(filters.limit || 50)],
    ["offset", String(filters.offset || 0)],
  ];
  entries.forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== "") p.set(k, String(v));
  });
  const q = p.toString();
  return q ? `?${q}` : "";
}

function RecordDetailDrawer({
  record,
  onClose,
  refreshList,
  onArchived,
  onCreated,
}) {
  const workspace = useWorkWindow();
  const drawerRoot = useRef(null);
  const { me } = useAuth();
  const isAdminOrManager = me && (me.role_name === "admin" || me.role_name === "manager");
  const [activeTab, setActiveTab] = useState("summary");
  const [detail, setDetail] = useState(null);
  const [messages, setMessages] = useState([]);
  const [history, setHistory] = useState([]);
  const [submissions, setSubmissions] = useState([]);
  const [reservations, setReservations] = useState([]);
  const [guarantees, setGuarantees] = useState([]);
  const [reserveAmount, setReserveAmount] = useState("");
  const [stockBalances, setStockBalances] = useState([]);
  const [stockLedger, setStockLedger] = useState([]);
  const [stockSubtab, setStockSubtab] = useState("ops");
  const [dashboardFilters, setDashboardFilters] = useState({
    location_type: "",
    location_ref: "",
    commodity_code: "",
    limit: 50,
    offset: 0,
  });
  const [dashboardRows, setDashboardRows] = useState([]);
  const [overdueDays, setOverdueDays] = useState(90);
  const [overdueRows, setOverdueRows] = useState([]);
  const [stockEventForm, setStockEventForm] = useState({
    event_type: "in",
    location_type: "warehouse",
    location_ref: "",
    line_no: "",
    qty_delta: "",
    uom: "kg",
    note: "",
  });
  const [selectedDatasetId, setSelectedDatasetId] = useState(null);
  const [xmlPreview, setXmlPreview] = useState("");
  const [diffFromId, setDiffFromId] = useState("");
  const [diffToId, setDiffToId] = useState("");
  const [diffRows, setDiffRows] = useState([]);
  const [submissionMode, setSubmissionMode] = useState("mock");
  const [selectedSubmissionId, setSelectedSubmissionId] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [mutating, setMutating] = useState(false);
  useWorkWindowGuard({busy: mutating, label: 'Deklaracijos veiksmas'});
  function closeDetail() {
    if (workspace.id && workspace.closeWindow) { workspace.closeWindow(); return; }
    if (mutating) return;
    if (!drawerRoot.current?.querySelector('.customs-form[data-dirty="true"]') || window.confirm('Yra neišsaugotų pakeitimų. Grįžti į archyvą jų neišsaugojus?')) onClose();
  }

  async function loadAll() {
    if (!record?.id) return;
    setErr("");
    try {
      const results = await Promise.allSettled([
        apiGet(`/api/records/${record.id}`),
        apiGet(`/api/records/${record.id}/messages`),
        apiGet(`/api/records/${record.id}/dataset`),
        apiGet(`/api/records/${record.id}/submissions`),
        apiGet(`/api/records/${record.id}/guarantee_reservations`),
        apiGet(`/api/guarantees?client_id=${record.client_id}`),
        apiGet(`/api/stock/balances?record_id=${record.id}&limit=200`),
        apiGet(`/api/stock/ledger?record_id=${record.id}&limit=200`),
        apiGet(`/api/stock/temporary_storage/overdue?days=${overdueDays}&limit=200`),
        apiGet(`/api/stock/balances?limit=${dashboardFilters.limit}&offset=${dashboardFilters.offset}`),
      ]);
      const [d, m, h, subs, gr, gl, sb, sl, so, sdb] = results.map(r => r.status === "fulfilled" ? r.value : null);
      if (!d) throw new Error("Nepavyko gauti deklaracijos kortelės. " + toErrorMessage(results[0].reason));
      if (results.some(r => r.status === "rejected")) setErr("Dalis papildomų duomenų nepasiekiama. Pabandykite atnaujinti kortelę.");
      setDetail(d);
      setMessages(Array.isArray(m) ? m : []);
      setHistory(Array.isArray(h) ? h : []);
      setSubmissions(Array.isArray(subs) ? subs : []);
      setReservations(Array.isArray(gr) ? gr : []);
      setGuarantees(Array.isArray(gl) ? gl : []);
      setStockBalances(Array.isArray(sb) ? sb : []);
      setStockLedger(Array.isArray(sl) ? sl : []);
      setOverdueRows(Array.isArray(so) ? so.filter((item) => Number(item?.record_id) === Number(record.id)) : []);
      setDashboardRows(Array.isArray(sdb) ? sdb : []);
      if (Array.isArray(h) && h.length > 0) {
        setSelectedDatasetId((prev) => prev ?? h[0].id);
        setDiffFromId((prev) => prev || String((h[1]||h[0]).id));
        setDiffToId((prev) => prev || String(h[0].id));
      }
      if (Array.isArray(subs) && subs.length > 0) {
        setSelectedSubmissionId((prev) => prev || String(subs[0].id));
      }
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  useEffect(() => {
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [record?.id, record?.is_archived, record?.archived_at]);

  async function runArchive() {
    if (!record?.id || !isAdminOrManager || record?.is_archived) return;
    if (!window.confirm(`Archive record #${record.id}?`)) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      const out = await apiPost(`/api/admin/records/${record.id}/archive`);
      if (typeof onArchived === "function") onArchived(out);
      await refreshList();
      await loadAll();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function runValidate() {
    if (!record?.id || !selectedDatasetId) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      await apiPost(`/api/records/${record.id}/dataset/${selectedDatasetId}/validate`);
      await loadAll();
      await refreshList();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function runFreeze() {
    if (!record?.id || !selectedDatasetId) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      await apiPost(`/api/records/${record.id}/dataset/${selectedDatasetId}/freeze`);
      await loadAll();
      await refreshList();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function runXmlPreview() {
    if (!record?.id || !selectedDatasetId) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      const out = await apiPost(`/api/records/${record.id}/dataset/${selectedDatasetId}/xml_preview`);
      setXmlPreview(String(out?.xml_text || ""));
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function runDiff() {
    if (!record?.id || !diffFromId || !diffToId) return;
    setBusy(true);
    setErr("");
    try {
      const out = await apiGet(`/api/records/${record.id}/dataset/diff?from_id=${diffFromId}&to_id=${diffToId}`);
      setDiffRows(Array.isArray(out?.changed_paths) ? out.changed_paths : []);
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function runReserve() {
    if (!record?.id || !selectedDatasetId) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      const payload = {};
      const parsed = Number(reserveAmount);
      if (!Number.isNaN(parsed) && parsed > 0) payload.amount = parsed;
      await apiPost(`/api/records/${record.id}/dataset/${selectedDatasetId}/reserve_guarantee`, payload);
      setReserveAmount("");
      await loadAll();
      await refreshList();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function runRelease() {
    if (!record?.id) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      await apiPost(`/api/records/${record.id}/release_guarantee`);
      await loadAll();
      await refreshList();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function runArmSubmission() {
    if (!record?.id || !selectedDatasetId) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      const out = await apiPost(
        `/api/records/${record.id}/dataset/${selectedDatasetId}/arm_submission`,
        { submit_mode: submissionMode }
      );
      if (out?.id) setSelectedSubmissionId(String(out.id));
      await loadAll();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function runSubmitSubmission() {
    if (!record?.id || !selectedSubmissionId) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      await apiPost(`/api/records/${record.id}/submission/${selectedSubmissionId}/submit`);
      await loadAll();
      await refreshList();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  const outstandingAmount = useMemo(
    () =>
      (reservations || []).reduce((acc, item) => {
        const amount = Number(item?.amount || 0);
        if (item?.action === "reserve") return acc + amount;
        if (item?.action === "release") return acc - amount;
        return acc;
      }, 0),
    [reservations]
  );

  async function runCreateStockEvent() {
    if (!record?.id) return;
    setMutating(true); setBusy(true);
    setErr("");
    try {
      const payload = {
        event_type: stockEventForm.event_type,
        location_type: stockEventForm.location_type,
        location_ref: stockEventForm.location_ref || undefined,
        line_no: stockEventForm.line_no ? Number(stockEventForm.line_no) : undefined,
        qty_delta: Number(stockEventForm.qty_delta),
        uom: stockEventForm.uom || undefined,
        note: stockEventForm.note || undefined,
      };
      await apiPost(`/api/records/${record.id}/stock_events`, payload);
      setStockEventForm((prev) => ({ ...prev, qty_delta: "", note: "" }));
      await loadAll();
    } catch (e) {
      setErr(toErrorMessage(e));
    } finally {
      setMutating(false); setBusy(false);
    }
  }

  async function loadOverdue() {
    if (!record?.id) return;
    setErr("");
    try {
      const out = await apiGet(`/api/stock/temporary_storage/overdue?days=${overdueDays}&limit=200`);
      setOverdueRows(Array.isArray(out) ? out.filter((item) => Number(item?.record_id) === Number(record.id)) : []);
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  function dashboardQuery() {
    const p = new URLSearchParams();
    if (dashboardFilters.location_type) p.set("location_type", dashboardFilters.location_type);
    if (dashboardFilters.location_ref) p.set("location_ref", dashboardFilters.location_ref);
    if (dashboardFilters.commodity_code) p.set("commodity_code", dashboardFilters.commodity_code);
    p.set("limit", String(dashboardFilters.limit || 50));
    p.set("offset", String(dashboardFilters.offset || 0));
    return p.toString() ? `?${p.toString()}` : "";
  }

  async function loadDashboardRows() {
    setErr("");
    try {
      const out = await apiGet(`/api/stock/balances${dashboardQuery()}`);
      setDashboardRows(Array.isArray(out) ? out : []);
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  function exportDashboardCsv() {
    const query = dashboardQuery();
    window.open(`/api/stock/balances.csv${query}`, "_blank");
  }

  async function goDashboardPrev() {
    const nextOffset = Math.max(0, Number(dashboardFilters.offset || 0) - Number(dashboardFilters.limit || 50));
    setDashboardFilters((prev) => ({ ...prev, offset: nextOffset }));
    setErr("");
    try {
      const p = new URLSearchParams();
      if (dashboardFilters.location_type) p.set("location_type", dashboardFilters.location_type);
      if (dashboardFilters.location_ref) p.set("location_ref", dashboardFilters.location_ref);
      if (dashboardFilters.commodity_code) p.set("commodity_code", dashboardFilters.commodity_code);
      p.set("limit", String(dashboardFilters.limit || 50));
      p.set("offset", String(nextOffset));
      const out = await apiGet(`/api/stock/balances?${p.toString()}`);
      setDashboardRows(Array.isArray(out) ? out : []);
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  async function goDashboardNext() {
    const nextOffset = Number(dashboardFilters.offset || 0) + Number(dashboardFilters.limit || 50);
    setDashboardFilters((prev) => ({ ...prev, offset: nextOffset }));
    setErr("");
    try {
      const p = new URLSearchParams();
      if (dashboardFilters.location_type) p.set("location_type", dashboardFilters.location_type);
      if (dashboardFilters.location_ref) p.set("location_ref", dashboardFilters.location_ref);
      if (dashboardFilters.commodity_code) p.set("commodity_code", dashboardFilters.commodity_code);
      p.set("limit", String(dashboardFilters.limit || 50));
      p.set("offset", String(nextOffset));
      const out = await apiGet(`/api/stock/balances?${p.toString()}`);
      setDashboardRows(Array.isArray(out) ? out : []);
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  return (
    <div ref={drawerRoot} className="declaration-workspace">
      <div className="declaration-workspace-content">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <h2 style={{ margin: 0 }}>Deklaracija · {record?.lrn || `Nr. ${record?.id}`}</h2>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {isAdminOrManager && !record?.is_archived ? (
              <button onClick={runArchive} disabled={busy} style={{ padding: "8px 12px" }}>
                {busy ? "Archyvuojama…" : "Archyvuoti"}
              </button>
            ) : null}
            <button onClick={loadAll} disabled={busy}>Atnaujinti kortelę</button>
            <button onClick={closeDetail} disabled={mutating} style={{ padding: "8px 12px" }}>Grįžti į archyvą</button>
          </div>
        </div>
        {err ? <div style={{ color: "#fecaca", marginBottom: 10 }}>{err}</div> : null}
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
          <button onClick={() => setActiveTab("summary")} disabled={activeTab === "summary"}>Blankas ir duomenys</button>
          <button onClick={() => setActiveTab("dataset")} disabled={activeTab === "dataset"}>Duomenų versijos</button>
          <button onClick={() => setActiveTab("submission")} disabled={activeTab === "submission"}>Pateikimai</button>
          <button onClick={() => setActiveTab("guarantee")} disabled={activeTab === "guarantee"}>Garantijos</button>
          <button onClick={() => setActiveTab("stock")} disabled={activeTab === "stock"}>Prekių apskaita</button>
          <button onClick={() => setActiveTab("documents")} disabled={activeTab === "documents"}>Dokumentai</button>
          <button onClick={() => setActiveTab("messages")} disabled={activeTab === "messages"}>Pranešimai</button>
        </div>

        {activeTab === "summary" && (detail ? <DeclarationCard data={detail} onCreated={onCreated} onSaved={async()=>{await loadAll();await refreshList();}}/> : <p role="status">Įkeliama kortelė…</p>)}
        {activeTab === "dataset" ? (
        <div style={{ border: "1px solid #334155", borderRadius: 8, padding: 12, marginBottom: 12 }}>
          <TemplateHistory recordId={record.id} revision={history[0]?.id}/>
          <h3 style={{ marginTop: 0 }}>Duomenų versijos</h3>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
            <select aria-label="Pasirinkta duomenų versija" value={selectedDatasetId || ""} onChange={(e) => {setSelectedDatasetId(e.target.value ? Number(e.target.value) : null);setXmlPreview("");}}>
              <option value="">Pasirinkite versiją</option>
              {history.map((h) => (
                <option key={h.id} value={h.id}>{`v${h.version_no} (${h.status})`}</option>
              ))}
            </select>
            <button disabled={!selectedDatasetId || busy} onClick={runValidate}>Patikrinti duomenis</button>
            <button disabled={!selectedDatasetId || busy} onClick={runFreeze}>Užrakinti versiją</button>
            <button disabled={!selectedDatasetId || busy} onClick={runXmlPreview}>XML peržiūra</button>
          </div>

          <TemplateVersionView record={detail||record} datasetId={selectedDatasetId} latestId={history[0]?.id} canCopy={isAdminOrManager} onCreated={onCreated}/>

          <div style={{ marginBottom: 10 }}>
            <div style={{ fontWeight: 700, marginBottom: 6 }}>Versijų sąrašas</div>
            <table width="100%" cellPadding="6">
              <thead>
                <tr style={{ textAlign: "left" }}>
                  <th>Versija</th>
                  <th>Būsena</th>
                  <th>Sukurta</th>
                  <th>Naudotojo ID</th>
                </tr>
              </thead>
              <tbody>
                {history.map((h) => (
                  <tr key={h.id}>
                    <td><button onClick={()=>{setSelectedDatasetId(h.id);setXmlPreview("");}}>Atverti {h.version_no} versiją</button></td>
                    <td>{h.status}</td>
                    <td>{fmtDateTime(h.created_at)}</td>
                    <td>{h.created_by_user_id ?? "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ marginBottom: 10 }}>
            <div style={{ fontWeight: 700, marginBottom: 6 }}>Techninis versijų palyginimas</div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
              <select value={diffFromId} onChange={(e) => setDiffFromId(e.target.value)}>
                <option value="">Ankstesnė versija</option>
                {history.map((h) => <option key={`f-${h.id}`} value={h.id}>{`v${h.version_no}`}</option>)}
              </select>
              <select value={diffToId} onChange={(e) => setDiffToId(e.target.value)}>
                <option value="">Naujesnė versija</option>
                {history.map((h) => <option key={`t-${h.id}`} value={h.id}>{`v${h.version_no}`}</option>)}
              </select>
              <button disabled={!diffFromId || !diffToId || busy} onClick={runDiff}>Palyginti versijas</button>
            </div>
            <div style={{ maxHeight: 220, overflow: "auto", border: "1px solid #334155", borderRadius: 6 }}>
              <table width="100%" cellPadding="6">
                <thead>
                  <tr style={{ textAlign: "left" }}>
                    <th>Lauko kelias</th>
                    <th>Ankstesnė versija</th>
                    <th>Naujesnė versija</th>
                  </tr>
                </thead>
                <tbody>
                  {diffRows.map((r, i) => (
                    <tr key={`${r.path}-${i}`}>
                      <td>{r.path}</td>
                      <td>{JSON.stringify(r.from)}</td>
                      <td>{JSON.stringify(r.to)}</td>
                    </tr>
                  ))}
                  {diffRows.length === 0 ? <tr><td colSpan={3}>Pakeitimų nėra arba palyginimas dar nepaleistas</td></tr> : null}
                </tbody>
              </table>
            </div>
          </div>

          {xmlPreview ? (
            <details>
              <summary>XML peržiūra</summary>
              <pre style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", border: "1px solid #334155", borderRadius: 6, padding: 8 }}>
                {xmlPreview}
              </pre>
            </details>
          ) : null}
        </div>
        ) : null}

        {activeTab === "submission" ? (
        <div style={{ border: "1px solid #334155", borderRadius: 8, padding: 12, marginBottom: 12 }}>
          <h3 style={{ marginTop: 0 }}>Pateikimas muitinei</h3>
          {record.record_type === 'EX' ? <RecordOriginalTest record={record} datasetId={selectedDatasetId} versions={history} onDatasetChange={setSelectedDatasetId}/> : (
<div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
            <select value={selectedDatasetId || ""} onChange={(e) => setSelectedDatasetId(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Pasirinkite versiją</option>
              {history.map((h) => (
                <option key={`sub-ds-${h.id}`} value={h.id}>{`v${h.version_no} (${h.status})`}</option>
              ))}
            </select>
            <select value={submissionMode} onChange={(e) => setSubmissionMode(e.target.value)}>
              <option value="mock">mock</option>
              <option value="real">real</option>
            </select>
            <button disabled={!selectedDatasetId || busy} onClick={runArmSubmission}>Arm</button>
            <select value={selectedSubmissionId} onChange={(e) => setSelectedSubmissionId(e.target.value)} disabled={submissions.length === 0}>
              <option value="">Select submission</option>
              {submissions.map((s) => (
                <option key={`sub-${s.id}`} value={s.id}>{`#${s.id} ds:${s.dataset_id} ${s.submit_mode} ${s.status}`}</option>
              ))}
            </select>
            <button disabled={!selectedSubmissionId || busy} onClick={runSubmitSubmission}>Submit</button>
          </div>
)}
          <table width="100%" cellPadding="6">
            <thead>
              <tr style={{ textAlign: "left" }}>
                <th>ID</th>
                <th>Duomenų versija</th>
                <th>Mode</th>
                <th>Būsena</th>
                <th>Error code</th>
                <th>Updated</th>
              </tr>
            </thead>
            <tbody>
              {submissions.map((s) => (
                <tr key={s.id}>
                  <td>{s.id}</td>
                  <td>{s.dataset_id}</td>
                  <td>{s.submit_mode}</td>
                  <td>{s.status}</td>
                  <td>{s.error_code || "-"}</td>
                  <td>{fmtDateTime(s.updated_at)}</td>
                </tr>
              ))}
              {submissions.length === 0 ? <tr><td colSpan={6}>No submissions</td></tr> : null}
            </tbody>
          </table>
        </div>
        ) : null}

        {activeTab === "guarantee" ? (
        <div style={{ border: "1px solid #334155", borderRadius: 8, padding: 12, marginBottom: 12 }}>
          <h3 style={{ marginTop: 0 }}>Garantijos</h3>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 8, marginBottom: 10 }}>
            <div style={{ border: "1px solid #334155", borderRadius: 6, padding: 8 }}>
              <div style={{ opacity: 0.8, marginBottom: 4 }}>Outstanding (record)</div>
              <div style={{ fontWeight: 700 }}>{outstandingAmount.toFixed(2)} EUR</div>
            </div>
            {(guarantees || []).map((g) => (
              <div key={g.id} style={{ border: "1px solid #334155", borderRadius: 6, padding: 8 }}>
                <div style={{ fontWeight: 700 }}>{g.guarantee_no}</div>
                <div>Total: {Number(g.amount_total || 0).toFixed(2)} {g.currency}</div>
                <div>Reserved: {Number(g.amount_reserved || 0).toFixed(2)} {g.currency}</div>
                <div>Available: {Number(g.amount_available || 0).toFixed(2)} {g.currency}</div>
              </div>
            ))}
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
            <input
              type="number"
              min="0"
              step="0.01"
              placeholder="Reserve amount (optional)"
              value={reserveAmount}
              onChange={(e) => setReserveAmount(e.target.value)}
              style={{ maxWidth: 220 }}
            />
            <button disabled={!selectedDatasetId || busy} onClick={runReserve}>Reserve</button>
            <button disabled={busy} onClick={runRelease}>Release</button>
          </div>
          <table width="100%" cellPadding="6">
            <thead>
              <tr style={{ textAlign: "left" }}>
                <th>Sukurta</th>
                <th>Action</th>
                <th>Garantijos</th>
                <th>Amount</th>
                <th>Reference</th>
              </tr>
            </thead>
            <tbody>
              {reservations.map((r) => (
                <tr key={r.id}>
                  <td>{fmtDateTime(r.created_at)}</td>
                  <td>{r.action}</td>
                  <td>{r.guarantee_no}</td>
                  <td>{Number(r.amount || 0).toFixed(2)} {r.currency || "EUR"}</td>
                  <td>{r.reference_no || "-"}</td>
                </tr>
              ))}
              {reservations.length === 0 ? <tr><td colSpan={5}>No guarantee reservations</td></tr> : null}
            </tbody>
          </table>
        </div>
        ) : null}

        {activeTab === "stock" ? (
        <div style={{ border: "1px solid #334155", borderRadius: 8, padding: 12, marginBottom: 12 }}>
          <h3 style={{ marginTop: 0 }}>Prekių apskaita</h3>
          <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
            <button onClick={() => setStockSubtab("ops")} disabled={stockSubtab === "ops"}>Operacijos</button>
            <button onClick={() => setStockSubtab("dashboard")} disabled={stockSubtab === "dashboard"}>Suvestinė</button>
          </div>
          {stockSubtab === "ops" ? (
          <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 8, marginBottom: 10 }}>
            <select value={stockEventForm.event_type} onChange={(e) => setStockEventForm({ ...stockEventForm, event_type: e.target.value })}>
              <option value="in">in</option>
              <option value="out">out</option>
              <option value="adjust">adjust</option>
            </select>
            <select value={stockEventForm.location_type} onChange={(e) => setStockEventForm({ ...stockEventForm, location_type: e.target.value })}>
              <option value="warehouse">warehouse</option>
              <option value="temporary_storage">temporary_storage</option>
              <option value="transit">transit</option>
              <option value="released">released</option>
            </select>
            <input placeholder="Location ref" value={stockEventForm.location_ref} onChange={(e) => setStockEventForm({ ...stockEventForm, location_ref: e.target.value })} />
            <input placeholder="Line no" type="number" min="1" value={stockEventForm.line_no} onChange={(e) => setStockEventForm({ ...stockEventForm, line_no: e.target.value })} />
            <input placeholder="Qty delta" type="number" step="0.001" value={stockEventForm.qty_delta} onChange={(e) => setStockEventForm({ ...stockEventForm, qty_delta: e.target.value })} />
            <input placeholder="UOM" value={stockEventForm.uom} onChange={(e) => setStockEventForm({ ...stockEventForm, uom: e.target.value })} />
            <input placeholder="Note" value={stockEventForm.note} onChange={(e) => setStockEventForm({ ...stockEventForm, note: e.target.value })} />
            <button disabled={busy || !stockEventForm.qty_delta} onClick={runCreateStockEvent}>Add stock event</button>
          </div>

          <div style={{ marginBottom: 10 }}>
            <div style={{ fontWeight: 700, marginBottom: 6 }}>Balances</div>
            <table width="100%" cellPadding="6">
              <thead>
                <tr style={{ textAlign: "left" }}>
                  <th>Location</th>
                  <th>Ref</th>
                  <th>Commodity</th>
                  <th>Qty balance</th>
                </tr>
              </thead>
              <tbody>
                {stockBalances.map((b, idx) => (
                  <tr key={`${b.location_type}-${b.location_ref || ""}-${b.commodity_code || ""}-${idx}`}>
                    <td>{b.location_type}</td>
                    <td>{b.location_ref || "-"}</td>
                    <td>{b.commodity_code || "-"}</td>
                    <td>{Number(b.qty_balance || 0).toFixed(3)}</td>
                  </tr>
                ))}
                {stockBalances.length === 0 ? <tr><td colSpan={4}>No balances</td></tr> : null}
              </tbody>
            </table>
          </div>

          <div>
            <div style={{ fontWeight: 700, marginBottom: 6 }}>Ledger history</div>
            <table width="100%" cellPadding="6">
              <thead>
                <tr style={{ textAlign: "left" }}>
                  <th>Event at</th>
                  <th>Tipas</th>
                  <th>Location</th>
                  <th>Commodity</th>
                  <th>Qty</th>
                  <th>Balance after</th>
                </tr>
              </thead>
              <tbody>
                {stockLedger.map((row) => (
                  <tr key={row.id}>
                    <td>{fmtDateTime(row.event_at)}</td>
                    <td>{row.event_type}</td>
                    <td>{row.location_type}{row.location_ref ? ` (${row.location_ref})` : ""}</td>
                    <td>{row.commodity_code || "-"}</td>
                    <td>{Number(row.qty_delta || 0).toFixed(3)} {row.uom || ""}</td>
                    <td>{row.balance_after != null ? Number(row.balance_after).toFixed(3) : "-"}</td>
                  </tr>
                ))}
                {stockLedger.length === 0 ? <tr><td colSpan={6}>No stock ledger entries</td></tr> : null}
              </tbody>
            </table>
          </div>

          <div style={{ marginTop: 12 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 6 }}>
              <div style={{ fontWeight: 700 }}>Overdue (Temporary Storage)</div>
              <input
                type="number"
                min="1"
                value={overdueDays}
                onChange={(e) => setOverdueDays(Number(e.target.value || 90))}
                style={{ width: 90 }}
              />
              <button onClick={loadOverdue}>Refresh overdue</button>
            </div>
            <table width="100%" cellPadding="6">
              <thead>
                <tr style={{ textAlign: "left" }}>
                  <th>Goods unit</th>
                  <th>Commodity</th>
                  <th>Location ref</th>
                  <th>First seen</th>
                  <th>Age (days)</th>
                  <th>Balance qty</th>
                </tr>
              </thead>
              <tbody>
                {overdueRows.map((row) => (
                  <tr key={`${row.goods_unit_id}-${row.location_ref || ""}`}>
                    <td>{row.goods_unit_id}</td>
                    <td>{row.commodity_code || "-"}</td>
                    <td>{row.location_ref || "-"}</td>
                    <td>{fmtDateTime(row.first_seen_at)}</td>
                    <td>{row.age_days}</td>
                    <td>{Number(row.balance_qty || 0).toFixed(3)}</td>
                  </tr>
                ))}
                {overdueRows.length === 0 ? <tr><td colSpan={6}>No overdue temporary storage items</td></tr> : null}
              </tbody>
            </table>
          </div>
          </>
          ) : null}

          {stockSubtab === "dashboard" ? (
          <div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8, marginBottom: 10 }}>
              <select value={dashboardFilters.location_type} onChange={(e) => setDashboardFilters({ ...dashboardFilters, location_type: e.target.value, offset: 0 })}>
                <option value="">All location types</option>
                <option value="warehouse">warehouse</option>
                <option value="temporary_storage">temporary_storage</option>
                <option value="transit">transit</option>
                <option value="released">released</option>
              </select>
              <input
                placeholder="Location ref"
                value={dashboardFilters.location_ref}
                onChange={(e) => setDashboardFilters({ ...dashboardFilters, location_ref: e.target.value, offset: 0 })}
              />
              <input
                placeholder="Commodity code"
                value={dashboardFilters.commodity_code}
                onChange={(e) => setDashboardFilters({ ...dashboardFilters, commodity_code: e.target.value, offset: 0 })}
              />
              <input
                type="number"
                min="1"
                max="500"
                value={dashboardFilters.limit}
                onChange={(e) => setDashboardFilters({ ...dashboardFilters, limit: Number(e.target.value || 50) })}
              />
            </div>
            <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
              <button onClick={loadDashboardRows}>Apply</button>
              <button onClick={exportDashboardCsv}>Export CSV</button>
              <button onClick={goDashboardPrev}>Prev</button>
              <button onClick={goDashboardNext}>Next</button>
            </div>
            <table width="100%" cellPadding="6">
              <thead>
                <tr style={{ textAlign: "left" }}>
                  <th>Client</th>
                  <th>Location type</th>
                  <th>Location ref</th>
                  <th>Commodity</th>
                  <th>Balance qty</th>
                </tr>
              </thead>
              <tbody>
                {dashboardRows.map((row, idx) => (
                  <tr key={`${row.client_id}-${row.location_type}-${row.location_ref || ""}-${row.commodity_code || ""}-${idx}`}>
                    <td>{row.client_id}</td>
                    <td>{row.location_type}</td>
                    <td>{row.location_ref || "-"}</td>
                    <td>{row.commodity_code || "-"}</td>
                    <td>{Number(row.qty_balance || 0).toFixed(3)}</td>
                  </tr>
                ))}
                {dashboardRows.length === 0 ? <tr><td colSpan={5}>No balances</td></tr> : null}
              </tbody>
            </table>
          </div>
          ) : null}
        </div>
        ) : null}

        {activeTab === "documents" ? (
        <div style={{ border: "1px solid #334155", borderRadius: 8, padding: 12, marginBottom: 12 }}>
          <h3 style={{ marginTop: 0 }}>Dokumentai</h3>
          <table width="100%" cellPadding="6">
            <thead>
              <tr style={{ textAlign: "left" }}>
                <th>ID</th>
                <th>Name</th>
                <th>MIME</th>
                <th>Linked At</th>
              </tr>
            </thead>
            <tbody>
              {(detail?.documents || []).map((d) => (
                <tr key={`${d.document_id}-${d.linked_at}`}>
                  <td>{d.document_id}</td>
                  <td>{d.filename_original || "-"}</td>
                  <td>{d.mime || "-"}</td>
                  <td>{fmtDateTime(d.linked_at)}</td>
                </tr>
              ))}
              {(detail?.documents || []).length === 0 ? <tr><td colSpan={4}>No documents</td></tr> : null}
            </tbody>
          </table>
        </div>
        ) : null}

        {activeTab === "messages" ? (
        <div style={{ border: "1px solid #334155", borderRadius: 8, padding: 12 }}>
          <h3 style={{ marginTop: 0 }}>Pranešimai</h3>
          <table width="100%" cellPadding="6">
            <thead>
              <tr style={{ textAlign: "left" }}>
                <th>ID</th>
                <th>Tipas</th>
                <th>Direction</th>
                <th>Received</th>
              </tr>
            </thead>
            <tbody>
              {messages.map((m) => (
                <tr key={m.id}>
                  <td>{m.id}</td>
                  <td>{m.message_type}</td>
                  <td>{m.direction}</td>
                  <td>{fmtDateTime(m.received_at || m.created_at)}</td>
                </tr>
              ))}
              {messages.length === 0 ? <tr><td colSpan={4}>No messages</td></tr> : null}
            </tbody>
          </table>
        </div>
        ) : null}
      </div>
    </div>
  );
}

export function RecordWorkspace() {
  const { id } = useParams();
  const navigate = useNavigate(), workspace = useWorkWindow();
  const recordId = Number(id), sequence = useRef(0);
  const [record, setRecord] = useState(null), [error, setError] = useState('');
  async function refreshRecord() {
    const ticket = ++sequence.current;
    if (!Number.isSafeInteger(recordId) || recordId <= 0) { setError('Neteisingas deklaracijos numeris.'); return; }
    setError('');
    try {
      const value = await apiGet(`/api/records/${recordId}`);
      if (ticket === sequence.current) {
        if (Number(value?.id) !== recordId) throw new Error('Gauta kita deklaracija.');
        setRecord(value);
      }
    } catch (cause) { if (ticket === sequence.current) setError(toErrorMessage(cause)); }
  }
  useEffect(() => {
    setRecord(null); void refreshRecord();
    return () => { ++sequence.current; };
  }, [recordId]);
  function close() {
    if (workspace.closeWindow) workspace.closeWindow();
    else navigate('/records-archive');
  }
  function created(value) {
    if (Number.isSafeInteger(Number(value?.id)) && Number(value.id) > 0) { const to=`/records/${Number(value.id)}`; if(workspace.openWindow)workspace.openWindow(to,{replace:true,saved:true});else navigate(to,{replace:true}); }
  }
  if (error && !record) return <section aria-label="Deklaracija"><p role="alert">{error}</p><button onClick={() => void refreshRecord()}>Bandyti dar kartą</button><button onClick={close}>Grįžti į archyvą</button></section>;
  if (!record || Number(record.id) !== recordId) return <p role="status">Įkeliama deklaracija…</p>;
  return <><p role={error ? 'alert' : undefined}>{error}</p><RecordDetailDrawer key={record.id} record={record} onClose={close} refreshList={refreshRecord} onArchived={value => setRecord(current => ({...current, ...value}))} onCreated={created}/></>;
}

export default function RecordsArchivePage() {
  const workspace = useWorkWindow();
  const archiveLocation=useLocation();
  const archiveNavigate=useNavigate();
  const requestedType=new URLSearchParams(archiveLocation.search).get("type")||"";
  const [records, setRecords] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [filters, setFilters] = useState({
    record_type: ["IM","EX","TR","TIR","LSD","CMR"].includes(requestedType)?requestedType:"",
    status: "",
    is_archived: "",
    dataset_status: "",
    submission_status: "",
    q: "",
    date_from: "",
    date_to: "",
    limit: 50,
    offset: 0,
  });
  const [profiles, setProfiles] = useState([]);
  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [saveShared, setSaveShared] = useState(false);
  const [detailRecord, setDetailRecord] = useState(null);
  function openRecord(record) {
    if (!record?.id) return;
    if (workspace.id && workspace.openWindow) workspace.openWindow(`/records/${record.id}`);
    else setDetailRecord(record);
  }

  const [selectedId, setSelectedId] = useState(null);
  const [panel, setPanel] = useState('');
  const [showFilters, setShowFilters] = useState(true);
  const [appliedFilters, setAppliedFilters] = useState(filters);
  const [hasNext, setHasNext] = useState(false);
  const selectedRecord = records.find(r => r.id === selectedId);
  const listRequest = useRef(0);
  async function loadRecords(queryFilters = filters) {
    const requestId = ++listRequest.current;
    setErr("");
    setLoading(true);
    try {
      const out = await apiGet(`/api/records${buildQuery({...queryFilters, limit: queryFilters.limit + 1})}`);
      if (requestId !== listRequest.current) return;
      const rows=Array.isArray(out)?out:[];
      setHasNext(rows.length>queryFilters.limit);
      setRecords(rows.slice(0,queryFilters.limit));
      setAppliedFilters({...queryFilters});setSelectedId(null);
    } catch (e) {
      if (requestId === listRequest.current) {setErr(toErrorMessage(e));setRecords([]);setHasNext(false);setSelectedId(null);}
    } finally {
      if (requestId === listRequest.current) setLoading(false);
    }
  }

  async function loadProfiles() {
    try {
      const out = await apiGet("/api/records/profiles");
      setProfiles(Array.isArray(out) ? out : []);
    } catch {
      setProfiles([]);
    }
  }

  useEffect(() => {
    loadRecords();
    loadProfiles();
    return () => {listRequest.current++;};
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectedProfile = useMemo(
    () => profiles.find((p) => String(p.id) === String(selectedProfileId)) || null,
    [profiles, selectedProfileId]
  );

  function openArchive(type) {
    if(requestedType!==type)archiveNavigate(type?"?type="+encodeURIComponent(type):"/records-archive",{replace:true});
    const next={...filters,record_type:type,offset:0};
    setFilters(next);setRecords([]);setDetailRecord(null);setSelectedProfileId('');
    loadRecords(next);
  }
  useEffect(()=>{if(["","IM","EX","TR","TIR","LSD","CMR"].includes(requestedType)&&requestedType!==filters.record_type)openArchive(requestedType)},[requestedType]);
  function applyProfile(profile) {
    if (!profile) return;
    const next={record_type:'',status:'',is_archived:'',dataset_status:'',submission_status:'',q:'',date_from:'',date_to:'',
      ...(profile.filters_json||{}),limit:filters.limit,offset:0};
    if(requestedType!==next.record_type)archiveNavigate(next.record_type?'?type='+encodeURIComponent(next.record_type):'/records-archive',{replace:true});
    setFilters(next);setRecords([]);setDetailRecord(null);loadRecords(next);
  }

  async function saveProfileNew() {
    if (!saveName.trim()) return;
    try {
      await apiPost("/api/records/profiles", {
        name: saveName.trim(),
        is_shared: saveShared,
        filters_json: {
          record_type: filters.record_type || undefined,
          status: filters.status || undefined,
          dataset_status: filters.dataset_status || undefined,
          is_archived: filters.is_archived || undefined,
          submission_status: filters.submission_status || undefined,
          q: filters.q || undefined,
          date_from: filters.date_from || undefined,
          date_to: filters.date_to || undefined,
        },
        columns_json: [],
        sort_json: [{ field: "created_at", direction: "desc" }],
        group_json: [],
      });
      setSaveOpen(false);
      setSaveName("");
      setSaveShared(false);
      await loadProfiles();
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  async function updateSelectedProfile() {
    if (!selectedProfile) return;
    try {
      await api(`/api/records/profiles/${selectedProfile.id}`, {
        method: "PUT",
        body: JSON.stringify({
          name: selectedProfile.name,
          is_shared: selectedProfile.is_shared,
          filters_json: {
            record_type: filters.record_type || undefined,
            status: filters.status || undefined,
            is_archived: filters.is_archived || undefined,
            dataset_status: filters.dataset_status || undefined,
            submission_status: filters.submission_status || undefined,
            q: filters.q || undefined,
            date_from: filters.date_from || undefined,
            date_to: filters.date_to || undefined,
          },
          columns_json: selectedProfile.columns_json || [],
          sort_json: selectedProfile.sort_json || [],
          group_json: selectedProfile.group_json || [],
        }),
      });
      await loadProfiles();
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  async function deleteSelectedProfile() {
    if (!selectedProfile) return;
    try {
      await api(`/api/records/profiles/${selectedProfile.id}`, { method: "DELETE" });
      setSelectedProfileId("");
      await loadProfiles();
    } catch (e) {
      setErr(toErrorMessage(e));
    }
  }

  function handleArchiveSuccess(updated) {
    if (!updated || !updated.id) return;
    setRecords((prev) => prev.map((item) => (Number(item.id) === Number(updated.id) ? { ...item, ...updated } : item)));
    setDetailRecord((prev) => (prev && Number(prev.id) === Number(updated.id) ? { ...prev, ...updated } : prev));
  }

  function applyFilters() {
    const next={...filters,offset:0};setFilters(next);loadRecords(next);
  }
  function changePage(offset) {
    const next={...appliedFilters,offset};setFilters(next);loadRecords(next);
  }
  const labels={draft:'Juodraštis',ready:'Parengta',submitted:'Pateikta',validated:'Patikrinta',frozen:'Užfiksuota',armed:'Paruošta siųsti',awaiting_response:'Laukiama muitinės atsakymo',accepted:'Priimta',failed:'Nepavyko'};
  const filterSelect=(key,label,options)=><select aria-label={label} value={filters[key]} onChange={e=>setFilters({...filters,[key]:e.target.value})}><option value="">Visos</option>{options.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select>;
  return (
    <div className="declaration-archive archive-desktop">
      <div className="archive-toolbar" aria-label="Archyvo veiksmai">
        <button onClick={()=>setPanel(panel==='new'?'':'new')} aria-expanded={panel==='new'}>＋ Naujas</button>
        <button disabled={!selectedRecord||loading} onClick={()=>openRecord(selectedRecord)}>Atidaryti</button>
        <button onClick={()=>setPanel(panel==='xml'?'':'xml')} aria-expanded={panel==='xml'}>XML peržiūra</button>
        <button disabled={loading} onClick={()=>loadRecords(appliedFilters)}>↻ Atnaujinti</button>
        <button aria-pressed={showFilters} onClick={()=>setShowFilters(!showFilters)}>Filtras</button>
        <label>Archyvas <select aria-label="Archyvas" value={filters.record_type} onChange={e=>openArchive(e.target.value)}>{archives.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label>
        <label>Profilis <select aria-label="Rodinio profilis" value={selectedProfileId} onChange={e=>{setSelectedProfileId(e.target.value);applyProfile(profiles.find(p=>String(p.id)===e.target.value));}}><option value="">Nėra</option>{profiles.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <button onClick={()=>setPanel(panel==='profiles'?'':'profiles')} aria-expanded={panel==='profiles'}>Profiliai</button>
      </div>
      {panel==='new'&&<NewRecordForm initiallyOpen preferredType={filters.record_type} onCreated={record=>{setPanel('');openRecord(record);loadRecords();}}/>}
      {panel==='xml'&&<DeclarationXmlPreview initiallyOpen onCreated={record=>{setPanel('');openRecord(record);loadRecords();}}/>}
      {panel==='profiles'&&<div className="archive-profile-panel">
        <strong>Rodinio profiliai</strong>
        <button onClick={()=>setSaveOpen(true)}>Naujas profilis</button>
        <button onClick={updateSelectedProfile} disabled={!selectedProfile}>Išsaugoti pasirinkto pakeitimus</button>
        <button onClick={()=>{if(window.confirm('Pašalinti pasirinktą rodinio profilį?'))deleteSelectedProfile();}} disabled={!selectedProfile}>Pašalinti profilį</button>
        {saveOpen&&<><input aria-label="Profilio pavadinimas" placeholder="Profilio pavadinimas" value={saveName} onChange={e=>setSaveName(e.target.value)}/><label><input type="checkbox" checked={saveShared} onChange={e=>setSaveShared(e.target.checked)}/> Bendras profilis</label><button disabled={!saveName.trim()} onClick={saveProfileNew}>Išsaugoti</button><button onClick={()=>setSaveOpen(false)}>Atšaukti</button></>}
      </div>}
      {err&&<div className="archive-error" role="alert">{err}</div>}
      <form onSubmit={e=>{e.preventDefault();applyFilters();}}>
        {showFilters&&<div className="archive-filter-tools"><label>Data nuo <input aria-label="Data nuo" type="date" value={filters.date_from} onChange={e=>setFilters({...filters,date_from:e.target.value})}/></label><label>iki <input aria-label="Data iki" type="date" value={filters.date_to} onChange={e=>setFilters({...filters,date_to:e.target.value})}/></label><button type="submit" disabled={loading}>Taikyti filtrus</button><span>Paieška pagal LRN, MRN arba nuorodą.</span></div>}
        <div className="archive-grid-scroll" aria-busy={loading}>
          <table className="archive-grid">
            <caption>{archiveLabel(appliedFilters.record_type)} — dokumentų sąrašas</caption>
            <thead><tr><th>7. Registracijos Nr. (LRN)</th><th>A. MRN numeris</th><th>Rūšis</th><th>Dokumento būsena</th><th>Sukurta</th><th>Archyvavimas</th><th>Duomenų versija</th><th>Siuntimas</th><th>Paskutinis pranešimas</th><th>Nuoroda</th></tr>
            {showFilters&&<tr className="archive-column-filters"><th colSpan={2}><input aria-label="LRN, MRN arba nuoroda" placeholder="LRN, MRN arba nuoroda" value={filters.q} onChange={e=>setFilters({...filters,q:e.target.value})}/></th><th>—</th><th>{filterSelect('status','Dokumento būsena',[['draft','Juodraštis'],['ready','Parengta'],['submitted','Pateikta']])}</th><th>↑ Data nuo / iki</th><th>{filterSelect('is_archived','Archyvavimas',[['false','Aktyvūs'],['true','Archyvuoti']])}</th><th>{filterSelect('dataset_status','Duomenų būsena',[['draft','Juodraštis'],['validated','Patikrinta'],['frozen','Užfiksuota']])}</th><th>{filterSelect('submission_status','Siuntimo būsena',[['armed','Paruošta siųsti'],['accepted','Priimta'],['failed','Nepavyko']])}</th><th></th><th></th></tr>}</thead>
            <tbody>{loading?<tr><td colSpan={10}>Įkeliama…</td></tr>:records.map(r=><tr key={r.id} tabIndex={0} aria-selected={selectedId===r.id} onClick={()=>setSelectedId(r.id)} onDoubleClick={()=>openRecord(r)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();openRecord(r);}if(e.key===' '){e.preventDefault();setSelectedId(r.id);}}}>
              <td><button type="button" className="archive-record-link" onClick={e=>{e.stopPropagation();setSelectedId(r.id);openRecord(r);}}>{r.lrn||`Nr. ${r.id}`}</button></td><td>{r.mrn||'—'}</td><td>{r.record_type}</td><td>{labels[r.status]||r.status||'—'}</td><td>{fmtDateTime(r.created_at)}</td><td title={r.archived_at?fmtDateTime(r.archived_at):''}>{r.is_archived?'Archyvuota':'Aktyvi'}</td><td>{r.dataset_latest_status?`${labels[r.dataset_latest_status]||r.dataset_latest_status} (v${r.dataset_latest_version_no||'—'})`:'—'}</td><td>{labels[r.submission_latest_status]||r.submission_latest_status||'Nesiųsta'}</td><td>{r.last_message_type?`${r.last_message_type} · ${fmtDateTime(r.last_message_at)}`:'—'}</td><td>{r.reference_no||'—'}</td>
            </tr>)}{!loading&&!records.length&&<tr><td colSpan={10}>Pagal pasirinktus filtrus dokumentų nėra.</td></tr>}</tbody>
          </table>
        </div>
      </form>
      <div className="archive-footer"><span>{loading?'Įkeliama…':records.length?`Rodomi ${appliedFilters.offset+1}–${appliedFilters.offset+records.length} įrašai`:'Įrašų šiame puslapyje nėra'}</span><span>Pažymėkite eilutę ir spauskite „Atidaryti“ arba dukart spustelėkite.</span><button disabled={loading||appliedFilters.offset===0} onClick={()=>changePage(Math.max(0,appliedFilters.offset-appliedFilters.limit))}>Ankstesnis</button><button disabled={loading||!hasNext} onClick={()=>changePage(appliedFilters.offset+appliedFilters.limit)}>Kitas</button></div>
      {detailRecord&&<RecordDetailDrawer key={detailRecord.id} record={detailRecord} onCreated={record=>{openRecord(record);loadRecords();}} onClose={()=>setDetailRecord(null)} refreshList={loadRecords} onArchived={handleArchiveSuccess}/>}
    </div>
  );
}
