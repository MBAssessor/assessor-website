import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api";

export default function ProjectsList() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const [title, setTitle] = useState("");
  const [status, setStatus] = useState("new");
  const [creating, setCreating] = useState(false);

  async function load() {
    setErr("");
    setLoading(true);
    try {
      const data = await api("/api/projects");
      setItems(Array.isArray(data) ? data : []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  const visibleItems = items.filter(
    (p) => p.title !== "string" || p.status !== "string"
  );

  async function createProject(e) {
    e.preventDefault();
    if (!title.trim()) return;

    setCreating(true);
    setErr("");
    try {
      await api("/api/projects", {
        method: "POST",
        body: JSON.stringify({ title: title.trim(), status }),
      });
      setTitle("");
      await load();
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setCreating(false);
    }
  }

  return (
    <div style={{ fontFamily: "Arial", padding: 24, maxWidth: 900 }}>
      <h1>Projects</h1>

      <form onSubmit={createProject} style={{ marginTop: 12, padding: 12, border: "1px solid #ccc" }}>
        <b>Create project</b>
        <div style={{ marginTop: 10, display: "flex", gap: 10 }}>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Title"
            style={{ flex: 1, padding: 10 }}
          />
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            style={{ padding: 10 }}
          >
            <option value="new">new</option>
            <option value="active">active</option>
            <option value="done">done</option>
          </select>
          <button type="submit" disabled={creating} style={{ padding: "10px 14px" }}>
            {creating ? "Creating..." : "Create"}
          </button>
        </div>
      </form>

      <div style={{ marginTop: 16 }}>
        <button onClick={load} disabled={loading} style={{ padding: "8px 12px" }}>
          Refresh
        </button>
      </div>

      {loading && <div style={{ marginTop: 12 }}>Loading...</div>}

      {!loading && !err && items.length === 0 && (
        <div style={{ marginTop: 12, opacity: 0.8 }}>No projects yet.</div>
      )}

      {err && (
        <div style={{ marginTop: 12, padding: 12, border: "1px solid #ccc" }}>
          <b>Error:</b> {err}
        </div>
      )}

      {!loading && visibleItems.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 12, border: "1px solid #ccc" }}>
          <table className="wa-table" width="100%" cellPadding="10">
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid #ccc" }}>
                <th>Title</th>
                <th className="wa-col-type wa-nowrap">Status</th>
                <th className="wa-col-created wa-nowrap">Created</th>
                <th className="wa-col-open wa-cell-right wa-nowrap">Open</th>
              </tr>
            </thead>
            <tbody>
              {visibleItems.map((p) => (
                <tr key={p.id} style={{ borderBottom: "1px solid #eee" }}>
                  <td>{p.title ?? "-"}</td>
                  <td className="wa-col-type wa-nowrap">{p.status ?? "-"}</td>
                  <td className="wa-col-created wa-nowrap">{p.created_at ? String(p.created_at) : "-"}</td>
                  <td className="wa-col-open wa-cell-right wa-nowrap">
                    <div className="wa-actions">
                      <Link to={`/projects/${p.id}`}>Open</Link>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
