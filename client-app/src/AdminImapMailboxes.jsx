import React, { useEffect, useState } from "react";
import { apiGet } from "./api";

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

export default function AdminImapMailboxes() {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [rowBusy, setRowBusy] = useState({});

  async function loadMailboxes() {
    setErr("");
    setLoading(true);
    try {
      const data = await apiGet("/api/admin/imap_mailboxes");
      setRows(Array.isArray(data) ? data : []);
    } catch (e) {
      setErr(e?.message || "Nepavyko gauti IMAP mailboxu");
      setRows([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadMailboxes();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function toggleEnabled(row) {
    setErr("");
    setMsg("");
    setRowBusy((prev) => ({ ...prev, [row.id]: true }));
    try {
      const updated = await apiPatch(`/api/admin/imap_mailboxes/${row.id}`, {
        is_enabled: !row.is_enabled,
      });
      setMsg(`✅ Atnaujinta: mailbox_id=${updated.id} is_enabled=${String(updated.is_enabled)}`);
      await loadMailboxes();
    } catch (e) {
      setErr(e?.message || "Nepavyko atnaujinti is_enabled");
    } finally {
      setRowBusy((prev) => ({ ...prev, [row.id]: false }));
    }
  }

  return (
    <div style={{ padding: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0 }}>IMAP Mailboxes</h2>
          <div style={{ marginTop: 6, fontSize: 12, opacity: 0.85 }}>
            Valdymas per <code>imap_mailboxes.is_enabled</code>
          </div>
        </div>
        <button onClick={loadMailboxes} disabled={loading} style={{ padding: "6px 10px" }}>
          Refresh
        </button>
      </div>

      {err ? (
        <div style={{ marginTop: 12, padding: 10, borderRadius: 8, background: "#fee2e2", color: "#991b1b" }}>
          {String(err)}
        </div>
      ) : null}

      {msg ? (
        <div style={{ marginTop: 12, padding: 10, borderRadius: 8, background: "#dcfce7", color: "#166534" }}>
          {String(msg)}
        </div>
      ) : null}

      <div style={{ marginTop: 16, border: "1px solid #aeb8bf", borderRadius: 10, overflow: "hidden" }}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "60px 260px 220px 1fr 110px 120px",
            gap: 0,
            padding: "10px 12px",
            borderBottom: "1px solid #aeb8bf",
            background: "#ffffff",
            fontSize: 12,
            opacity: 0.9,
          }}
        >
          <strong>ID</strong>
          <strong>Host</strong>
          <strong>Username</strong>
          <strong>Mailbox</strong>
          <strong>Enabled</strong>
          <strong>Action</strong>
        </div>

        {loading ? <div style={{ padding: 12, opacity: 0.8 }}>Kraunama...</div> : null}
        {!loading && rows.length === 0 ? <div style={{ padding: 12, opacity: 0.8 }}>Tuščia</div> : null}

        {rows.map((r) => (
          <div
            key={r.id}
            style={{
              display: "grid",
              gridTemplateColumns: "60px 260px 220px 1fr 110px 120px",
              padding: "10px 12px",
              borderBottom: "1px solid #c3ccd2",
              alignItems: "center",
              gap: 0,
            }}
          >
            <div>{r.id}</div>
            <div style={{ wordBreak: "break-word" }}>{r.host}</div>
            <div style={{ wordBreak: "break-word" }}>{r.username}</div>
            <div style={{ wordBreak: "break-word" }}>{r.mailbox}</div>
            <div style={{ opacity: 0.85 }}>{r.is_enabled ? "✅ on" : "⛔ off"}</div>
            <div>
              <button
                onClick={() => toggleEnabled(r)}
                disabled={!!rowBusy[r.id]}
                style={{ padding: "6px 10px" }}
              >
                Toggle
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
