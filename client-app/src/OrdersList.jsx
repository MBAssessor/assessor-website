import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api";
import { useAuth } from "./auth";
import { getStatusUi } from "./orderStatusUi";
import { getNeedsAttention } from "./orderTasksUi";

function formatDateTime(val) {
  if (!val) return "";
  const d = new Date(val);
  if (Number.isNaN(d.getTime())) return String(val);
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}`;
}

export default function OrdersList() {
  const { me } = useAuth();
  const isClient = me && me.role_name === "client";
  const [orders, setOrders] = useState([]);
  const [title, setTitle] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [needsAttentionOnly, setNeedsAttentionOnly] = useState(false);

  const load = useCallback(
    async (nextStatus = statusFilter) => {
      setErr("");
      setLoading(true);
      try {
        const qs = nextStatus ? `?status=${encodeURIComponent(nextStatus)}` : "";
        const data = await api(`/api/orders${qs}`);
        setOrders(data);
      } catch (e) {
        setErr(String(e?.message || e));
      } finally {
        setLoading(false);
      }
    },
    [statusFilter]
  );

  async function create(e) {
    e.preventDefault();
    setErr("");
    const t = title.trim();
    if (!t) return;

    try {
      await api("/api/orders", {
        method: "POST",
        body: JSON.stringify({ title: t }),
      });
      setTitle("");
      await load();
    } catch (e) {
      setErr(String(e?.message || e));
    }
  }

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div style={{ padding: 16, maxWidth: 1400, background: "#f2f5f7", color: "#202a30", minHeight: "100vh" }}>
      <h2 style={{ marginTop: 0 }}>Orders</h2>

      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
        <strong style={{ marginRight: 6 }}>Filter:</strong>

        <button type="button" onClick={() => { setStatusFilter(""); load(""); }} style={{ padding: "8px 10px" }}>
          All
        </button>
        <button type="button" onClick={() => { setStatusFilter("new"); load("new"); }} style={{ padding: "8px 10px" }}>
          New
        </button>
        <button type="button" onClick={() => { setStatusFilter("in_review"); load("in_review"); }} style={{ padding: "8px 10px" }}>
          In review
        </button>
        <button type="button" onClick={() => { setStatusFilter("waiting_client"); load("waiting_client"); }} style={{ padding: "8px 10px" }}>
          Waiting client
        </button>
        <button type="button" onClick={() => { setStatusFilter("submitted"); load("submitted"); }} style={{ padding: "8px 10px" }}>
          Submitted
        </button>
        <button type="button" onClick={() => { setStatusFilter("done"); load("done"); }} style={{ padding: "8px 10px" }}>
          Done
        </button>
        <button
          type="button"
          onClick={() => setNeedsAttentionOnly((v) => !v)}
          style={{
            padding: "8px 10px",
            border: "1px solid #b45309",
            background: needsAttentionOnly ? "#f59e0b" : "#e9ecee",
            color: needsAttentionOnly ? "#202a30" : "#854d0e",
            fontWeight: 700,
          }}
        >
          Needs attention
        </button>

        <div style={{ marginLeft: 10 }}>
          <select
            value={statusFilter}
            onChange={(e) => {
              const v = e.target.value;
              setStatusFilter(v);
              load(v);
            }}
            style={{ padding: 8 }}
          >
            <option value="">All statuses</option>
            <option value="new">new</option>
            <option value="in_review">in_review</option>
            <option value="prepared">prepared</option>
            <option value="waiting_client">waiting_client</option>
            <option value="submitted">submitted</option>
            <option value="released">released</option>
            <option value="done">done</option>
          </select>
        </div>
        <div style={{ marginLeft: 6, opacity: 0.8, fontSize: 12 }}>
          Needs attention: {orders.filter(getNeedsAttention).length}
        </div>
      </div>

      {!isClient ? (
        <form onSubmit={create} style={{ display: "flex", gap: 8, marginBottom: 16 }}>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Order title..."
            style={{ flex: 1, padding: 10 }}
          />
          <button type="submit" style={{ padding: "10px 14px" }}>
            Create
          </button>
          <button type="button" onClick={load} style={{ padding: "10px 14px" }}>
            Refresh
          </button>
        </form>
      ) : (
        <div style={{ marginBottom: 16, opacity: 0.85 }}>
          Naują užsakymą sukuria Assessor komanda. Jūs galite peržiūrėti užsakymus ir atsidarę užsakymą — įkelti dokumentus.
          <div style={{ marginTop: 8 }}>
            <button type="button" onClick={load} style={{ padding: "10px 14px" }}>
              Refresh
            </button>
          </div>
        </div>
      )}

      {err ? (
        <div style={{ padding: 12, background: "#ffecec", border: "1px solid #f5b5b5", marginBottom: 12 }}>
          {err}
        </div>
      ) : null}

      {loading ? (
        <div>Loading...</div>
      ) : (
        <div className="table-scroll">
          <table className="wa-table" width="100%" cellPadding="10">
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", color: "#26343c" }}>
                <th className="wa-col-id wa-nowrap">ID</th>
                <th className="wa-nowrap">Order No</th>
                <th>Title</th>
                <th>Status</th>
                <th className="wa-col-created wa-nowrap">Created At</th>
              </tr>
            </thead>
            <tbody>
              {(needsAttentionOnly ? orders.filter(getNeedsAttention) : orders).map((o) => {
                const needsAttention = getNeedsAttention(o);
                const statusUi = getStatusUi(o.status);
                return (
                <tr
                  key={o.id}
                  style={{
                    borderBottom: "1px solid #aeb8bf",
                    background: needsAttention ? "#fef3c7" : "transparent",
                  }}
                >
                  <td className="wa-col-id wa-nowrap">{o.id}</td>
                  <td className="wa-nowrap"><Link to={`/orders/${o.id}`}>4.1. Atidaryti užsakymą {o.order_no}</Link></td>
                  <td>{o.title}</td>
                  <td>
                    <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                      {needsAttention ? (
                        <span
                          style={{
                            padding: "2px 8px",
                            borderRadius: 999,
                            fontSize: 11,
                            fontWeight: 800,
                            background: "#f97316",
                            color: "#202a30",
                            border: "1px solid #b45309",
                          }}
                        >
                          Needs attention
                        </span>
                      ) : null}
                      <span
                        style={{
                          padding: "2px 8px",
                          borderRadius: 999,
                          fontSize: 12,
                          fontWeight: 700,
                          background: statusUi.badgeBg,
                          color: statusUi.badgeFg,
                          border: `1px solid ${statusUi.badgeBorder}`,
                        }}
                      >
                        {statusUi.label}
                      </span>
                    </div>
                  </td>
                  <td className="wa-col-created wa-nowrap" style={{ opacity: 0.8 }}>{formatDateTime(o.created_at)}</td>
                </tr>
              );
              })}
              {(needsAttentionOnly ? orders.filter(getNeedsAttention) : orders).length === 0 ? (
                <tr>
                  <td colSpan="5" style={{ opacity: 0.7 }}>
                    No orders yet.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
