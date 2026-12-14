import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "./api";

export default function ProjectDetail() {
  const { id } = useParams();
  const [item, setItem] = useState(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  async function load() {
    setErr("");
    setLoading(true);
    try {
      const data = await api(`/api/projects/${id}`);
      setItem(data);
    } catch (e) {
      setErr(e.message);
      setItem(null);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  return (
    <div style={{ fontFamily: "Arial", padding: 24, maxWidth: 900 }}>
      <div style={{ marginBottom: 12 }}>
        <Link to="/projects"> Back</Link>
      </div>

      <h1>Project #{id}</h1>

      {loading && <div style={{ marginTop: 12 }}>Loading...</div>}

      {err && (
        <div style={{ marginTop: 12, padding: 12, border: "1px solid #ccc" }}>
          <b>Error:</b> {err}
        </div>
      )}

      {!loading && !err && item && (
        <div style={{ marginTop: 12, padding: 12, border: "1px solid #ccc" }}>
          <div><b>Title:</b> {item.title ?? "-"}</div>
          <div style={{ marginTop: 6 }}><b>Status:</b> {item.status ?? "-"}</div>
          <div style={{ marginTop: 6 }}><b>Client ID:</b> {item.client_id ?? "-"}</div>
          <div style={{ marginTop: 6 }}><b>Created:</b> {item.created_at ? String(item.created_at) : "-"}</div>
        </div>
      )}
    </div>
  );
}
