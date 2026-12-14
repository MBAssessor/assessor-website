import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { createDraft, uploadDraftFiles } from "../../api/orderDrafts";

function formatUploadError(err) {
  if (!err) return "Unknown error";
  const detail = err.detail?.detail ?? err.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") return JSON.stringify(detail);
  return err.message || "Request failed";
}

export default function DraftCreate() {
  const navigate = useNavigate();
  const [clientId, setClientId] = useState("");
  const [files, setFiles] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function onSubmit() {
    setError("");
    setMessage("");

    const parsedClientId = Number(clientId);
    if (!Number.isFinite(parsedClientId) || parsedClientId <= 0) {
      setError("Valid client_id is required.");
      return;
    }
    if (!files.length) {
      setError("Please select at least one file.");
      return;
    }

    setLoading(true);
    try {
      const created = await createDraft({ client_id: parsedClientId });
      await uploadDraftFiles(created.draft_id, files);
      setMessage(`Juodraštis #${created.draft_id} sukurtas. Failai perduoti saugos patikrai ir nuskaitymui.`);
      navigate(`/drafts/${created.draft_id}`);
    } catch (err) {
      setError(formatUploadError(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Link to="/drafts">Back to drafts</Link>
      </div>
      <h1 style={{ marginBottom: 12 }}>New Draft</h1>

      <div style={{ display: "grid", gap: 12, maxWidth: 560 }}>
        <label>
          Client ID
          <input
            type="number"
            value={clientId}
            onChange={(e) => setClientId(e.target.value)}
            placeholder="client_id"
            style={{ width: "100%", marginTop: 4, padding: "8px 10px", borderRadius: 8 }}
          />
        </label>

        <label>
          Files
          <input
            type="file"
            multiple
            onChange={(e) => setFiles(Array.from(e.target.files || []))}
            style={{ display: "block", marginTop: 4 }}
          />
        </label>

        <button
          onClick={onSubmit}
          disabled={loading}
          style={{ width: 160, padding: "8px 12px", borderRadius: 8 }}
        >
          {loading ? "Uploading..." : "Create & Upload"}
        </button>

        {error ? <div style={{ color: "#991b1b" }}>{error}</div> : null}
        {message ? <div style={{ color: "#166534" }}>{message}</div> : null}
      </div>
    </div>
  );
}
