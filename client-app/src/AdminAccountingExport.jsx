import React, { useMemo, useState } from "react";
import { useAuth } from "./auth";

function parseFilename(contentDisposition, fallback) {
  if (!contentDisposition) return fallback;
  const match = /filename="?([^"]+)"?/i.exec(contentDisposition);
  if (match && match[1]) return match[1];
  return fallback;
}

export default function AdminAccountingExport() {
  const { me } = useAuth();
  const isAdmin = me && me.role_name === "admin";
  const [periodFrom, setPeriodFrom] = useState("");
  const [periodTo, setPeriodTo] = useState("");
  const [downloading, setDownloading] = useState(false);
  const [err, setErr] = useState("");
  const canExport = useMemo(() => Boolean(periodFrom && periodTo), [periodFrom, periodTo]);

  async function exportCsv() {
    if (!canExport || downloading || !isAdmin) return;
    setErr("");
    setDownloading(true);

    try {
      const res = await fetch("/api/accounting/export", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ period_from: periodFrom, period_to: periodTo }),
      });

      if (res.status === 401) {
        setErr("Please login");
        return;
      }
      if (res.status === 403) {
        setErr("Forbidden / Access denied");
        return;
      }
      if (res.status === 422) {
        setErr("Invalid period");
        return;
      }
      if (!res.ok) {
        const text = await res.text().catch(() => "");
        throw new Error(text || res.statusText);
      }

      const blob = await res.blob();
      const cd = res.headers.get("Content-Disposition");
      const fallback = `accounting_${periodFrom}_to_${periodTo}.csv`;
      const filename = parseFilename(cd, fallback);

      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setErr(e?.message || String(e));
    } finally {
      setDownloading(false);
    }
  }

  if (!isAdmin && me) {
    return (
      <div style={{ padding: 16 }}>
        <h2 style={{ marginTop: 0 }}>Accounting Export</h2>
        <div style={{ padding: 12, border: "1px solid #c98787", background: "#fee2e2" }}>
          Access denied.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: 16 }}>
      <h2 style={{ marginTop: 0 }}>Accounting Export</h2>
      <div style={{ opacity: 0.85, marginBottom: 12 }}>
        Exports accounting CSV for selected period.
      </div>

      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
        <label style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <span style={{ fontSize: 12, opacity: 0.85 }}>Period from (YYYY-MM-DD)</span>
          <input
            type="date"
            value={periodFrom}
            onChange={(e) => setPeriodFrom(e.target.value)}
            style={{ padding: "8px 10px", minWidth: 200 }}
          />
        </label>

        <label style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <span style={{ fontSize: 12, opacity: 0.85 }}>Period to (YYYY-MM-DD)</span>
          <input
            type="date"
            value={periodTo}
            onChange={(e) => setPeriodTo(e.target.value)}
            style={{ padding: "8px 10px", minWidth: 200 }}
          />
        </label>

        <button
          type="button"
          onClick={exportCsv}
          disabled={!canExport || downloading || !isAdmin}
          style={{
            padding: "10px 14px",
            borderRadius: 8,
            border: "1px solid #aeb8bf",
            background: !canExport || downloading ? "#ffffff" : "#e9ecee",
            color: "#202a30",
            cursor: !canExport || downloading || !isAdmin ? "not-allowed" : "pointer",
            fontWeight: 700,
          }}
        >
          {downloading ? "Exporting..." : "Export CSV"}
        </button>
      </div>

      {err ? (
        <div style={{ marginTop: 12, padding: 10, border: "1px solid #c98787", background: "#fee2e2" }}>
          {err}
        </div>
      ) : null}
    </div>
  );
}
