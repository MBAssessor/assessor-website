import React, { useEffect, useMemo, useState } from "react";
import { apiGet, apiPost } from "./api";
import { useLocation } from 'react-router-dom';

function parseJsonSafe(text) {
  try {
    return text ? JSON.parse(text) : null;
  } catch {
    return text;
  }
}

async function apiPatch(url, bodyObj) {
  const res = await fetch(url, {
    method: "PATCH",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(bodyObj ?? {}),
  });

  const text = await res.text();
  const data = parseJsonSafe(text);

  if (!res.ok) {
    const msg = data && data.detail ? data.detail : `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data;
}

function getClientIdFromQuery(search) {
  try {
    const qs = new URLSearchParams(search || "");
    const v = qs.get("client_id");
    if (!v) return null;
    const n = Number(v);
    return Number.isFinite(n) && n > 0 ? String(n) : null;
  } catch {
    return null;
  }
}

export default function ClientEmailsAdmin() {
  const { search } = useLocation();
  const [clientId, setClientId] = useState(() => getClientIdFromQuery(search) ?? "1");
  const [rows, setRows] = useState([]);

  const [clientsById, setClientsById] = useState({});
  const [clientsList, setClientsList] = useState([]);

  const [newEmail, setNewEmail] = useState("");

  const [statusFilter, setStatusFilter] = useState("all"); // all | active | inactive

  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const clientIdInt = useMemo(() => {
    const n = Number(clientId);
    return Number.isFinite(n) && n > 0 ? n : null;
  }, [clientId]);

  function clientLabel(c) {
    if (!c) return "";
    const code = c.company_code ? ` (${c.company_code})` : "";
    return `${c.name ?? "Client"}${code}`;
  }

  const selectedClientLabel = useMemo(() => {
    if (!clientIdInt) return "";
    const c = clientsById[clientIdInt];
    if (!c) return "";
    return clientLabel(c);
  }, [clientIdInt, clientsById]);

  async function loadClientsMap() {
    try {
      const list = await apiGet("/api/admin/clients");
      const arr = Array.isArray(list) ? list : [];
      const map = {};
      for (const c of arr) {
        if (c && typeof c.id === "number") map[c.id] = c;
      }
      const sorted = [...arr]
        .filter((c) => c && typeof c.id === "number")
        .sort((a, b) => {
          const an = String(a.name ?? "").toLowerCase();
          const bn = String(b.name ?? "").toLowerCase();
          if (an < bn) return -1;
          if (an > bn) return 1;
          return (a.id ?? 0) - (b.id ?? 0);
        });

      setClientsById(map);
      setClientsList(sorted);

      // ensure selection exists
      if (sorted.length > 0) {
        const current = Number(clientId);
        const exists = Number.isFinite(current) && map[current];
        if (!exists) setClientId(String(sorted[0].id));
      }
    } catch {
      setClientsById({});
      setClientsList([]);
    }
  }

  async function loadEmails() {
    setErr("");
    setMsg("");
    setLoading(true);
    try {
      const qs = clientIdInt ? `?client_id=${clientIdInt}` : "";
      const data = await apiGet(`/api/admin/client_emails${qs}`);
      setRows(Array.isArray(data) ? data : []);
    } catch (e) {
      setErr(e?.message || "Nepavyko gauti client_emails");
      setRows([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadClientsMap();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const v = getClientIdFromQuery(search);
    if (v) setClientId(v);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  useEffect(() => {
    loadEmails();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientIdInt]);

  const filteredRows = useMemo(() => {
    if (statusFilter === "active") return rows.filter((r) => !!r.is_active);
    if (statusFilter === "inactive") return rows.filter((r) => !r.is_active);
    return rows;
  }, [rows, statusFilter]);

  async function onCreate(e) {
    e.preventDefault();
    setErr("");
    setMsg("");

    if (!clientIdInt) {
      setErr("Pasirink teisingą klientą (client_id >= 1)");
      return;
    }
    const email = (newEmail || "").trim().toLowerCase();
    if (!email || !email.includes("@")) {
      setErr("Įvesk teisingą el. paštą");
      return;
    }

    try {
      const created = await apiPost("/api/admin/client_emails", { client_id: clientIdInt, email });
      setMsg(`✅ Sukurta: id=${created?.id ?? "?"}, ${created?.email ?? email}`);
      setNewEmail("");
      await loadEmails();
    } catch (e2) {
      setErr(e2?.message || "Nepavyko sukurti email");
    }
  }

  async function toggleActive(row) {
    setErr("");
    setMsg("");
    try {
      const updated = await apiPatch(`/api/admin/client_emails/${row.id}`, { is_active: !row.is_active });
      setMsg(`✅ Atnaujinta: id=${updated.id}, is_active=${String(updated.is_active)}`);
      await loadEmails();
    } catch (e) {
      setErr(e?.message || "Nepavyko atnaujinti is_active");
    }
  }

  return (
    <div style={{ padding: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0 }}>Client Emails (whitelist – auto-assign)</h2>
          {selectedClientLabel ? (
            <div style={{ marginTop: 6, fontSize: 12, opacity: 0.85 }}>
              Pasirinktas klientas: <strong>{selectedClientLabel}</strong>
            </div>
          ) : null}
        </div>

        <button onClick={loadEmails} disabled={loading} style={{ padding: "6px 10px" }}>
          Refresh
        </button>
      </div>

      {err ? (
        <div style={{ marginTop: 12, padding: 10, borderRadius: 8, background: "#ffecec", color: "#8a0000" }}>
          {String(err)}
        </div>
      ) : null}

      {msg ? (
        <div style={{ marginTop: 12, padding: 10, borderRadius: 8, background: "#dcfce7" }}>{String(msg)}</div>
      ) : null}

      {/* Client selector + filters + create */}
      <div style={{ marginTop: 14, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
        <label style={{ fontSize: 12, opacity: 0.8 }}>Klientas:</label>
        <select
          value={clientId}
          onChange={(e) => setClientId(e.target.value)}
          style={{
            minWidth: 320,
            padding: "6px 8px",
            borderRadius: 8,
            border: "1px solid #aeb8bf",
            background: "#e9ecee",
            color: "#202a30",
          }}
        >
          {clientsList.length === 0 ? <option value="1">Loading clients...</option> : null}
          {clientsList.map((c) => (
            <option key={c.id} value={String(c.id)}>
              {clientLabel(c)}
            </option>
          ))}
        </select>

        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <span style={{ fontSize: 12, opacity: 0.8 }}>Status:</span>
          <button
            onClick={() => setStatusFilter("all")}
            style={{
              padding: "6px 10px",
              borderRadius: 8,
              border: statusFilter === "all" ? "2px solid #627984" : "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
              cursor: "pointer",
            }}
          >
            All
          </button>
          <button
            onClick={() => setStatusFilter("active")}
            style={{
              padding: "6px 10px",
              borderRadius: 8,
              border: statusFilter === "active" ? "2px solid #627984" : "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
              cursor: "pointer",
            }}
          >
            Active
          </button>
          <button
            onClick={() => setStatusFilter("inactive")}
            style={{
              padding: "6px 10px",
              borderRadius: 8,
              border: statusFilter === "inactive" ? "2px solid #627984" : "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
              cursor: "pointer",
            }}
          >
            Inactive
          </button>
        </div>

        <form onSubmit={onCreate} style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <label style={{ fontSize: 12, opacity: 0.8 }}>new email:</label>
          <input
            value={newEmail}
            onChange={(e) => setNewEmail(e.target.value)}
            style={{
              width: 260,
              padding: "6px 8px",
              borderRadius: 8,
              border: "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
            }}
            placeholder="contact@example.invalid"
          />
          <button type="submit" style={{ padding: "6px 10px" }}>
            Add
          </button>
        </form>
      </div>

      <div style={{ marginTop: 16, border: "1px solid #aeb8bf", borderRadius: 10, overflow: "hidden" }}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "70px 220px 1fr 170px 220px 160px",
            gap: 0,
            padding: "10px 12px",
            borderBottom: "1px solid #aeb8bf",
            background: "#ffffff",
            fontSize: 12,
            opacity: 0.9,
          }}
        >
          <strong>ID</strong>
          <strong>Client</strong>
          <strong>company_code</strong>
          <strong>email</strong>
          <strong>status</strong>
          <strong>actions</strong>
        </div>

        {loading ? <div style={{ padding: 12, opacity: 0.8 }}>Kraunama...</div> : null}
        {!loading && filteredRows.length === 0 ? <div style={{ padding: 12, opacity: 0.8 }}>Tuščia</div> : null}

        {filteredRows.map((r) => {
          const c = clientsById[r.client_id];
          return (
            <div
              key={r.id}
              style={{
                display: "grid",
                gridTemplateColumns: "70px 220px 1fr 170px 220px 160px",
                padding: "10px 12px",
                borderBottom: "1px solid #c3ccd2",
                alignItems: "center",
                gap: 0,
              }}
            >
              <div>{r.id}</div>
              <div style={{ fontSize: 12, opacity: 0.9, wordBreak: "break-word" }}>
                {clientLabel(c) || `client_id=${r.client_id}`}
              </div>
              <div style={{ wordBreak: "break-word" }}>{c?.company_code ?? "-"}</div>
              <div style={{ wordBreak: "break-word" }}>{r.email}</div>
              <div style={{ opacity: 0.85 }}>
                {r.is_active ? (
                  <span>
                    ✅ <strong>active</strong>
                  </span>
                ) : (
                  <span>
                    ⛔ <strong>inactive</strong>
                  </span>
                )}
              </div>
              <div>
                <button onClick={() => toggleActive(r)} style={{ padding: "6px 10px" }}>
                  Toggle
                </button>
              </div>
            </div>
          );
        })}
      </div>

      <div style={{ marginTop: 10, fontSize: 12, opacity: 0.7 }}>
        Pastaba: whitelist <code>client_emails.is_active</code> naudojamas tik auto-assign logikai.
        Tai <strong>nėra</strong> tas pats, kas kontaktų (<code>client_contacts</code>) aktyvumas.
      </div>
    </div>
  );
}
