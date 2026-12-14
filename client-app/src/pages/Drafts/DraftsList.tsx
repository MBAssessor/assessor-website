import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { listOrderDrafts } from "../../api/orderDrafts";

const STATUS_OPTIONS = ["", "draft", "confirmed", "rejected", "archived"];

export default function DraftsList() {
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);

  const loadDrafts = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await listOrderDrafts({
        status: status || undefined,
        limit: 50,
        offset: 0,
      });
      setItems(data.items || []);
      setTotal(data.total || 0);
    } catch (err) {
      setError(err?.message || "Failed to load drafts");
    } finally {
      setLoading(false);
    }
  }, [status]);

  useEffect(() => {
    loadDrafts();
  }, [loadDrafts]);

  return (
    <div>
      <h1 style={{ marginBottom: 12 }}>Drafts</h1>

      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 12 }}>
        <label htmlFor="drafts-status">Status:</label>
        <select
          id="drafts-status"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
          style={{ padding: "6px 8px", borderRadius: 6 }}
        >
          {STATUS_OPTIONS.map((opt) => (
            <option key={opt || "all"} value={opt}>
              {opt || "all"}
            </option>
          ))}
        </select>
        <button onClick={loadDrafts} style={{ padding: "6px 10px", borderRadius: 6 }}>
          Refresh
        </button>
      </div>

      {loading ? <div>Loading...</div> : null}
      {error ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{error}</div> : null}

      <div style={{ marginBottom: 8, opacity: 0.85 }}>Total: {total}</div>

      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>ID</th>
            <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>Inbound</th>
            <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>Status</th>
            <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>Updated</th>
            <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>Action</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>{item.id}</td>
              <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>
                {item.inbound_message_id ?? "-"}
              </td>
              <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>{item.status}</td>
              <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>{item.updated_at}</td>
              <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>
                <Link to={`/drafts/${item.id}`}>Open</Link>
              </td>
            </tr>
          ))}
          {!loading && items.length === 0 ? (
            <tr>
              <td colSpan={5} style={{ padding: "12px 6px", opacity: 0.8 }}>
                No drafts found.
              </td>
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  );
}
