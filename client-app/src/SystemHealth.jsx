import React, { useCallback, useEffect, useMemo, useState } from "react";
import { apiGet } from "./api";
import { useAuth } from "./auth";

const CARD_STYLE = {
  border: "1px solid #aeb8bf",
  borderRadius: 10,
  padding: 14,
  background: "#ffffff",
};

function StatusBadge({ level }) {
  const normalized = String(level || "ok").toLowerCase();
  const map = {
    ok: { label: "OK", bg: "#dcfce7", border: "#166534" },
    warn: { label: "WARN", bg: "#fef3c7", border: "#a16207" },
    critical: { label: "CRITICAL", bg: "#fee2e2", border: "#991b1b" },
  };
  const cfg = map[normalized] || map.ok;
  return (
    <span
      style={{
        display: "inline-block",
        padding: "2px 8px",
        borderRadius: 999,
        fontSize: 12,
        fontWeight: 700,
        background: cfg.bg,
        border: `1px solid ${cfg.border}`,
      }}
    >
      {cfg.label}
    </span>
  );
}

export default function SystemHealth() {
  const { me } = useAuth();
  const isAdmin = me?.role_name === "admin";
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [submissions, setSubmissions] = useState(null);
  const [lrn, setLrn] = useState(null);
  const [refreshAt, setRefreshAt] = useState("");

  const load = useCallback(async () => {
    if (!isAdmin) return;
    setError("");
    setLoading(true);
    try {
      const [s, l] = await Promise.all([
        apiGet("/api/admin/metrics/submissions"),
        apiGet("/api/admin/metrics/lrn"),
      ]);
      setSubmissions(s);
      setLrn(l);
      setRefreshAt(new Date().toLocaleTimeString());
    } catch (e) {
      setError(e?.message || String(e));
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    if (!isAdmin) return;
    load();
    const id = setInterval(load, 30000);
    return () => clearInterval(id);
  }, [load, isAdmin]);

  const failedThreshold = 20;
  const lrnWarnThreshold = 90000;
  const failedCount = Number(submissions?.validated_failed_count || 0);
  const lastSeq = Number(lrn?.last_seq || 0);

  const submissionsLevel = useMemo(() => {
    if (failedCount > failedThreshold) return "critical";
    if (failedCount > 0) return "warn";
    return "ok";
  }, [failedCount]);

  const lrnLevel = useMemo(() => {
    if (lastSeq > lrnWarnThreshold) return "warn";
    return "ok";
  }, [lastSeq]);

  if (!isAdmin) {
    return (
      <div style={{ padding: 16 }}>
        <h2 style={{ marginTop: 0 }}>System Health</h2>
        <div style={{ padding: 12, border: "1px solid #c98787", background: "#fee2e2" }}>
          Access denied.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: 16 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ margin: 0 }}>System Health</h2>
        <button
          type="button"
          onClick={load}
          disabled={loading}
          style={{
            padding: "6px 10px",
            borderRadius: 8,
            border: "1px solid #aeb8bf",
            background: "#e9ecee",
            color: "#202a30",
            cursor: loading ? "not-allowed" : "pointer",
          }}
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
        <div style={{ marginLeft: "auto", opacity: 0.8, fontSize: 12 }}>
          Last refresh: {refreshAt || "-"}
        </div>
      </div>

      {error ? (
        <div style={{ marginTop: 12, padding: 10, border: "1px solid #c98787", background: "#fee2e2" }}>{error}</div>
      ) : null}

      <div
        style={{
          marginTop: 14,
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
          gap: 12,
        }}
      >
        <div style={CARD_STYLE}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <b>Submissions Metrics</b>
            <StatusBadge level={submissionsLevel} />
          </div>
          <div style={{ marginTop: 10, display: "grid", rowGap: 6 }}>
            <div>Total submissions: <b>{submissions?.total_submissions ?? "-"}</b></div>
            <div>Pending: <b>{submissions?.pending_count ?? "-"}</b></div>
            <div>Validated OK: <b>{submissions?.validated_ok_count ?? "-"}</b></div>
            <div>Validated Failed: <b>{submissions?.validated_failed_count ?? "-"}</b></div>
          </div>
        </div>

        <div style={CARD_STYLE}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <b>LRN Status</b>
            <StatusBadge level={lrnLevel} />
          </div>
          <div style={{ marginTop: 10, display: "grid", rowGap: 6 }}>
            <div>Current year: <b>{lrn?.current_year ?? "-"}</b></div>
            <div>Current user_code: <b>{lrn?.current_user_code ?? "-"}</b></div>
            <div>Last seq: <b>{lrn?.last_seq ?? "-"}</b></div>
            <div>Total allocated this year: <b>{lrn?.total_allocated_this_year ?? "-"}</b></div>
          </div>
        </div>
      </div>

      <div style={{ ...CARD_STYLE, marginTop: 12 }}>
        <b>By transport</b>
        <div style={{ marginTop: 8, display: "grid", rowGap: 6 }}>
          {Object.entries(submissions?.by_transport || {}).length === 0 ? (
            <div style={{ opacity: 0.8 }}>No transport data.</div>
          ) : (
            Object.entries(submissions.by_transport).map(([transport, stats]) => (
              <div key={transport}>
                <b>{transport}</b>: total {stats.total}, pending {stats.pending}, ok {stats.validated_ok}, failed{" "}
                {stats.validated_failed}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
