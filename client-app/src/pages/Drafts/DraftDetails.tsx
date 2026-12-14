import "./DocumentPreparation.css";
import PreparationEvidencePanel from "./PreparationEvidencePanel";
import DocumentOcrReview from "./DocumentOcrReview";
import DocumentRegisterPanel from "./DocumentRegisterPanel";
import SavedDocumentRegister from "./SavedDocumentRegister";
import LinkedWorkingVersion from "./LinkedWorkingVersion";
import WorkingResultPanel from "./WorkingResultPanel";
import WorkingTextPanel from "./WorkingTextPanel";
import DocumentAutomationStatus from "./DocumentAutomationStatus";
import CorrespondenceWaiting from "./CorrespondenceWaiting";
import { canApplyAiSuggestions, validAiSuggestions } from '../../aiSuggestionReview.js';
import AttachmentPackagePanel from "./AttachmentPackagePanel";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  applyAiSuggestions,
  buildDeclarationAttachments,
  buildDeclarationDataset,
  buildDraftSummary,
  confirmOrderDraft,
  downloadDeclarationAttachments,
  downloadDeclarationXml,
  downloadDraftDocument,
  getAiSuggestions,
  getOrderDraft,
  previewDeclarationXml,
  reprocessDraft,
  reprocessDraftDocument,
  rejectOrderDraft,
} from "../../api/orderDrafts";

function formatError(err) {
  if (!err) return "Unknown error";
  const detail = err.detail?.detail || err.detail;
  if (err.status === 422 && detail?.missing && Array.isArray(detail.missing)) {
    return `Missing: ${detail.missing.join(", ")}`;
  }
  if (err.status === 409) {
    return `Conflict: ${JSON.stringify(detail || err.message)}`;
  }
  if (typeof detail === "string") return detail;
  return err.message || "Request failed";
}

function getMissingList(err) {
  const detail = err?.detail?.detail || err?.detail;
  if (Array.isArray(detail?.missing)) return detail.missing;
  return [];
}

function formatMissingItem(item) {
  if (typeof item !== "string") return String(item);
  if (item.startsWith("any_of:")) {
    const values = item.replace("any_of:", "").split("|").filter(Boolean);
    return `Reikalingas bent vienas dokumentas: ${values.map(value => ({ INV: "Sąskaita INV", PROFORMA: "Išankstinė sąskaita" }[value] || value)).join(" arba ")}`;
  }
  return ({ PACKING: "Pakavimo lapas", INV: "Sąskaita INV", PROFORMA: "Išankstinė sąskaita" }[item] || item);
}

function statusBadgeStyle(status) {
  if (status === "confirmed") return { background: "#dcfce7", color: "#166534" };
  if (status === "rejected") return { background: "#fee2e2", color: "#991b1b" };
  return { background: "#e9ecee", color: "#26343c" };
}

function renderObject(obj) {
  if (!obj || typeof obj !== "object") return <span>-</span>;
  const entries = Object.entries(obj).filter(([k]) => !k.startsWith("_"));
  if (entries.length === 0) return <span>-</span>;
  return (
    <div style={{ display: "grid", gap: 2 }}>
      {entries.map(([k, v]) => (
        <div key={k}>
          <strong>{k}:</strong> {typeof v === "object" ? JSON.stringify(v) : String(v)}
        </div>
      ))}
    </div>
  );
}

function getDocWarnings(doc) {
  const warnings = doc?.extracted_fields?._warnings;
  if (!Array.isArray(warnings)) return [];
  return warnings.filter((item) => typeof item === "string" && item.trim() !== "");
}

function summaryValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  return String(value);
}

function getValidationErrors(err) {
  const detail = err?.detail?.detail || err?.detail;
  if (Array.isArray(detail?.errors)) return detail.errors;
  return [];
}

function mapAttachmentError(err) {
  if (err?.status === 404) return "Package not found (build first)";
  if (err?.status === 409) return "Draft status conflict";
  return formatError(err);
}

