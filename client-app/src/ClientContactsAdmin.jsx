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

export default function ClientContactsAdmin() {
  const { search } = useLocation();
  // Instead of free text input, we keep selected client id as string for <select>
  const [clientId, setClientId] = useState(() => getClientIdFromQuery(search) ?? "1");

  const [rows, setRows] = useState([]);
  const [clientsById, setClientsById] = useState({});
  const [clientsList, setClientsList] = useState([]);

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [roleTitle, setRoleTitle] = useState("");

  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const clientIdInt = useMemo(() => {
    const n = Number(clientId);
    return Number.isFinite(n) && n > 0 ? n : null;
  }, [clientId]);

  const selectedClientLabel = useMemo(() => {
    if (!clientIdInt) return "";
    const c = clientsById[clientIdInt];
    if (!c) return "";
    const code = c.company_code ? ` (${c.company_code})` : "";
    return `${c.name ?? "Client"}${code}`;
  }, [clientIdInt, clientsById]);

  function clientLabel(c) {
    if (!c) return "";
    const code = c.company_code ? ` (${c.company_code})` : "";
    return `${c.name ?? "Client"}${code}`;
  }

  async function loadClientsMap() {
    try {
      const list = await apiGet("/api/admin/clients");
      const map = {};
      const arr = Array.isArray(list) ? list : [];
      for (const c of arr) {
        if (c && typeof c.id === "number") map[c.id] = c;
      }
      // stable sort by name then id
      const sorted = [...arr].filter((c) => c && typeof c.id === "number").sort((a, b) => {
        const an = String(a.name ?? "").toLowerCase();
        const bn = String(b.name ?? "").toLowerCase();
        if (an < bn) return -1;
        if (an > bn) return 1;
        return (a.id ?? 0) - (b.id ?? 0);
      });

      setClientsById(map);
      setClientsList(sorted);

      // If current selection isn't valid, auto select first client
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

  async function loadContacts() {
    setErr("");
    setMsg("");
    setLoading(true);
    try {
      const qs = clientIdInt ? `?client_id=${clientIdInt}` : "";
      const data = await apiGet(`/api/admin/client_contacts${qs}`);
      setRows(Array.isArray(data) ? data : []);
    } catch (e) {
      setErr(e?.message || "Nepavyko gauti client_contacts");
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
    loadContacts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientIdInt]);

  async function onCreate(e) {
    e.preventDefault();
    setErr("");
    setMsg("");

    if (!clientIdInt) {
      setErr("Pasirink teisingą klientą (client_id >= 1)");
      return;
    }
    const fn = fullName.trim();
    if (!fn) {
      setErr("Įvesk vardą/pavardę (full_name)");
      return;
    }
    const em = email.trim().toLowerCase();
    if (!em || !em.includes("@")) {
      setErr("Įvesk teisingą el. paštą");
      return;
    }

    try {
      const created = await apiPost("/api/admin/client_contacts", {
        client_id: clientIdInt,
        full_name: fn,
        email: em,
        phone: phone.trim() || null,
        role_title: roleTitle.trim() || null,
      });
      setMsg(`✅ Sukurta: id=${created?.id ?? "?"}, ${created?.full_name ?? fn}`);
      setFullName("");
      setEmail("");
      setPhone("");
      setRoleTitle("");
      await loadContacts();
    } catch (e2) {
      setErr(e2?.message || "Nepavyko sukurti kontakto");
    }
  }

  async function toggleActive(row) {
    setErr("");
    setMsg("");
    try {
      const updated = await apiPatch(`/api/admin/client_contacts/${row.id}`, { is_active: !row.is_active });
      setMsg(`✅ Atnaujinta: id=${updated.id}, is_active=${String(updated.is_active)}`);
      await loadContacts();
    } catch (e) {
      setErr(e?.message || "Nepavyko atnaujinti is_active");
    }
  }

  const selectedClientObj = clientIdInt ? clientsById[clientIdInt] : null;

  return (
    <div style={{ padding: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0 }}>Client Contacts (atstovai)</h2>
          {selectedClientLabel ? (
            <div style={{ marginTop: 6, fontSize: 12, opacity: 0.85 }}>
              Pasirinktas klientas: <strong>{selectedClientLabel}</strong>
            </div>
          ) : null}
        </div>
        <button onClick={loadContacts} disabled={loading} style={{ padding: "6px 10px" }}>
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

      {/* Client selector */}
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

        <span style={{ fontSize: 12, opacity: 0.7 }}>
          client_id: <code>{clientIdInt ?? "-"}</code>
          {selectedClientObj?.company_code ? (
            <>
              {" "}
              • company_code: <code>{selectedClientObj.company_code}</code>
            </>
          ) : null}
        </span>
      </div>

      <form onSubmit={onCreate} style={{ marginTop: 12, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
        <div>
          <div style={{ fontSize: 12, opacity: 0.8, marginBottom: 6 }}>Vardas, pavardė</div>
          <input
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            style={{
              width: "100%",
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
            }}
            placeholder="Jonas Petrauskas"
          />
        </div>

        <div>
          <div style={{ fontSize: 12, opacity: 0.8, marginBottom: 6 }}>El. paštas</div>
          <input
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            style={{
              width: "100%",
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
            }}
            placeholder="contact@example.invalid"
          />
        </div>

        <div>
          <div style={{ fontSize: 12, opacity: 0.8, marginBottom: 6 }}>Telefonas</div>
          <input
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            style={{
              width: "100%",
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
            }}
            placeholder="+3706..."
          />
        </div>

        <div>
          <div style={{ fontSize: 12, opacity: 0.8, marginBottom: 6 }}>Pareigos</div>
          <input
            value={roleTitle}
            onChange={(e) => setRoleTitle(e.target.value)}
            style={{
              width: "100%",
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid #aeb8bf",
              background: "#e9ecee",
              color: "#202a30",
            }}
            placeholder="Logistika / Purchasing / CEO"
          />
        </div>

        <div style={{ gridColumn: "1 / -1" }}>
          <button type="submit" style={{ padding: "8px 12px" }}>
            Add contact
          </button>
        </div>
      </form>

      <div style={{ marginTop: 16, border: "1px solid #aeb8bf", borderRadius: 10, overflow: "hidden" }}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "70px 220px 1fr 1fr 160px 160px 140px",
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
          <strong>full_name</strong>
          <strong>email</strong>
          <strong>phone</strong>
          <strong>role_title</strong>
          <strong>actions</strong>
        </div>

        {loading ? <div style={{ padding: 12, opacity: 0.8 }}>Kraunama...</div> : null}
        {!loading && rows.length === 0 ? <div style={{ padding: 12, opacity: 0.8 }}>Tuščia</div> : null}

        {rows.map((r) => (
          <div
            key={r.id}
            style={{
              display: "grid",
              gridTemplateColumns: "70px 220px 1fr 1fr 160px 160px 140px",
              padding: "10px 12px",
              borderBottom: "1px solid #c3ccd2",
              alignItems: "center",
              gap: 0,
            }}
          >
            <div>{r.id}</div>
            <div style={{ fontSize: 12, opacity: 0.85, wordBreak: "break-word" }}>
              {clientLabel(clientsById[r.client_id]) || `client_id=${r.client_id}`}
            </div>
            <div style={{ wordBreak: "break-word" }}>
              {r.full_name} <span style={{ opacity: 0.7 }}>({r.is_active ? "active" : "inactive"})</span>
            </div>
            <div style={{ wordBreak: "break-word" }}>{r.email}</div>
            <div style={{ wordBreak: "break-word" }}>{r.phone ?? "-"}</div>
            <div style={{ wordBreak: "break-word" }}>{r.role_title ?? "-"}</div>
            <div>
              <button onClick={() => toggleActive(r)} style={{ padding: "6px 10px" }}>
                Toggle
              </button>
            </div>
          </div>
        ))}
      </div>

      <div style={{ marginTop: 10, fontSize: 12, opacity: 0.7 }}>
        Pastaba: <code>client_emails</code> whitelist lieka techniniam auto-assign. <code>client_contacts</code> – žmoniški
        atstovų duomenys.
      </div>
    </div>
  );
}
