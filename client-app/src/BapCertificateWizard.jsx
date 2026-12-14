import React, { useEffect, useState, useRef } from "react";
import { getBapCertSetupWizard, interpretApiError } from "./api";
import BapTestLogin from './BapTestLogin';

const steps = ["generate_inf", "upload_csr", "upload_crt", "ready"];

const BapCertificateWizard = ({ requestId, onClose }) => {
  const [wizard, setWizard] = useState(null);
  const wizardRef = useRef(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [refreshError, setRefreshError] = useState(null);
  const [actionLoading, setActionLoading] = useState(false);

  useEffect(() => {
    loadWizard();
    const interval = setInterval(loadWizard, 3000);
    return () => clearInterval(interval);
  }, [requestId]);

  const normalizeApiError = (err) => interpretApiError(err);

  const parseFetchError = async (res) => {
    let detail = null;
    try {
      const payload = await res.json();
      detail = payload?.detail !== undefined ? payload.detail : payload;
    } catch {
      detail = null;
    }

    const err = new Error(res.statusText || "HTTP error");
    err.status = res.status;
    err.detail = detail;
    if (detail && typeof detail.message === "string") err.message = detail.message;
    return err;
  };

  const clearError = () => setError(null);
  const clearRefreshError = () => setRefreshError(null);

  const loadWizard = async () => {
    try {
      if (!wizardRef.current) setLoading(true);
      const data = await getBapCertSetupWizard(requestId);
      setWizard(data);
      wizardRef.current = data;
      setRefreshError(null);
    } catch (err) {
      const parsedError = normalizeApiError(err);
      if (wizardRef.current) {
        setRefreshError({
          ...parsedError,
          message: parsedError.message || "Nepavyko atnaujinti vedlio būsenos.",
          hint: parsedError.hint || "Paskutinė žinoma būklė palikta. Bandykite dar kartą.",
        });
      } else {
        setError(parsedError);
      }
    } finally {
      setLoading(false);
    }
  };

  const downloadArtifact = async (artifactName, filename) => {
    clearError();
    try {
      const res = await fetch(`/api/admin/bap-cert-requests/${requestId}/artifacts/${artifactName}`, {
        credentials: "include"
      });
      if (!res.ok) {
        const err = await parseFetchError(res);
        setError(normalizeApiError(err));
        return;
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(normalizeApiError(err));
    }
  };

  const downloadInf = async () => {
    clearError();
    setActionLoading(true);
    try {
      const res = await fetch(`/api/admin/bap-cert-requests/${requestId}/artifacts/windows-inf/download`, {
        credentials: "include"
      });
      if (!res.ok) {
        const err = await parseFetchError(res);
        setError(normalizeApiError(err));
        return;
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `bap_cert_${requestId}.inf`;
      a.click();
      window.URL.revokeObjectURL(url);
      await loadWizard();
    } catch (err) {
      setError(normalizeApiError(err));
    } finally {
      setActionLoading(false);
    }
  };

  const copyToClipboard = (text) => {
    navigator.clipboard.writeText(text);
  };

  const uploadCSR = async (file) => {
    clearError();
    setActionLoading(true);
    try {
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch(`/api/admin/bap-cert-requests/${requestId}/upload-csr`, {
        method: "POST",
        body: formData,
        credentials: "include"
      });

      if (!res.ok) {
        const err = await parseFetchError(res);
        setError(normalizeApiError(err));
        return;
      }
    } catch (err) {
      setError(normalizeApiError(err));
    } finally {
      setActionLoading(false);
    }
  };

  const uploadCRT = async (file) => {
    clearError();
    setActionLoading(true);
    try {
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch(`/api/admin/bap-cert-requests/${requestId}/upload-crt`, {
        method: "POST",
        body: formData,
        credentials: "include"
      });

      if (!res.ok) {
        const err = await parseFetchError(res);
        setError(normalizeApiError(err));
        return;
      }
    } catch (err) {
      setError(normalizeApiError(err));
    } finally {
      setActionLoading(false);
    }
  };

  const handleCSRUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (!/\.(req|csr|pem)$/i.test(file.name)) {
      setError({
        code: "INVALID_CSR_FILE",
        message: file.name.toLowerCase().endsWith(".inf")
          ? "Pasirinkote INF instrukcijų failą. Šiame žingsnyje reikia CSR užklausos (.csr)."
          : "Pasirinkite CSR užklausos failą (.csr; senos .req ir .pem taip pat priimamos).",
        hint: "Kompiuteryje paleiskite certreq -new su atsisiųstu INF failu, tada įkelkite sukurtą .csr failą.",
      });
      e.target.value = "";
      return;
    }
    await uploadCSR(file);
    await loadWizard();
  };

  const handleCRTUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (!/\.(cer|crt|pem)$/i.test(file.name)) {
      setError({ code: "INVALID_CRT_FILE", message: "Pasirinkite išduotą sertifikatą (.cer, .crt arba .pem).",
        hint: "CSR (.csr) yra užklausa. Šiame žingsnyje reikia pagal ją išduoto sertifikato; failo pervadinti neužtenka." });
      e.target.value = "";
      return;
    }
    await uploadCRT(file);
    await loadWizard();
  };

  const getCertreqCommand = () => `certreq -new "$env:USERPROFILE\\Downloads\\bap_cert_${requestId}.inf" "$env:USERPROFILE\\Downloads\\bap_cert_${requestId}.csr"`;

  const copyCommand = (text) => {
    navigator.clipboard.writeText(text);
  };

  const downloadScript = (content, filename) => {
    const blob = new Blob([content], { type: "text/plain" });
    const url = window.URL.createObjectURL(blob);

    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();

    window.URL.revokeObjectURL(url);
  };

  const downloadBundle = async () => {
    clearError();
    try {
      const res = await fetch(`/api/admin/bap-cert-requests/${requestId}/bundle`, {
        credentials: "include",
      });

      if (!res.ok) {
        const err = await parseFetchError(res);
        setError(normalizeApiError(err));
        return;
      }

      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `bap_cert_${requestId}_bundle.zip`;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(normalizeApiError(err));
    }
  };

  const renderErrorPanel = () => {
    if (!error) return null;

    const code = error.code ? <div style={{ fontWeight: 600, marginBottom: 8 }}>Kodas: {error.code}</div> : null;
    const hint = error.hint ? <div style={{ marginBottom: 8 }}>• Patarimas: {error.hint}</div> : null;
    const fields = Array.isArray(error.fields) ? (
      <div style={{ marginTop: 10 }}>
        <div style={{ fontWeight: 600 }}>Laukai:</div>
        <ul style={{ marginTop: 8, marginBottom: 0, paddingLeft: 18 }}>
          {error.fields.map((field, index) => (
            <li key={index} style={{ marginBottom: 4 }}>
              {field}
            </li>
          ))}
        </ul>
      </div>
    ) : null;
    const mismatches = Array.isArray(error.mismatches) && error.mismatches.length > 0 ? (
      <div style={{ marginTop: 10 }}>
        <div style={{ fontWeight: 600 }}>Detalės:</div>
        <ul style={{ marginTop: 8, marginBottom: 0, paddingLeft: 18 }}>
          {error.mismatches.map((item, index) => (
            <li key={index} style={{ marginBottom: 4 }}>
              {item.field}: tikėtasi „{item.expected}“, gauta „{item.actual}“
            </li>
          ))}
        </ul>
      </div>
    ) : null;

    return (
      <div style={{ marginBottom: 20, padding: 18, backgroundColor: "#fff1f0", border: "1px solid #f5c2c7", borderRadius: 10, color: "#842029" }}>
        <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 10 }}>🔴 Klaida: {error.message || "Įvyko klaida"}</div>
        {code}
        {hint}
        {fields}
        {mismatches}
      </div>
    );
  };

  const renderStatusBar = () => {
    if (!wizard.last_event) return null;

    const eventLabels = {
      "bap_user_cert.inf_generated": "INF sugeneruotas",
      "bap_user_cert.csr_uploaded": "CSR įkeltas",
      "bap_user_cert.crt_uploaded": "CRT įkeltas",
    };

    const label = eventLabels[wizard.last_event] || wizard.last_event;
    const time = wizard.last_event_at ? new Date(wizard.last_event_at).toLocaleTimeString("lt-LT", { hour: "2-digit", minute: "2-digit" }) : "";

    return (
      <div style={{ marginBottom: 16, padding: 12, backgroundColor: "#e7f3ff", borderRadius: 8, border: "1px solid #b6e0fe", color: "#055160" }}>
        <strong>Paskutinis veiksmas:</strong> {label} {time && `(${time})`}
      </div>
    );
  };

  const renderActivityLog = () => {
    const activities = [];
    if (wizard.files.inf_available) activities.push("✔ INF sugeneruotas");
    if (wizard.files.csr_uploaded) activities.push("✔ CSR įkeltas");
    if (wizard.files.crt_uploaded) activities.push("✔ CRT įkeltas");

    if (!activities.length) return null;

    return (
      <div style={{ marginBottom: 16, padding: 12, backgroundColor: "#f8f9fa", borderRadius: 8, border: "1px solid #dee2e6" }}>
        <div style={{ fontWeight: 600, marginBottom: 8 }}>🟢 Activity log (mini)</div>
        {activities.map((activity, index) => (
          <div key={index} style={{ marginBottom: 4 }}>{activity}</div>
        ))}
      </div>
    );
  };

  const renderActionLoading = () => {
    if (!actionLoading) return null;

    return (
      <div style={{ marginBottom: 16, padding: 12, backgroundColor: "#fff3cd", borderRadius: 8, border: "1px solid #ffeeba", color: "#664d03" }}>
        <strong>⏳ Vykdomas veiksmas...</strong>
      </div>
    );
  };

  const renderRefreshWarning = () => {
    if (!refreshError) return null;

    return (
      <div style={{ marginBottom: 20, padding: 18, backgroundColor: "#fff3cd", border: "1px solid #ffeeba", borderRadius: 10, color: "#664d03" }}>
        <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 10 }}>⚠️ Nepavyko atnaujinti vedlio būsenos</div>
        <div style={{ marginBottom: 8 }}>{refreshError.message || "Nepavyko atnaujinti."}</div>
        <div style={{ marginBottom: 12 }}>{refreshError.hint || "Paskutinė sėkminga būsena palikta."}</div>
        <button
          onClick={loadWizard}
          style={{ padding: "10px 16px", backgroundColor: "#664d03", color: "white", border: "none", borderRadius: 6, cursor: "pointer" }}
        >
          Bandyk dar kartą
        </button>
      </div>
    );
  };

  const getWindowsScript = () => `@echo off

cd /d "%~dp0"

if not exist "bap_cert_${requestId}.inf" (

  echo Download bap_cert_${requestId}.inf into this folder first.

  pause

  exit /b 1

)

if exist "bap_cert_${requestId}.csr" (

  echo CSR already exists. Check it before generating a new key.

  pause

  exit /b 1

)

certreq -new "bap_cert_${requestId}.inf" "bap_cert_${requestId}.csr"

if errorlevel 1 (

  echo Request creation failed.

) else (

  echo Upload bap_cert_${requestId}.csr to customs BAP.

)

pause

`;

  const stepLabels = {
    generate_inf: "Generuoti INF",
    upload_csr: "Įkelti CSR",
    upload_crt: "Įkelti CRT",
    ready: "Failai įkelti",
  };

  const currentStateLabel = stepLabels[wizard?.step] || wizard?.step;

  const disabledActionsByStep = {
    generate_inf: [
      { label: "CSR įkėlimas", reason: "Šis veiksmas bus aktyvus kitame žingsnyje." },
      { label: "CRT įkėlimas", reason: "Šis veiksmas bus aktyvus kitame žingsnyje." },
      { label: "Atsisiųsti ZIP paketą", reason: "ZIP bus pasiekiamas tik kai būsite pasiruošę." },
    ],
    upload_csr: [
      { label: "CRT įkėlimas", reason: "Šis veiksmas bus aktyvus tik po CSR įkėlimo." },
      { label: "Atsisiųsti ZIP paketą", reason: "ZIP galima tik po visų žingsnių." },
    ],
    upload_crt: [
      { label: "CSR įkėlimas", reason: "Šis veiksmas buvo aktyvus ankstesniame žingsnyje." },
      { label: "Atsisiųsti ZIP paketą", reason: "ZIP galima tik po visų žingsnių." },
    ],
    ready: [
      { label: "CSR įkėlimas", reason: "Srautas baigtas, šis žingsnis nebėra aktyvus." },
      { label: "CRT įkėlimas", reason: "Srautas baigtas, šis žingsnis nebėra aktyvus." },
    ],
  };

  const renderDisabledActions = (step) => {
    const disabled = disabledActionsByStep[step] || [];
    if (!disabled.length) return null;

    return (
      <div style={{ marginTop: 20, padding: 14, backgroundColor: "#f8f9fa", borderRadius: 10, border: "1px solid #dee2e6", color: "#495057" }}>
        <div style={{ fontWeight: 600, marginBottom: 10 }}>Neaktyvūs veiksmų blokai:</div>
        <ul style={{ margin: 0, paddingLeft: 20 }}>
          {disabled.map((item, index) => (
            <li key={index} style={{ marginBottom: 6 }}>
              <strong>{item.label}</strong> — {item.reason}
            </li>
          ))}
        </ul>
      </div>
    );
  };

  const renderStepSummary = () => (
    <div style={{ marginBottom: 18, padding: 16, borderRadius: 10, backgroundColor: "#ffffff", border: "1px solid #dee2e6" }}>
      <div style={{ marginBottom: 6 }}><strong>Būsena:</strong> {currentStateLabel}</div>
      <div><strong>Toliau:</strong> {wizard.step === "ready" ? "Paleiskite Windows diegimo ir patikros vedlį. Serveris vietinio įdiegimo automatiškai nemato." : "Atlikite žemiau nurodytą veiksmą."}</div>
    </div>
  );

  const renderGenerateInf = () => (
    <div style={{ padding: 20, backgroundColor: "#fff", borderRadius: 8, boxShadow: "0 1px 4px rgba(0,0,0,0.08)" }}>
      <h3>🔵 1. Paruošk sertifikato užklausą</h3>
      <p><strong>Rekomenduojama:</strong> atsisiųskite Windows vedlį, išskleiskite visą ZIP ir paleiskite <b>1_PARUOSTI.cmd</b>. Jis paruoš CSR jūsų dabartinio vartotojo aplinkoje.</p>
      <button onClick={downloadBundle} style={{ backgroundColor: "#0d6efd", color: "white" }}>Atsisiųsti Windows vedlį</button>
      <p>Gautą request.csr pateikite muitinės BAP. Po išdavimo paleiskite 2_IDIEGTI.cmd tame pačiame kompiuteryje. Rankinės priemonės pateiktos žemiau.</p>
      <ol style={{ marginTop: 16, paddingLeft: 18, color: "#212529" }}>
        <li style={{ marginBottom: 18 }}>
          <div style={{ marginBottom: 8 }}>Parsisiųsk INF failą</div>
          <button
            onClick={downloadInf}
            style={{ padding: "12px 18px", backgroundColor: "#0d6efd", color: "white", border: "none", borderRadius: 6, cursor: "pointer" }}
          >
            📥 Atsisiųsti INF
          </button>
        </li>

        <li style={{ marginBottom: 18 }}>
          <div style={{ marginBottom: 8 }}>Windows PowerShell komanda (INF turi būti Downloads aplanke):</div>
          <div
            style={{ marginBottom: 10, padding: 14, backgroundColor: "#f8f9fa", borderRadius: 8, fontFamily: "monospace", whiteSpace: "pre-wrap" }}
          >
            {getCertreqCommand()}
          </div>
          <button
            onClick={() => copyCommand(getCertreqCommand())}
            style={{ padding: "10px 16px", backgroundColor: "#6c757d", color: "white", border: "none", borderRadius: 6, cursor: "pointer" }}
          >
            📋 Kopijuoti komandą
          </button>
        </li>

        <li style={{ marginBottom: 18 }}>
          <div style={{ marginBottom: 8 }}>Arba atsisiųskite Windows skriptą į tą patį aplanką kaip INF:</div>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button
              onClick={() => downloadScript(getWindowsScript(), `generate_cert_${requestId}.bat`)}
              style={{ padding: "10px 16px", backgroundColor: "#f8f9fa", color: "#212529", border: "1px solid #ced4da", borderRadius: 6, cursor: "pointer" }}
            >
              📜 Windows: sukurti CSR
            </button>

          </div>
        </li>

        <li>
          <div>Įkelk gautą .csr failą žemiau</div>
        </li>
      </ol>
    </div>
  );

  const renderUploadCSR = () => (
    <div style={{ padding: 20, backgroundColor: "#fff", borderRadius: 8, boxShadow: "0 1px 4px rgba(0,0,0,0.08)" }}>
      <h3>🟡 2. Įkelk CSR (.csr)</h3>
      <p style={{ marginTop: 12 }}>Įkelkite .csr failą, sukurtą kompiuteryje su certreq. Atsisiųstas .inf yra instrukcijų failas, jo čia įkelti nereikia.</p>
      <p style={{ marginTop: 8, color: "#495057" }}>Atidarykite terminalą aplanke su INF failu ir paleiskite:</p>
      <pre style={{ padding: 12, backgroundColor: "#f8f9fa", color: "#212529", whiteSpace: "pre-wrap" }}>{getCertreqCommand()}</pre>
      <p style={{ color: "#495057" }}>Jei atsisiųsto failo pavadinime yra (1), (2) ar kitas numeris, komandoje įrašykite tikslų jo pavadinimą kabutėse.</p>
      <input key="csr-upload" type="file" accept=".req,.csr,.pem" disabled={actionLoading} onChange={handleCSRUpload} style={{ marginTop: 18 }} />
    </div>
  );

  const renderUploadCRT = () => (
    <div style={{ padding: 20, backgroundColor: "#fff", borderRadius: 8, boxShadow: "0 1px 4px rgba(0,0,0,0.08)" }}>
      <h3>🟡 3. Įkelk sertifikatą (.cer / .crt)</h3>
      <p style={{ marginTop: 12 }}>Tai pagal jūsų CSR užklausą muitinės BAP išduotas sertifikatas, paprastai sertifikatas.cer.</p>
      <ol style={{ paddingLeft: 22 }}>
        <li>Prisijunkite prie <a href="https://bap.lrmuitine.lt/" target="_blank" rel="noopener noreferrer">muitinės BAP</a> tinkamo asmens vardu.</li>
        <li>Profilis → Sertifikatai → Pridėti naują: pateikite tą patį kompiuteryje sukurtą .csr failą.</li>
        <li>BAP sugeneruotą sertifikatą (.crt arba .cer) atsisiųskite ir įkelkite čia.</li>
      </ol>
      <p>CSR įkėlimas į Web Assessor jo automatiškai nepateikia muitinei. Naujas nuolatinis BAP sertifikatas panaikina ankstesnio galiojimą.</p>
      <p style={{ color: "#495057" }}>Privatus raktas lieka vartotojo kompiuteryje. Čia įkelkite tik sertifikatą, ne privatų raktą ar PFX.</p>
      <input key="crt-upload" type="file" accept=".cer,.crt,.pem" disabled={actionLoading} onChange={handleCRTUpload} style={{ marginTop: 18 }} />
    </div>
  );

  const renderDone = () => (
    <div style={{ padding: 20, backgroundColor: "#e9f7ef", borderRadius: 8, boxShadow: "0 1px 4px rgba(0,0,0,0.08)" }}>
      <h3>4. Įdiegti ir patikrinti vartotojo kompiuteryje</h3>
      <p>Serveris saugo failus. Windows vedlys patikrins CSR ir sertifikato atitiktį, galiojimą ir įdiegimą prie dabartinio vartotojo privataus rakto.</p>
      <p style={{ marginTop: 12, marginBottom: 16 }}>Atsisiųskite paketą, išskleiskite visą ZIP ir paleiskite 2_IDIEGTI.cmd. Pakartotinei patikrai naudokite 3_PATIKRINTI.cmd. Administratoriaus teisės nereikalingos.</p>
      <button
        onClick={downloadBundle}
        style={{ padding: "12px 20px", backgroundColor: "#0d6efd", color: "white", border: "none", borderRadius: 6, cursor: "pointer" }}
      >
        📦 Atsisiųsti Windows diegimo vedlį
      </button>
      <div style={{ marginTop: 16, color: "#212529" }}>
        <div style={{ fontWeight: 600, marginBottom: 8 }}>ZIP faile:</div>
        <ul style={{ marginTop: 0, paddingLeft: 18 }}>
          <li>INF ir dabartinis CSR</li>
          <li>CRT / CER</li>
          <li>Paruošimo, įdiegimo ir patikros komandos</li>
          <li>README / instrukcijos</li>
        </ul>
      </div>
      <div style={{ marginTop: 16, color: "#495057" }}>
        👉 ZIP faile nėra privataus rakto. Sertifikatas naudojamas tik tavo kompiuteryje, o serveris privataus rakto nelaiko.
      </div>
    </div>
  );

  const renderStep = () => {
    switch (wizard.step) {
      case "generate_inf":
        return renderGenerateInf();
      case "upload_csr":
        return renderUploadCSR();
      case "upload_crt":
        return renderUploadCRT();
      case "ready":
        return renderDone();
      default:
        return <div>Nežinomas žingsnis</div>;
    }
  };

  if (loading && !wizard) {
    return <div style={{ padding: 20 }}>Kraunama...</div>;
  }

  if (!wizard) {
    return (
      <div style={{ padding: 20 }}>
        {renderErrorPanel()}
        <div>Duomenys nerasti</div>
      </div>
    );
  }

  const currentIndex = steps.indexOf(wizard.step);

  return (
    <div style={{ padding: 24, maxWidth: 900, margin: "0 auto", backgroundColor: "#f4f6f8", color: "#212529", borderRadius: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 24 }}>
        <div>
          <h2>Sertifikato nustatymo vedlys — prašymas Nr. {requestId}</h2>
          <p style={{ margin: 4, color: "#6c757d" }}>Vartotojo kompiuteris → CSR → muitinės BAP → CRT / CER → Web Assessor.</p>
        </div>
        <button onClick={onClose} style={{ padding: "10px 18px" }}>Uždaryti</button>
      </div>

      {renderStatusBar()}
      {renderActivityLog()}
      {renderActionLoading()}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 10, marginBottom: 22 }}>
        {steps.map((name, index) => {
          const isActive = index === currentIndex;
          const isComplete = index < currentIndex;
          return (
            <div key={name} style={{
              padding: 14,
              borderRadius: 10,
              backgroundColor: isActive ? "#0d6efd" : isComplete ? "#198754" : "#e9ecef",
              color: isActive || isComplete ? "white" : "#495057",
              textAlign: "center",
              fontWeight: isActive ? 700 : 500
            }}>
              {index + 1}. {stepLabels[name] || name.replace(/_/g, " ")}
            </div>
          );
        })}
      </div>

      <div style={{ marginBottom: 18, padding: 16, borderRadius: 10, backgroundColor: "#ffffff", border: "1px solid #dee2e6" }}>
        <div style={{ marginBottom: 6 }}><strong>Būsena:</strong> {currentStateLabel}</div>
        <div><strong>Toliau:</strong> {wizard.step === "ready" ? "Paleiskite Windows diegimo ir patikros vedlį. Serveris vietinio įdiegimo automatiškai nemato." : "Atlikite žemiau nurodytą veiksmą."}</div>
      </div>

      {renderRefreshWarning()}
      {renderErrorPanel()}
      {renderDisabledActions(wizard.step)}

      <div>{renderStep()}</div>
      <BapTestLogin key={requestId} requestId={requestId} />
    </div>
  );
};

export default BapCertificateWizard;