export default function DraftDetails() {
  const { id } = useParams();
  const draftId = Number(id);
  const [attachmentPlanEpoch, setAttachmentPlanEpoch] = useState(0);
  const attachmentPlanChanged = useCallback(() => setAttachmentPlanEpoch(value => value + 1), []);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState(null);
  const [clientId, setClientId] = useState("");
  const [confirmError, setConfirmError] = useState("");
  const [confirmMissing, setConfirmMissing] = useState([]);
  const [confirmMessage, setConfirmMessage] = useState("");
  const [confirmWarnings, setConfirmWarnings] = useState([]);
  const [rejectReason, setRejectReason] = useState("");
  const [rejectError, setRejectError] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const [downloadingDocId, setDownloadingDocId] = useState(null);
  const [reprocessError, setReprocessError] = useState("");
  const [reprocessingDocId, setReprocessingDocId] = useState(null);
  const [reprocessAllError, setReprocessAllError] = useState("");
  const [reprocessAllMessage, setReprocessAllMessage] = useState("");
  const [reprocessingAll, setReprocessingAll] = useState(false);
  const [summaryError, setSummaryError] = useState("");
  const [summaryMessage, setSummaryMessage] = useState("");
  const [buildingSummary, setBuildingSummary] = useState(false);
  const [declarationLoading, setDeclarationLoading] = useState(false);
  const [declarationError, setDeclarationError] = useState("");
  const [declarationData, setDeclarationData] = useState(null);
  const [attachmentsLoading, setAttachmentsLoading] = useState(false);
  const [attachmentsDownloadLoading, setAttachmentsDownloadLoading] = useState(false);
  const [attachmentsError, setAttachmentsError] = useState("");
  const [attachmentsResult, setAttachmentsResult] = useState(null);
  const [attachmentsValidationErrors, setAttachmentsValidationErrors] = useState([]);
  const [downloadingXml, setDownloadingXml] = useState(false);
  const [declarationXmlError, setDeclarationXmlError] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [xmlPreview, setXmlPreview] = useState("");
  const [xmlPreviewValidationOk, setXmlPreviewValidationOk] = useState(null);
  const [showXmlPreview, setShowXmlPreview] = useState(false);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState("");
  const [aiResult, setAiResult] = useState(null);
  const [aiReviewed, setAiReviewed] = useState(false);
  const aiGeneration = useRef(0);
  const activeDraftId = useRef(draftId);
  activeDraftId.current = draftId;
  const [applyLoading, setApplyLoading] = useState(false);
  const [applyError, setApplyError] = useState("");
  const [applyMessage, setApplyMessage] = useState("");
  const clientIdRef = useRef(null);

  useEffect(() => {
    ++aiGeneration.current;
    setAiResult(null);
    setAiReviewed(false);
    setAiLoading(false);
    setApplyLoading(false);
    setApplyError('');
    setApplyMessage('');
    return () => { ++aiGeneration.current; };
  }, [draftId]);

  const loadDetails = useCallback(async () => {
    if (!Number.isFinite(draftId) || draftId <= 0) {
      setError("Invalid draft id");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const data = await getOrderDraft(draftId);
      setDraft(data);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, [draftId]);

  useEffect(() => {
    loadDetails();
  }, [loadDetails]);

  useEffect(() => {
    if (!draft?.documents?.some((doc) => doc.status === "pending")) return;
    const timer = setInterval(loadDetails, 3000);
    return () => clearInterval(timer);
  }, [draft, loadDetails]);

  async function onConfirm() {
    setConfirmError("");
    setConfirmMissing([]);
    setConfirmMessage("");
    setConfirmWarnings([]);
    try {
      const payload = {};
      const parsedClientId = Number(clientId);
      if (Number.isFinite(parsedClientId) && parsedClientId > 0) {
        payload.overrides = { client_id: parsedClientId };
      }
      const res = await confirmOrderDraft(draftId, payload);
      setConfirmMessage(`Užsakymas patvirtintas. ID: ${res.order_id}`);
      if (Array.isArray(res.summary_warnings) && res.summary_warnings.length) {
        setConfirmWarnings(res.summary_warnings);
      }
      await loadDetails();
    } catch (err) {
      const missing = getMissingList(err);
      setConfirmMissing(missing);
      if (missing.includes("overrides.client_id") && clientIdRef.current) {
        clientIdRef.current.focus();
      }
      setConfirmError(formatError(err));
    }
  }

  async function onReject() {
    setRejectError("");
    if (!rejectReason.trim()) {
      setRejectError("Reason is required");
      return;
    }
    try {
      await rejectOrderDraft(draftId, { reason: rejectReason.trim() });
      await loadDetails();
    } catch (err) {
      setRejectError(formatError(err));
    }
  }

  async function onDownload(docId) {
    setDownloadError("");
    setDownloadingDocId(docId);
    try {
      await downloadDraftDocument(docId);
    } catch (err) {
      setDownloadError(formatError(err));
    } finally {
      setDownloadingDocId(null);
    }
  }

  async function onReprocess(docId) {
    if (draft?.working_version) return;
    setReprocessError("");
    setReprocessAllError("");
    setReprocessAllMessage("");
    setReprocessingDocId(docId);
    try {
      await reprocessDraftDocument(docId);
      await loadDetails();
    } catch (err) {
      setReprocessError(formatError(err));
    } finally {
      setReprocessingDocId(null);
    }
  }

  async function onReprocessAll() {
    if (draft?.working_version) return;
    if (!draft) return;
    setReprocessAllError("");
    setReprocessAllMessage("");
    setReprocessError("");
    setReprocessingAll(true);
    try {
      const result = await reprocessDraft(draft.id);
      setReprocessAllMessage(`Reprocessed: ${result.reprocessed}`);
      await loadDetails();
    } catch (err) {
      setReprocessAllError(formatError(err));
    } finally {
      setReprocessingAll(false);
    }
  }

  async function onBuildSummary() {
    if (!draft) return;
    setSummaryError("");
    setSummaryMessage("");
    setBuildingSummary(true);
    try {
      await buildDraftSummary(draft.id);
      setSummaryMessage("Summary built.");
      await loadDetails();
    } catch (err) {
      setSummaryError(formatError(err));
    } finally {
      setBuildingSummary(false);
    }
  }

  async function onBuildDeclaration() {
    if (!draft) return;
    setDeclarationLoading(true);
    setDeclarationError("");
    setDeclarationXmlError("");
    try {
      const result = await buildDeclarationDataset(draft.id);
      setDeclarationData(result);
    } catch (err) {
      setDeclarationError(formatError(err));
    } finally {
      setDeclarationLoading(false);
    }
  }

  async function onDownloadDeclarationXml() {
    if (!draft) return;
    setDownloadingXml(true);
    setDeclarationXmlError("");
    try {
      await downloadDeclarationXml(draft.id);
    } catch (err) {
      setDeclarationXmlError(formatError(err));
    } finally {
      setDownloadingXml(false);
    }
  }

  async function onBuildDeclarationAttachments() {
    if (!draft) return;
    setAttachmentsLoading(true);
    setAttachmentsError("");
    setAttachmentsValidationErrors([]);
    try {
      const result = await buildDeclarationAttachments(draft.id);
      setAttachmentsResult(result);
    } catch (err) {
      const validationErrors = getValidationErrors(err);
      if (err?.status === 422 && validationErrors.length) {
        setAttachmentsValidationErrors(validationErrors);
      }
      setAttachmentsError(mapAttachmentError(err));
    } finally {
      setAttachmentsLoading(false);
    }
  }

  async function onDownloadDeclarationAttachments() {
    if (!draft) return;
    setAttachmentsDownloadLoading(true);
    setAttachmentsError("");
    try {
      const result = await downloadDeclarationAttachments(draft.id);
      setAttachmentsResult((prev) => {
        if (!prev) {
          return {
            ok: true,
            package_ready: true,
            package_filename: result.filename,
            accepted_count: 0,
            rejected_count: 0,
            errors: [],
          };
        }
        return {
          ...prev,
          package_ready: true,
          package_filename: prev.package_filename || result.filename,
        };
      });
    } catch (err) {
      setAttachmentsError(mapAttachmentError(err));
    } finally {
      setAttachmentsDownloadLoading(false);
    }
  }

  async function onTogglePreviewDeclarationXml() {
    if (!draft) return;
    if (showXmlPreview) {
      setShowXmlPreview(false);
      return;
    }
    setShowXmlPreview(true);
    if (xmlPreview) {
      return;
    }
    setPreviewLoading(true);
    setPreviewError("");
    try {
      const result = await previewDeclarationXml(draft.id);
      setXmlPreview(result.xml);
      setXmlPreviewValidationOk(result.validationOk);
    } catch (err) {
      setPreviewError(formatError(err));
    } finally {
      setPreviewLoading(false);
    }
  }

  async function onGetAiSuggestions() {
    if (!draft || draft.id !== draftId || applyLoading) return;
    const request = ++aiGeneration.current;
    const requestedDraft = draftId;
    setAiResult(null);
    setAiReviewed(false);
    setAiLoading(true);
    setAiError("");
    setApplyError("");
    setApplyMessage("");
    try {
      const result = await getAiSuggestions(draft.id, "all");
      if (request !== aiGeneration.current || activeDraftId.current !== requestedDraft) return;
      if (!validAiSuggestions(result, requestedDraft)) throw new Error('Netinkama pasiūlymo peržiūros būsena. Gaukite pasiūlymą iš naujo.');
      setAiResult(result);
    } catch (err) {
      if (request !== aiGeneration.current || activeDraftId.current !== requestedDraft) return;
      const detail = err?.detail?.detail || err?.detail;
      if (err?.status === 404 && detail === "ai_assist_not_enabled") {
        setAiError("Ši papildoma bendros suvestinės DI priemonė neįjungta. Dokumentų atrankos ir lietuviškų aprašymų DI būsenos rodomos aukščiau atskirai.");
      } else {
        setAiError(formatError(err));
      }
      setAiResult(null);
    } finally {
      if (request === aiGeneration.current && activeDraftId.current === requestedDraft) setAiLoading(false);
    }
  }

  async function onApplyAiSuggestions() {
    if (!draft || draft.id !== draftId || aiLoading || !canApplyAiSuggestions(aiResult, draftId, aiReviewed)) return;
    const request = aiGeneration.current;
    const requestedDraft = draftId;
    setApplyLoading(true);
    setApplyError("");
    setApplyMessage("");
    try {
      await applyAiSuggestions(draft.id, aiResult, aiReviewed);
      if (request !== aiGeneration.current || activeDraftId.current !== requestedDraft) return;
      setAiResult(null);
      setAiReviewed(false);
      setApplyMessage("Pasirinkti pasiūlymo duomenys pritaikyti suvestinei.");
      await loadDetails();
    } catch (err) {
      if (request !== aiGeneration.current || activeDraftId.current !== requestedDraft) return;
      setAiResult(null);
      setAiReviewed(false);
      const validationErrors = getValidationErrors(err);
      if (validationErrors.length) {
        setApplyError(`Validation: ${validationErrors.join(", ")}`);
      } else {
        setApplyError(formatError(err));
      }
    } finally {
      if (request === aiGeneration.current && activeDraftId.current === requestedDraft) setApplyLoading(false);
    }
  }

  const canApplyAi = draft?.id === draftId && draft?.status === "draft" && !aiLoading && !applyLoading &&
    canApplyAiSuggestions(aiResult, draftId, aiReviewed);


  const canDownloadAttachments = Boolean(
    attachmentsResult?.package_ready || attachmentsResult?.package_filename,
  );

  return (
    <div className="wa-document-preparation">
      <div style={{ marginBottom: 12 }}>
        <Link to="/drafts">Back to drafts</Link>
      </div>
      <h1 style={{ marginBottom: 12 }}>Dokumentų ir deklaracijos parengimas · #{id}</h1>

      {loading ? <div>Loading...</div> : null}
      {error ? <div style={{ color: "#991b1b", marginBottom: 10 }}>{error}</div> : null}

      {draft ? (
        <>
          <div style={{ marginBottom: 14, display: "grid", gap: 4 }}>
            <div>
              <strong>Status:</strong>{" "}
              <span
                style={{
                  ...statusBadgeStyle(draft.status),
                  display: "inline-block",
                  padding: "2px 8px",
                  borderRadius: 999,
                  fontSize: 12,
                  fontWeight: 700,
                  textTransform: "uppercase",
                }}
              >
                {draft.status}
              </span>
            </div>
            <div>
              <strong>Inbound message:</strong> {draft.inbound_message_id ?? "-"}
            </div>
            <div>
              <strong>Order ID:</strong> {draft.order_id ?? "-"}
            </div>
            <div>
              <strong>Updated:</strong> {draft.updated_at}
            </div>
          </div>

          <LinkedWorkingVersion draft={draft} />
          {draft.working_version?.state === "active" ? <WorkingTextPanel key={`working-text:${draft.id}:${draft.order_id}`} draft={draft} /> : null}
          {draft.working_version ? <WorkingResultPanel orderId={draft.order_id} workingId={draft.working_version.state === "active" ? draft.id : undefined} /> : null}
          <DocumentAutomationStatus draftId={draft.id} />
          <CorrespondenceWaiting draftId={draft.id} />
          {draft.status === "confirmed" ? <SavedDocumentRegister snapshot={draft.saved_document_register} /> : <DocumentRegisterPanel draftId={draft.id} documents={draft.documents} attachmentPlanEpoch={attachmentPlanEpoch} />}
          <details><summary>Pirminė failų suvestinė prieš dokumentų atskyrimą</summary>
          <p>Ši pirminė suvestinė nėra patvirtintas dokumentų ar prekių registras. Aktualūs išsaugoti duomenys pateikiami aukščiau.</p>
          <h3>Pirminė suvestinė</h3>
          <div style={{ marginBottom: 10 }}>
            <button
              onClick={onBuildSummary}
              disabled={draft.status !== "draft" || buildingSummary}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              {buildingSummary ? "Building..." : "Build summary"}
            </button>
          </div>
          {summaryMessage ? <div style={{ color: "#166534", marginBottom: 8 }}>{summaryMessage}</div> : null}
          {summaryError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{summaryError}</div> : null}
          {draft.extracted_data?.summary ? (
            <div style={{ marginBottom: 14, display: "grid", gap: 8 }}>
              <div>
                <strong>Invoice:</strong>{" "}
                Number={summaryValue(draft.extracted_data.summary.invoice?.invoice_number)}; Date=
                {summaryValue(draft.extracted_data.summary.invoice?.invoice_date)}; Total=
                {summaryValue(draft.extracted_data.summary.invoice?.total_amount)}; Currency=
                {summaryValue(draft.extracted_data.summary.invoice?.currency)}; Incoterm=
                {summaryValue(draft.extracted_data.summary.invoice?.incoterm)}
              </div>
              <div>
                <strong>Packing:</strong>{" "}
                Net={summaryValue(draft.extracted_data.summary.packing?.net_weight)}; Gross=
                {summaryValue(draft.extracted_data.summary.packing?.gross_weight)}; Packages=
                {summaryValue(draft.extracted_data.summary.packing?.package_count)}
              </div>
              <div>
                <strong>Transport:</strong>{" "}
                CMR={summaryValue(draft.extracted_data.summary.transport?.cmr_number)}; AWB=
                {summaryValue(draft.extracted_data.summary.transport?.awb_number)}; N760=
                {summaryValue(draft.extracted_data.summary.transport?.n760_number)}
              </div>
              <div>
                <strong>Certificates:</strong>{" "}
                EUR1={summaryValue(draft.extracted_data.summary.certificates?.eur1_number)}; CHEDPP=
                {summaryValue(draft.extracted_data.summary.certificates?.chedpp_number)}; Veterinary=
                {summaryValue(draft.extracted_data.summary.certificates?.veterinary_cert_number)}; Phyto=
                {summaryValue(draft.extracted_data.summary.certificates?.phytosanitary_cert_number)}; EU001=
                {summaryValue(draft.extracted_data.summary.certificates?.eu001_number)}; X061=
                {summaryValue(draft.extracted_data.summary.certificates?.x061_number)}; Arrival=
                {summaryValue(draft.extracted_data.summary.certificates?.arrival_decl_number)}
              </div>
              {Array.isArray(draft.extracted_data.summary._warnings) &&
              draft.extracted_data.summary._warnings.length ? (
                <div>
                  <strong>Warnings:</strong>
                  <ul style={{ margin: "6px 0 0 0", paddingLeft: 18 }}>
                    {draft.extracted_data.summary._warnings.map((item) => (
                      <li key={item} style={{ color: "#991b1b" }}>
                        {"\u26a0"} {item}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ) : (
            <div style={{ marginBottom: 14, opacity: 0.8 }}>No summary built.</div>
          )}

          </details>
          <PreparationEvidencePanel draft={draft} onChanged={loadDetails} />
          <AttachmentPackagePanel draft={draft} onPlanChange={attachmentPlanChanged} />
          <details><summary>Papildomos pirminės suvestinės priemonės</summary>
          <p>Pagrindinis dokumentų → prekių → deklaracijos srautas yra aukščiau. Šios priemonės išlaikytos ankstesnei suvestinei ir nepakeičia patvirtinto registro.</p>
          <h3>Pirminės suvestinės deklaravimo priemonės</h3>
          <div style={{ marginBottom: 10, display: "flex", gap: 8 }}>
            <button
              onClick={onBuildDeclaration}
              disabled={draft.status !== "draft" || declarationLoading}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              {declarationLoading ? "Building..." : "Build declaration"}
            </button>
            <button
              onClick={onDownloadDeclarationXml}
              disabled={downloadingXml}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              {downloadingXml ? "Downloading..." : "Download XML"}
            </button>
            <button
              onClick={onTogglePreviewDeclarationXml}
              disabled={previewLoading}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              {previewLoading ? "Loading XML..." : showXmlPreview ? "Hide XML preview" : "Preview XML"}
            </button>
          </div>
          {declarationError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationError}</div> : null}
          {declarationXmlError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationXmlError}</div> : null}
          {declarationData ? (
            <div style={{ marginBottom: 10, display: "grid", gap: 6 }}>
              <div>
                <strong>Validation OK:</strong> {declarationData.validation?.ok ? "true" : "false"}
              </div>
              <div>
                <strong>Validation errors:</strong>{" "}
                {Array.isArray(declarationData.validation?.errors) &&
                declarationData.validation.errors.length ? (
                  <ul style={{ margin: "6px 0 0 0", paddingLeft: 18, color: "#991b1b" }}>
                    {declarationData.validation.errors.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  "none"
                )}
              </div>
              <div>
                <strong>Missing fields:</strong>{" "}
                {Array.isArray(declarationData.dataset?.missing) && declarationData.dataset.missing.length ? (
                  <ul style={{ margin: "6px 0 0 0", paddingLeft: 18, color: "#991b1b" }}>
                    {declarationData.dataset.missing.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  "none"
                )}
              </div>
              <div>
                <strong>Warnings:</strong>{" "}
                {Array.isArray(declarationData.dataset?.warnings) && declarationData.dataset.warnings.length ? (
                  <ul style={{ margin: "6px 0 0 0", paddingLeft: 18, color: "#854d0e" }}>
                    {declarationData.dataset.warnings.map((item) => (
                      <li key={item}>{"\u26a0"} {item}</li>
                    ))}
                  </ul>
                ) : (
                  "none"
                )}
              </div>
            </div>
          ) : null}
          {showXmlPreview ? (
            <div style={{ marginBottom: 14 }}>
              {previewError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{previewError}</div> : null}
              {xmlPreviewValidationOk !== null ? (
                <div style={{ marginBottom: 6 }}>
                  <strong>XML Validation OK:</strong> {xmlPreviewValidationOk ? "true" : "false"}
                </div>
              ) : null}
              <textarea
                readOnly
                value={xmlPreview}
                rows={12}
                style={{
                  width: "100%",
                  borderRadius: 6,
                  padding: 8,
                  background: "#ffffff",
                  color: "#26343c",
                  border: "1px solid #aeb8bf",
                }}
              />
            </div>
          ) : null}

          <h3>Papildomi DI pasiūlymai bendrai suvestinei</h3>
          <p>Pasiūlymus patikrinkite pagal bylos šaltinius. Taikymas atnaujina suvestinę; deklaracija peržiūrima atskirai.</p>
          <div style={{ marginBottom: 10, display: "flex", gap: 8 }}>
            <button
              onClick={onGetAiSuggestions}
              disabled={draft.status !== "draft" || aiLoading || applyLoading}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              {aiLoading ? "Ruošiama…" : "Gauti papildomus suvestinės pasiūlymus"}
            </button>
            <button
              onClick={onApplyAiSuggestions}
              disabled={!canApplyAi}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              {applyLoading ? "Taikoma…" : "Taikyti peržiūrėtus pasiūlymus"}
            </button>
          </div>
          {aiError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{aiError}</div> : null}
          {applyError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{applyError}</div> : null}
          {applyMessage ? <div style={{ color: "#166534", marginBottom: 8 }}>{applyMessage}</div> : null}
          {aiResult ? (
            <div style={{ marginBottom: 14, display: "grid", gap: 6 }}>
              <label><input type="checkbox" checked={aiReviewed} disabled={applyLoading}
                onChange={event => setAiReviewed(event.target.checked)} /> Peržiūrėjau šį pasiūlymą ir jo duomenis pagal aktualius bylos šaltinius</label>
              <div>
                <strong>Notes:</strong> {aiResult.notes || "-"}
              </div>
              <div>
                <strong>Warnings:</strong>{" "}
                {Array.isArray(aiResult.warnings) && aiResult.warnings.length
                  ? aiResult.warnings.join(", ")
                  : "-"}
              </div>
              <div>
                <strong>Suggested summary patch:</strong>
                <pre
                  style={{
                    marginTop: 6,
                    padding: 8,
                    borderRadius: 6,
                    background: "#ffffff",
                    overflowX: "auto",
                  }}
                >
                  {JSON.stringify(aiResult.suggested_summary_patch || {}, null, 2)}
                </pre>
              </div>
            </div>
          ) : null}

          </details>
          <section aria-label="Dokumentų buvimo patikra" style={{ marginBottom: 14 }}>
            <h3>Dokumentų buvimo patikra</h3>
            <p>{draft.checklist?.basis === 'reviewed_logical_documents'
              ? 'Tikrinami aktualiame registre patvirtinti dokumentai ir jų puslapiai, o ne viso PDF rūšis.'
              : 'Tikrinamos pirminės failų rūšys. Dokumentų registras dar nepatvirtintas.'}</p>
            {draft.checklist?.basis !== 'reviewed_logical_documents' ?
              <p role="status">Dokumentų buvimas dar nepatvirtintas. Viename PDF gali būti keli dokumentai; jų pasiūlymus ir puslapius peržiūrėkite žemiau esančiame dokumentų registre. Tai nėra nustatytas INV ar pakavimo lapo trūkumas.</p>
              : draft.checklist?.state === 'review_required' ?
              <p role="status">Dokumentų registro šaltiniai pasikeitė. Buvimo patikrą reikia atnaujinti; tai nėra patvirtintas dokumentų trūkumas.</p>
              : draft.checklist?.missing?.length ? <div>
                <strong>Trūksta pagal dokumentų sąrašą:</strong>
                <ul>{draft.checklist.missing.map(item => <li key={item}>{formatMissingItem(item)}</li>)}</ul>
              </div> : <p role="status">Sąskaita arba išankstinė sąskaita ir pakavimo lapas yra.</p>}
            <p>Ši patikra nepatvirtina dokumentų rekvizitų, jų tinkamumo muitinei ar visos deklaracijos parengties.</p>
          </section>



          <h3>Documents</h3>
          <div style={{ marginBottom: 10 }}>
            <button
              onClick={onReprocessAll}
              disabled={Boolean(draft.working_version) || draft.status !== "draft" || reprocessingAll}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              {reprocessingAll ? "Reprocessing..." : "Reprocess all"}
            </button>
          </div>
          {reprocessAllMessage ? <div style={{ color: "#166534", marginBottom: 8 }}>{reprocessAllMessage}</div> : null}
          {reprocessAllError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{reprocessAllError}</div> : null}
          {reprocessError ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{reprocessError}</div> : null}
          <table style={{ width: "100%", borderCollapse: "collapse", marginBottom: 18 }}>
            <thead>
              <tr>
                <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>
                  Doc code
                </th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>
                  Filename
                </th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>
                  Status
                </th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>
                  Extracted fields
                </th>
                <th style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", padding: "8px 6px" }}>
                  Actions
                </th>
              </tr>
            </thead>
            <tbody>
              {draft.documents?.map((doc) => (
                <tr key={doc.id}>
                  <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>{doc.doc_code}</td>
                  <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>
                    {doc.filename || "-"}
                  </td>
                  <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>{doc.status}</td>
                  <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>
                    {renderObject(doc.extracted_fields)}
                    <DocumentOcrReview document={doc} />
                    {getDocWarnings(doc).length ? (
                      <div style={{ marginTop: 6 }}>
                        <div style={{ color: "#854d0e", fontWeight: 600 }}>Warnings:</div>
                        <ul style={{ margin: "4px 0 0 0", paddingLeft: 18, color: "#991b1b" }}>
                          {getDocWarnings(doc).map((item) => (
                            <li key={item}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                  </td>
                  <td style={{ padding: "8px 6px", borderBottom: "1px solid #c3ccd2" }}>
                    <button
                      onClick={() => onReprocess(doc.id)}
                      disabled={Boolean(draft.working_version) || draft.status !== "draft" || reprocessingDocId === doc.id}
                      style={{ padding: "4px 10px", borderRadius: 6, marginRight: 8 }}
                    >
                      {reprocessingDocId === doc.id ? "Reprocessing..." : "Reprocess"}
                    </button>
                    <button
                      onClick={() => onDownload(doc.id)}
                      disabled={downloadingDocId === doc.id || ["pending", "blocked"].includes(doc.status)}
                      style={{ padding: "4px 10px", borderRadius: 6 }}
                    >
                      {downloadingDocId === doc.id ? "Downloading..." : "Download"}
                    </button>
                  </td>
                </tr>
              ))}
              {!draft.documents?.length ? (
                <tr>
                  <td colSpan={5} style={{ padding: "10px 6px", opacity: 0.8 }}>
                    No documents
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
          {downloadError ? <div style={{ color: "#991b1b", marginBottom: 12 }}>{downloadError}</div> : null}

          {draft.working_version ? <p>Darbo versija skirta esamo užsakymo #{draft.order_id} parengimui per Goods / Shipment / Records. Naujas užsakymas nekuriamas.</p> : <>
          <h3>3. Užsakymo patvirtinimas</h3>
          <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
            <input
              ref={clientIdRef}
              type="number"
              value={clientId}
              onChange={(e) => setClientId(e.target.value)}
              placeholder="client_id override"
              style={{ padding: "6px 8px", borderRadius: 6 }}
            />
            <button
              onClick={onConfirm}
              disabled={(draft.status === "confirmed" && Boolean(draft.order_id)) || draft.documents?.some((doc) => ["pending", "blocked"].includes(doc.status))}
              style={{ padding: "6px 12px", borderRadius: 6 }}
            >
              3.1. Patvirtinti užsakymą
            </button>
          </div>
          {draft.status === "confirmed" && draft.order_id ? (
            <div style={{ color: "#166534", marginBottom: 6 }}>Sukurtas užsakymas: #{draft.order_id}</div>
          ) : null}
          </>}
          {confirmMessage ? <div style={{ color: "#166534", marginBottom: 6 }}>{confirmMessage}</div> : null}
          {confirmError ? <div style={{ color: "#991b1b", marginBottom: 12 }}>{confirmError}</div> : null}
          {confirmWarnings.length ? (
            <div
              style={{
                marginBottom: 12,
                padding: "8px 10px",
                borderRadius: 6,
                background: "#fef3c7",
                color: "#854d0e",
              }}
            >
              <div style={{ fontWeight: 700, marginBottom: 4 }}>Order created with summary warnings:</div>
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {confirmWarnings.map((item) => (
                  <li key={item}>{"\u26a0"} {item}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {confirmMissing.length ? (
            <ul style={{ margin: "0 0 12px 0", paddingLeft: 18, color: "#991b1b" }}>
              {confirmMissing.map((item) => (
                <li key={item}>{formatMissingItem(item)}</li>
              ))}
            </ul>
          ) : null}

          {!draft.working_version ? <><h3>Reject</h3>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <input
              type="text"
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              placeholder="reason"
              style={{ padding: "6px 8px", borderRadius: 6, width: 320 }}
            />
            <button onClick={onReject} style={{ padding: "6px 12px", borderRadius: 6 }}>
              Reject
            </button>
          </div>
          {rejectError ? <div style={{ color: "#991b1b", marginTop: 6 }}>{rejectError}</div> : null}
          </> : null}
        </>
      ) : null}
    </div>
  );
}
