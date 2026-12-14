import React, { useEffect, useState } from "react";
import { api } from "./api";
import BapCertificateWizard from "./BapCertificateWizard";

// Download INF file handler
const handleDownloadInf = async (requestId) => {
  const res = await fetch(`/api/admin/bap-cert-requests/${requestId}/artifacts/windows-inf/download`, {
    credentials: "include"
  });

  if (!res.ok) {
    alert("Klaida atsisiunčiant INF");
    return;
  }

  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);

  const a = document.createElement("a");
  a.href = url;
  a.download = `bap_cert_${requestId}.inf`;
  a.click();

  window.URL.revokeObjectURL(url);
};

// Generate certreq command
const certreqCommand = (requestId) => `certreq -new "$env:USERPROFILE\\Downloads\\bap_cert_${requestId}.inf" "$env:USERPROFILE\\Downloads\\bap_cert_${requestId}.csr"`;

// Copy to clipboard
const copyCommand = (text) => {
  navigator.clipboard.writeText(text);
  alert("Komanda nukopijuota");
};

export default function BapCertificatesPage() {
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [wizardRequestId, setWizardRequestId] = useState(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ first_name: "", last_name: "", email: "" });

  async function createRequest(event) {
    event.preventDefault();
    setCreating(true);
    setErr("");
    try {
      const first_name = form.first_name.trim();
      const last_name = form.last_name.trim();
      const created = await api("/api/admin/bap-cert-requests", {
        method: "POST",
        body: JSON.stringify({ first_name, last_name, full_name: `${first_name} ${last_name}`,
          email: form.email.trim(), generator_mode: "windows_inf" }),
      });
      await load();
      setWizardRequestId(created.id);
      setForm({ first_name: "", last_name: "", email: "" });
    } catch (error) {
      setErr(error.message);
    } finally {
      setCreating(false);
    }
  }

  async function load() {
    setErr("");
    setLoading(true);
    try {
      const data = await api("/api/admin/bap-cert-requests");
      setRequests(Array.isArray(data?.items) ? data.items : []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  return (
    <div style={{ fontFamily: "Arial", padding: 24, maxWidth: 1200 }}>
      <h1>Sertifikatų Prašymai (BAP)</h1>
      <form onSubmit={createRequest} style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}>
        {[["first_name", "Vardas"], ["last_name", "Pavardė"], ["email", "El. paštas"]].map(([key, label]) => (
          <label key={key}>{label}<br />
            <input required type={key === "email" ? "email" : "text"} value={form[key]}
              onChange={(event) => setForm({ ...form, [key]: event.target.value })} disabled={creating} />
          </label>
        ))}
        <button type="submit" disabled={creating}>{creating ? "Kuriama..." : "Sukurti prašymą"}</button>
      </form>

      <div style={{ marginTop: 16 }}>
        <button onClick={load} disabled={loading} style={{ padding: "8px 12px" }}>
          Atnaujinti
        </button>
        <div style={{ marginTop: 12, padding: 12, backgroundColor: "#e9f7ff", borderRadius: 8, border: "1px solid #b6e0fe", color: "#055160" }}>
          <strong>Pagrindinis darbo kelias:</strong> naudokite sertifikato vedlį, o tiesioginės bazinės priemonės yra pagalbinės.
        </div>
      </div>

      {loading && <div style={{ marginTop: 12 }}>Kraunasi...</div>}

      {!loading && !err && requests.length === 0 && (
        <div style={{ marginTop: 12, opacity: 0.8 }}>Prašymų nėra.</div>
      )}

      {err && (
        <div style={{ marginTop: 12, padding: 12, border: "1px solid #ccc", backgroundColor: "#fee", color: "#842029" }}>
          <b>Klaida:</b> {err}
        </div>
      )}

      {!loading && requests.length > 0 && (
        <table style={{ marginTop: 16, width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr style={{ borderBottom: "2px solid #ccc", backgroundColor: "#f5f5f5", color: "#212529" }}>
              <th style={{ padding: 12, textAlign: "left" }}>ID</th>
              <th style={{ padding: 12, textAlign: "left" }}>Vardas</th>
              <th style={{ padding: 12, textAlign: "left" }}>El. paštas</th>
              <th style={{ padding: 12, textAlign: "left" }}>Režimas</th>
              <th style={{ padding: 12, textAlign: "left" }}>Statusas</th>
              <th style={{ padding: 12, textAlign: "center" }}>Veiksmai</th>
            </tr>
          </thead>
          <tbody>
            {requests.map((req) => (
              <tr key={req.id} style={{ borderBottom: "1px solid #ddd" }}>
                <td style={{ padding: 12 }}>{req.id}</td>
                <td style={{ padding: 12 }}>{req.full_name}</td>
                <td style={{ padding: 12 }}>{req.email}</td>
                <td style={{ padding: 12 }}>{req.generator_mode}</td>
                <td style={{ padding: 12 }}>{req.status}</td>
                <td style={{ padding: 12, textAlign: "center" }}>
                  {req.generator_mode === "windows_inf" && (
                    <button
                      onClick={() => handleDownloadInf(req.id)}
                      style={{
                        padding: "6px 12px",
                        backgroundColor: "#6c757d",
                        color: "white",
                        border: "none",
                        borderRadius: "4px",
                        cursor: "pointer",
                        opacity: 0.95,
                      }}
                    >
                      📥 INF (pagalbinis)
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {/* Expandable details section */}
      <div style={{ marginTop: 32 }}>
        <h2>Apdorojimas pagal žingsnius</h2>
        {!loading && requests.length > 0 && (
          <div>
            {requests.map((req) => (
              <div
                key={`detail-${req.id}`}
                style={{
                  marginTop: 20,
                  padding: 16,
                  border: "1px solid #ddd",
                  borderRadius: "8px",
                  backgroundColor: "#f9f9f9",
                  color: "#212529",
                }}
              >
                <h3>{req.full_name} (ID: {req.id})</h3>

                <div style={{ marginBottom: 16 }}>
                  <button
                    onClick={() => setWizardRequestId(req.id)}
                    style={{
                      padding: "12px 24px",
                      backgroundColor: "#007bff",
                      color: "white",
                      border: "none",
                      borderRadius: 4,
                      cursor: "pointer",
                      fontSize: "16px",
                      fontWeight: "bold"
                    }}
                  >
                    🚀 Paruošti sertifikatą (Vedlys)
                  </button>
                </div>

                {req.generator_mode === "windows_inf" && (
                  <>
                    <div
                      style={{
                        marginTop: 12,
                        padding: 12,
                        backgroundColor: "#e8f0ff",
                        color: "#213547",
                        borderLeft: "4px solid #4b6cb7",
                        borderRadius: "4px",
                      }}
                    >
                      <h4>📋 Pagalbinės priemonės (vedlys yra pagrindinė)</h4>
                      <p style={{ margin: 0 }}>
                        Jei norite tiesiogiai parsisiųsti INF ar kopijuoti komandą, šios parinktys yra pagalbinės. Pagrindinis kelias yra atidaryti vedlį.
                      </p>
                    </div>

                    <div style={{ marginTop: 12 }}>
                      <button
                        onClick={() => handleDownloadInf(req.id)}
                        style={{
                          padding: "10px 16px",
                          backgroundColor: "#6c757d",
                          color: "white",
                          border: "none",
                          borderRadius: "4px",
                          cursor: "pointer",
                          fontSize: "14px",
                          fontWeight: "bold",
                        }}
                      >
                        📥 INF (pagalbinis)
                      </button>
                    </div>

                    <div style={{ marginTop: 16 }}>
                      <p style={{ marginBottom: 8, fontWeight: "bold" }}>
                        Windows PowerShell komanda (INF turi būti Downloads aplanke):
                      </p>
                      <pre
                        style={{
                          backgroundColor: "#1e1e1e",
                          color: "#00ff00",
                          padding: 12,
                          borderRadius: "4px",
                          overflow: "auto",
                          fontFamily: "monospace",
                        }}
                      >
                        {certreqCommand(req.id)}
                      </pre>
                    </div>

                    <div style={{ marginTop: 12 }}>
                      <button
                        onClick={() => copyCommand(certreqCommand(req.id))}
                        style={{
                          padding: "8px 14px",
                          backgroundColor: "#6c757d",
                          color: "white",
                          border: "none",
                          borderRadius: "4px",
                          cursor: "pointer",
                          fontSize: "14px",
                        }}
                      >
                        📋 Kopijuoti komandą (pagalbinis)
                      </button>
                    </div>

                    <div
                      style={{
                        marginTop: 16,
                        padding: 12,
                        backgroundColor: "#fff3cd",
                        color: "#664d03",
                        borderLeft: "4px solid #ffc107",
                        borderRadius: "4px",
                      }}
                    >
                      <p style={{ margin: 0, fontSize: "12px" }}>
                        ℹ️ Private key generuojamas Jūsų kompiuteryje, ne serveryje. Serveris negrąžina privataus rakto.
                      </p>
                    </div>
                  </>
                )}

                {req.generator_mode !== "windows_inf" && (
                  <div style={{ marginTop: 12, opacity: 0.6 }}>
                    Šios sertifikato prašymo tipas ({req.generator_mode}) nėra windows_inf režime.
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Certificate Setup Wizard */}
      {wizardRequestId && (
        <BapCertificateWizard
          requestId={wizardRequestId}
          onClose={() => setWizardRequestId(null)}
        />
      )}
    </div>
  );
}
