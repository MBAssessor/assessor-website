import React, { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useRef } from 'react';
import { useWorkWindow } from './WorkWindowContext';
import { api } from "./api";
import OrderOriginalPreview from "./OrderOriginalPreview";
import WorkingResultPanel from "./pages/Drafts/WorkingResultPanel";
import { orderOriginalUrl, orderOriginalPreviewMime } from "./orderOriginalFiles.js";
import { useAuth } from "./auth";
import { getStatusUi } from "./orderStatusUi";
import { getHasOpenTasks, getMissingInfoSummary } from "./orderTasksUi";

const DOC_TYPES = [
  "invoice",
  "packing_list",
  "cmr",
  "photo",
  "customs_request",
  "customs_reply",
  "ex1",
  "decision",
  "other",
];
const REQUIRED_FOR_PREPARED = ["invoice", "packing_list", "cmr"];

const DECLARATION_MESSAGE_TYPES = ["IE513", "IE515", "IE413", "CC013C"];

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

function formatMoney(val) {
  if (val === null || val === undefined || val === "") return "";
  const n = Number(val);
  if (!Number.isFinite(n)) return String(val);
  return n.toFixed(2);
}

function formatBytes(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDate(val) {
  if (!val) return "";
  const d = new Date(val);
  if (Number.isNaN(d.getTime())) return String(val);
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

function docTypeLabel(t) {
  switch (t) {
    case "invoice":
      return "Invoice";
    case "packing_list":
      return "Packing list";
    case "cmr":
      return "CMR";
    case "photo":
      return "Photo";
    case "customs_request":
      return "Customs request";
    case "customs_reply":
      return "Customs reply";
    case "ex1":
      return "EX1";
    case "decision":
      return "Decision";
    case "other":
      return "Other";
    default:
      return t || "unknown";
  }
}

function parseFilenameFromDisposition(disposition, fallback) {
  if (!disposition) return fallback;
  const match = /filename="?([^"]+)"?/i.exec(disposition);
  if (match && match[1]) return match[1];
  return fallback;
}

function normalizeEmail(val) {
  return (val || "").trim();
}

function isEmailValid(val) {
  if (!val) return false;
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(val);
}

function getNextStepInfo(status) {
  switch (status) {
    case "waiting_client":
      return {
        tone: "warning",
        title: "Reikia informacijos iš kliento",
        message: "Pateikite trūkstamus dokumentus arba informaciją.",
      };
    case "new":
      return {
        tone: "info",
        title: "Užsakymas gautas",
        message: "Pradėkite nuo dokumentų įkėlimo.",
      };
    case "in_review":
      return {
        tone: "info",
        title: "Vyksta peržiūra",
        message: "Patikrinkite dokumentus ir, jei reikia, papildykite.",
      };
    case "prepared":
      return {
        tone: "info",
        title: "Paruošta pateikimui",
        message: "Galite pateikti / keisti statusą.",
      };
    case "submitted":
      return {
        tone: "info",
        title: "Pateikta muitinei",
        message: "Laukite atsakymo arba papildomų užklausų.",
      };
    case "released":
      return {
        tone: "success",
        title: "Išleista",
        message: "Patikrinkite rezultatą ir priedus.",
      };
    case "done":
      return {
        tone: "success",
        title: "Užbaigta",
        message: "Užsakymas baigtas. Galite peržiūrėti dokumentus.",
      };
    case "linked":
      return {
        tone: "info",
        title: "Susieta",
        message: "Patikrinkite susiejimą ir dokumentus.",
      };
    case "closed":
      return {
        tone: "success",
        title: "Uždaryta",
        message: "Užsakymas uždarytas. Galite peržiūrėti istoriją.",
      };
    default:
      return {
        tone: "info",
        title: "Būsena",
        message: "Peržiūrėkite dokumentus ir statuso veiksmus.",
      };
  }
}

function safeJsonStringify(obj) {
  try {
    return JSON.stringify(obj, null, 2);
  } catch {
    return "";
  }
}

function defaultDeclarationJson(messageType) {
  // Minimal "starter" based on our Phase D schema draft (D2).
  if (messageType === "CC013C") {
    return {
      meta: {
        message_type: "CC013C",
        message_identification: "",
        message_sender: "",
        message_recipient: "",
        preparation_datetime: "",
      },
      customs_offices: {
        departure: { reference_number: "" },
        destination_declared: { reference_number: "" },
      },
      parties: {
        holder_of_transit: { identification_number: "" },
        representative: { identification_number: "", status: "" },
        consignor: { identification_number: "" },
        carrier: { identification_number: "" },
      },
      shipment: {
        gross_mass: null,
        consignment: {
          container_indicator: null,
          inland_mode_of_transport: "",
          mode_of_transport_at_the_border: "",
          location_of_goods: {
            type_of_location: "",
            qualifier_of_identification: "",
            authorisation_number: "",
          },
          departure_transport_means: {
            type_of_identification: "",
            identification_number: "",
            nationality: "",
          },
          active_border_transport_means: {
            type_of_identification: "",
            identification_number: "",
            nationality: "",
            customs_office_at_border_reference_number: "",
          },
        },
      },
      transit: {
        transit_operation: {
          mrn: "",
          declaration_type: "",
          additional_declaration_type: "",
          security: "",
          limit_date: "",
          reduced_dataset_indicator: "",
          amendment_type_flag: "",
          binding_itinerary: "",
        },
        guarantee: {
          guarantee_type: "",
          references: [
            {
              sequence_number: 1,
              grn: "",
              amount_to_be_covered: null,
              currency: "",
              access_code: "",
            },
          ],
        },
      },
      items: [
        {
          goods_item_number: "1",
          description: "",
          commodity_code: { cn_code: "", hs_subheading: "" },
          masses: { gross: null, net: null },
          packaging: [{ sequence_number: 1, type_of_packages: "", number_of_packages: null, shipping_marks: "" }],
        },
      ],
    };
  }

  // IE513/IE515/IE413 base
  const base = {
    meta: { message_type: messageType },
    declaration: {
      mrn: "",
      lrn: "",
      declaration_type: "",
      additional_declaration_type: "",
      security: "",
      invoice_currency: "EUR",
      exchange_rate: null,
      total_amount_invoiced: null,
    },
    customs_offices: {
      export: { reference_number: "" },
      exit: { reference_number: "" },
      presentation: { reference_number: "" },
      import: { reference_number: "" },
      supervising: { reference_number: "" },
    },
    parties: {
      declarant: { identification_number: "", name: "", phone: "", email: "" },
      exporter: { identification_number: "" },
      importer: { identification_number: "" },
      representative: { identification_number: "", status: "", name: "", phone: "", email: "" },
      carrier: { identification_number: "" },
      consignor: { identification_number: "" },
      holder_of_transit: { identification_number: "" },
    },
    shipment: {
      country_of_export: "",
      country_of_dispatch: "",
      country_of_destination: "",
      nature_of_transaction: "",
      delivery_terms: { incoterm_code: "", location: "", country: "" },
      gross_mass: null,
      consignment: {
        container_indicator: null,
        inland_mode_of_transport: "",
        mode_of_transport_at_border: "",
        location_of_goods: { type_of_location: "", qualifier_of_identification: "", authorisation_number: "" },
        departure_transport_means: { type_of_identification: "", identification_number: "", nationality: "" },
        active_border_transport_means: { type_of_identification: "", identification_number: "", nationality: "" },
      },
      previous_documents: [],
      supporting_documents: [],
    },
    items: [
      {
        goods_item_number: "1",
        description: "",
        country_of_origin: "",
        commodity_code: { cn_code: "", hs_subheading: "", taric_code: "" },
        procedure: { requested: "", previous: "" },
        masses: { gross: null, net: null },
        packaging: [{ sequence_number: 1, type_of_packages: "", number_of_packages: null, shipping_marks: "" }],
        supporting_documents: [],
        previous_documents: [],
        additional_references: [],
        duties_and_taxes: {
          method_of_payment: "",
          total_duties_and_taxes_amount: null,
          lines: [],
        },
        valuation: { valuation_method: "", valuation_indicators: "" },
      },
    ],
  };

  // tighten a bit
  if (messageType === "IE513") {
    base.customs_offices.import = undefined;
    base.customs_offices.supervising = undefined;
    base.parties.importer = undefined;
    base.declaration.lrn = undefined;
  }
  if (messageType === "IE515") {
    // keep lrn field, it's in sample
  }
  if (messageType === "IE413") {
    base.customs_offices.export = undefined;
    base.customs_offices.exit = undefined;
  }

  return base;
}

function ValidationReports({ orderId }) {
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [data, setData] = useState(null);

  useEffect(() => {
    let cancelled = false;

    async function run() {
      try {
        setLoading(true);
        setErr(null);

        const res = await fetch(`/api/orders/${orderId}/validation_reports`, {
          method: "GET",
          credentials: "include",
          headers: { "Accept": "application/json" },
        });

        if (!res.ok) {
          const txt = await res.text().catch(() => "");
          throw new Error(`HTTP ${res.status} ${txt}`);
        }

        const json = await res.json();
        if (!cancelled) setData(json);
      } catch (e) {
        if (!cancelled) setErr(e?.message || String(e));
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    if (orderId) run();
    return () => {
      cancelled = true;
    };
  }, [orderId]);

  const reports = data?.reports || [];

  const normalized = useMemo(() => {
    return reports.map((r) => {
      const errors = Array.isArray(r.errors) ? r.errors : [];
      const critical = errors.filter((e) => e && e.is_custom_user_error === false);
      const warnings = errors.filter((e) => e && e.is_custom_user_error === true);
      const other = errors.filter((e) => e && e.is_custom_user_error == null);

      return {
        ...r,
        critical,
        warnings,
        other,
      };
    });
  }, [reports]);

  return (
    <div
      style={{
        marginTop: 20,
        padding: 12,
        border: "1px solid #aeb8bf",
        borderRadius: 10,
        background: "#ffffff",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12 }}>
        <div style={{ fontWeight: 700 }}>Validation errors</div>
        <div style={{ fontSize: 11, opacity: 0.75, overflowWrap: "anywhere" }}>
          /api/orders/{orderId}/validation_reports
        </div>
      </div>

      {loading && <div style={{ marginTop: 10, opacity: 0.8 }}>Loading validation reports…</div>}

      {!loading && err && (
        <div style={{ marginTop: 10, color: "#b00020" }}>
          Failed to load validation reports: {err}
        </div>
      )}

      {!loading && !err && normalized.length === 0 && (
        <div style={{ marginTop: 10, opacity: 0.8 }}>
          No validation reports found for this order.
        </div>
      )}

      {!loading && !err && normalized.length > 0 && (
        <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 12 }}>
          {normalized.map((r) => (
            <div key={r.doc_id} style={{ padding: 10, border: "1px solid #eee", borderRadius: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                <div>
                  <div style={{ fontWeight: 600 }}>
                    {r.filename}{" "}
                    <span style={{ fontWeight: 400, opacity: 0.8 }}>(doc_id: {r.doc_id})</span>
                  </div>
                  <div style={{ fontSize: 12, opacity: 0.85 }}>
                    Status: <b>{r.status ?? "N/A"}</b> · Date: <b>{r.date ?? "N/A"}</b>
                  </div>
                </div>
                {r.parse_error ? (
                  <div style={{ color: "#b00020", fontSize: 12 }}>
                    parse_error: {r.parse_error}
                  </div>
                ) : null}
              </div>

              {(r.critical.length + r.warnings.length + r.other.length) === 0 ? (
                <div style={{ marginTop: 8, opacity: 0.8 }}>No errors in this report.</div>
              ) : (
                <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 10 }}>
                  {r.critical.length > 0 && (
                    <div>
                      <div style={{ fontWeight: 700, marginBottom: 6 }}>Critical</div>
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {r.critical.map((e, idx) => (
                          <li key={`c-${idx}`} style={{ marginBottom: 6 }}>
                            <div style={{ fontSize: 13 }}>
                              <span style={{ fontFamily: "monospace" }}>{e.pointer || "—"}</span>
                              {e.focus ? (
                                <span style={{ opacity: 0.8 }}> · {e.focus}</span>
                              ) : null}
                            </div>
                            {e.message ? (
                              <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", lineHeight: 1.35 }}>
                                {e.message}
                              </div>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {r.warnings.length > 0 && (
                    <div>
                      <div style={{ fontWeight: 700, marginBottom: 6 }}>Warnings</div>
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {r.warnings.map((e, idx) => (
                          <li key={`w-${idx}`} style={{ marginBottom: 6 }}>
                            <div style={{ fontSize: 13 }}>
                              <span style={{ fontFamily: "monospace" }}>{e.pointer || "—"}</span>
                              {e.focus ? (
                                <span style={{ opacity: 0.8 }}> · {e.focus}</span>
                              ) : null}
                            </div>
                            {e.message ? (
                              <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", lineHeight: 1.35 }}>
                                {e.message}
                              </div>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {r.other.length > 0 && (
                    <div>
                      <div style={{ fontWeight: 700, marginBottom: 6 }}>Other</div>
                      <ul style={{ margin: 0, paddingLeft: 18 }}>
                        {r.other.map((e, idx) => (
                          <li key={`o-${idx}`} style={{ marginBottom: 6 }}>
                            <div style={{ fontSize: 13 }}>
                              <span style={{ fontFamily: "monospace" }}>{e.pointer || "—"}</span>
                              {e.focus ? (
                                <span style={{ opacity: 0.8 }}> · {e.focus}</span>
                              ) : null}
                            </div>
                            {e.message ? (
                              <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", lineHeight: 1.35 }}>
                                {e.message}
                              </div>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function OrderDetail() {
  const { active: windowActive, rootRef } = useWorkWindow();
  const detailRoot = useRef(null);
  function scrollToSection(sectionId) {
    if (!windowActive) return;
    (rootRef.current || detailRoot.current)?.querySelector('#' + sectionId)?.scrollIntoView({ behavior: 'smooth' });
  }
  const { id } = useParams();
  const { me } = useAuth();
  const canChangeStatus = me && (me.role_name === "admin" || me.role_name === "manager");
  const isClient = me && me.role_name === "client";

  const [order, setOrder] = useState(null);
  const [docs, setDocs] = useState([]);
  const [documentIngests, setDocumentIngests] = useState([]);
  const [docsLoading, setDocsLoading] = useState(false);
  const [docsErr, setDocsErr] = useState("");
  const [originalPreview, setOriginalPreview] = useState(null);
  const [timeline, setTimeline] = useState([]);
  const [coverages, setCoverages] = useState([]);
  const [coveragesErr, setCoveragesErr] = useState("");
  const [billingEvents, setBillingEvents] = useState([]);
  const [emailStatus, setEmailStatus] = useState(null);
  const [emailStatusLoading, setEmailStatusLoading] = useState(false);
  const [emailStatusErr, setEmailStatusErr] = useState("");
  const [emailResendSending, setEmailResendSending] = useState(false);
  const [emailResendErr, setEmailResendErr] = useState("");
  const [emailTo, setEmailTo] = useState("");
  const [emailPreviewOpen, setEmailPreviewOpen] = useState(false);
  const [emailPreviewLoading, setEmailPreviewLoading] = useState(false);
  const [emailPreviewErr, setEmailPreviewErr] = useState("");
  const [emailPreviewData, setEmailPreviewData] = useState(null);
  const [submissions, setSubmissions] = useState([]);
  const [submissionsLoading, setSubmissionsLoading] = useState(false);
  const [submissionsErr, setSubmissionsErr] = useState("");
  const [submissionCreateErr, setSubmissionCreateErr] = useState("");
  const [submissionCreateOk, setSubmissionCreateOk] = useState("");
  const [submissionCreating, setSubmissionCreating] = useState(false);
  const [submissionProvider, setSubmissionProvider] = useState("lan_folder");
  const [submissionDropPath, setSubmissionDropPath] = useState("C:\\temp\\assessor-drop");
  const [submissionMode, setSubmissionMode] = useState("copy");
  const [submissionActionErr, setSubmissionActionErr] = useState("");
  const [submissionActionId, setSubmissionActionId] = useState(null);
  const [submissionActionType, setSubmissionActionType] = useState("");
  const [selectedSubmissionId, setSelectedSubmissionId] = useState("");
  const [submissionMessages, setSubmissionMessages] = useState([]);
  const [submissionMessagesLoading, setSubmissionMessagesLoading] = useState(false);
  const [submissionMessagesErr, setSubmissionMessagesErr] = useState("");
  const [selectedSubmissionMessageId, setSelectedSubmissionMessageId] = useState("");
  const [selectedSubmissionMessage, setSelectedSubmissionMessage] = useState(null);
  const [submissionMessageDetailLoading, setSubmissionMessageDetailLoading] = useState(false);
  const [submissionMessageDetailErr, setSubmissionMessageDetailErr] = useState("");
  const [comment, setComment] = useState("");
  const [commenting, setCommenting] = useState(false);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [aiSuggestions, setAiSuggestions] = useState(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiErr, setAiErr] = useState("");

  const [docType, setDocType] = useState("invoice");
  const [file, setFile] = useState(null);
  const [isBundlePdf, setIsBundlePdf] = useState(false);
  const [bundleCovers, setBundleCovers] = useState({
    invoice: true,
    packing_list: true,
    cmr: true,
  });
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState("");
  const [uploadOk, setUploadOk] = useState("");

  // Phase D - Declaration UI states
  const [declMessageType, setDeclMessageType] = useState("IE513");
  const [declJsonText, setDeclJsonText] = useState(safeJsonStringify(defaultDeclarationJson("IE513")));
  const [declLoaded, setDeclLoaded] = useState(false);
  const [declLoading, setDeclLoading] = useState(false);
  const [declSaving, setDeclSaving] = useState(false);
  const [declValidating, setDeclValidating] = useState(false);
  const [declValidation, setDeclValidation] = useState(null);
  const [declErr, setDeclErr] = useState("");
  const [draftData, setDraftData] = useState({
    invoice_number: "",
    invoice_date: "",
    invoice_total_amount: "",
    invoice_currency: "",
    packages_count: "",
    gross_weight_kg: "",
    net_weight_kg: "",
    transport_doc_no: "",
  });
  const [draftLoading, setDraftLoading] = useState(false);
  const [draftSaving, setDraftSaving] = useState(false);
  const [draftErr, setDraftErr] = useState("");
  const [draftOk, setDraftOk] = useState("");
  const [datasetPreviewLoading, setDatasetPreviewLoading] = useState(false);
  const [datasetPreviewErr, setDatasetPreviewErr] = useState("");
  const [datasetPreview, setDatasetPreview] = useState(null);
  const [xmlPreviewLoading, setXmlPreviewLoading] = useState(false);
  const [xmlPreviewErr, setXmlPreviewErr] = useState("");
  const [xmlPreview, setXmlPreview] = useState(null);
  const [xmlValidationFilter, setXmlValidationFilter] = useState("all");
  const [xmlValidationCategoryFilter, setXmlValidationCategoryFilter] = useState("all");
  const [declarationsLoading, setDeclarationsLoading] = useState(false);
  const [declarationsErr, setDeclarationsErr] = useState("");
  const [declarations, setDeclarations] = useState([]);
  const [declarationCreateLoading, setDeclarationCreateLoading] = useState(false);
  const [declarationCreateErr, setDeclarationCreateErr] = useState("");
  const [declarationCreateOk, setDeclarationCreateOk] = useState("");
  const [declarationDetailLoading, setDeclarationDetailLoading] = useState(false);
  const [declarationDetailErr, setDeclarationDetailErr] = useState("");
  const [declarationDetail, setDeclarationDetail] = useState(null);
  const [declarationRebuildLoading, setDeclarationRebuildLoading] = useState(false);
  const [declarationRebuildErr, setDeclarationRebuildErr] = useState("");
  const [declarationRebuildOk, setDeclarationRebuildOk] = useState("");
  const [declarationRevisionsLoading, setDeclarationRevisionsLoading] = useState(false);
  const [declarationRevisionsErr, setDeclarationRevisionsErr] = useState("");
  const [declarationRevisions, setDeclarationRevisions] = useState([]);
  const [declarationSubmitLoading, setDeclarationSubmitLoading] = useState(false);
  const [declarationSubmitErr, setDeclarationSubmitErr] = useState("");
  const [declarationSubmitResult, setDeclarationSubmitResult] = useState(null);
  const [declarationReadinessLoading, setDeclarationReadinessLoading] = useState(false);
  const [declarationReadinessErr, setDeclarationReadinessErr] = useState("");
  const [declarationReadiness, setDeclarationReadiness] = useState(null);
  const [declarationSubmitAttemptsLoading, setDeclarationSubmitAttemptsLoading] = useState(false);
  const [declarationSubmitAttemptsErr, setDeclarationSubmitAttemptsErr] = useState("");
  const [declarationSubmitAttempts, setDeclarationSubmitAttempts] = useState([]);
  const [declarationPayloadPreviewLoading, setDeclarationPayloadPreviewLoading] = useState(false);
  const [declarationPayloadPreviewErr, setDeclarationPayloadPreviewErr] = useState("");
  const [declarationPayloadPreview, setDeclarationPayloadPreview] = useState(null);
  const [submitArmStateLoading, setSubmitArmStateLoading] = useState(false);
  const [submitArmStateErr, setSubmitArmStateErr] = useState("");
  const [submitArmState, setSubmitArmState] = useState(null);

  const presentDocTypes = useMemo(() => new Set(docs.map((d) => d.doc_type)), [docs]);
  const statusUi = useMemo(() => getStatusUi(order?.status), [order?.status]);
  const nextStep = useMemo(() => getNextStepInfo(order?.status), [order?.status]);
  const missingInfoSummary = useMemo(() => getMissingInfoSummary(order), [order]);
  const hasOpenTasks = useMemo(() => getHasOpenTasks(order), [order]);

  const coveredDocTypes = useMemo(
    () =>
      new Set(
        (coverages || [])
          .map((c) => c.covered_doc_type)
          .filter((t) => typeof t === "string" && t.length > 0)
      ),
    [coverages]
  );

  const coveragesByDocId = useMemo(() => {
    const map = new Map();
    (coverages || []).forEach((c) => {
      if (!c || c.doc_id == null) return;
      const s = map.get(c.doc_id) || new Set();
      if (typeof c.covered_doc_type === "string" && c.covered_doc_type) {
        s.add(c.covered_doc_type);
      }
      map.set(c.doc_id, s);
    });
    return map;
  }, [coverages]);

  const hasRequired = (t) => presentDocTypes.has(t) || coveredDocTypes.has(t);
  const xmlValidationFilteredItems = useMemo(() => {
    const items = Array.isArray(xmlPreview?.validation?.items) ? xmlPreview.validation.items : [];
    return items.filter((item) => {
      const severityOk = xmlValidationFilter === "all" || item?.severity === xmlValidationFilter;
      const categoryOk = xmlValidationCategoryFilter === "all" || item?.category === xmlValidationCategoryFilter;
      return severityOk && categoryOk;
    });
  }, [xmlPreview, xmlValidationFilter, xmlValidationCategoryFilter]);
  const xmlValidationGroupedItems = useMemo(() => {
    const grouped = new Map();
    xmlValidationFilteredItems.forEach((item) => {
      const category = item?.category || "business";
      const group = grouped.get(category) || [];
      group.push(item);
      grouped.set(category, group);
    });
    return grouped;
  }, [xmlValidationFilteredItems]);

  const missingRequired = REQUIRED_FOR_PREPARED.filter((t) => !hasRequired(t));
  const canMarkPrepared = missingRequired.length === 0;
  const hasBundle = docs.some((d) => d.doc_type === "other");
  const canMarkPreparedWithBundle = canMarkPrepared || (hasBundle && missingRequired.length > 0);

  useEffect(() => {
    if (!windowActive || !documentIngests.some((item) => ["QUEUED", "RUNNING"].includes(item.work_status))) return;
    const timer = setInterval(fetchDocs, 3000);
    return () => clearInterval(timer);
  }, [documentIngests, id, windowActive]);

  async function fetchDocs() {
    setDocsErr("");
    setDocsLoading(true);
    try {
      const d = await api(`/api/orders/${id}/documents`);
      const ingests = await api(`/api/orders/${id}/document_ingests`);
      setDocumentIngests(Array.isArray(ingests) ? ingests : []);
      setDocs(Array.isArray(d) ? d : []);
    } catch (e) {
      setDocsErr(e?.message || String(e));
    } finally {
      setDocsLoading(false);
    }
  }

  async function fetchEmailStatus() {
    setEmailStatusErr("");
    setEmailStatusLoading(true);
    try {
      const es = await api(`/api/orders/${id}/email_status`);
      setEmailStatus(es);
      setEmailTo((prev) => (prev ? prev : (es?.to || "")));
    } catch {
      setEmailStatus(null);
      setEmailStatusErr("Unable to load email status");
    } finally {
      setEmailStatusLoading(false);
    }
  }

  async function fetchSubmissions() {
    setSubmissionsErr("");
    setSubmissionsLoading(true);
    try {
      const list = await api(`/api/orders/${id}/submission_attempts`);
      const items = Array.isArray(list) ? list : [];
      setSubmissions(items);
      let nextSubmissionId = selectedSubmissionId;
      if (!nextSubmissionId || !items.some((item) => String(item.attempt_id) === String(nextSubmissionId))) {
        nextSubmissionId = items.length > 0 ? String(items[0].attempt_id) : "";
      }
      setSelectedSubmissionId(nextSubmissionId);
      if (nextSubmissionId) {
        await fetchSubmissionMessages(nextSubmissionId);
      } else {
        setSubmissionMessages([]);
        setSelectedSubmissionMessageId("");
        setSelectedSubmissionMessage(null);
      }
    } catch (e) {
      setSubmissions([]);
      setSubmissionsErr(e?.message || "Unable to load submissions");
      setSubmissionMessages([]);
      setSelectedSubmissionMessageId("");
      setSelectedSubmissionMessage(null);
    } finally {
      setSubmissionsLoading(false);
    }
  }

  async function fetchSubmissionMessageDetail(messageId) {
    if (!messageId) {
      setSelectedSubmissionMessage(null);
      return;
    }
    setSubmissionMessageDetailErr("");
    setSubmissionMessageDetailLoading(true);
    try {
      const detail = await api(`/api/v1/order_submissions/messages/${messageId}`);
      setSelectedSubmissionMessage(detail || null);
    } catch (e) {
      setSelectedSubmissionMessage(null);
      setSubmissionMessageDetailErr(e?.message || "Unable to load message detail");
    } finally {
      setSubmissionMessageDetailLoading(false);
    }
  }

  async function fetchSubmissionMessages(submissionId) {
    if (!submissionId) {
      setSubmissionMessages([]);
      setSelectedSubmissionMessageId("");
      setSelectedSubmissionMessage(null);
      return;
    }
    setSubmissionMessagesErr("");
    setSubmissionMessagesLoading(true);
    try {
      const list = await api(`/api/v1/order_submissions/${submissionId}/messages`);
      const items = Array.isArray(list) ? list : [];
      setSubmissionMessages(items);
      let nextMessageId = selectedSubmissionMessageId;
      if (!nextMessageId || !items.some((item) => String(item.id) === String(nextMessageId))) {
        nextMessageId = items.length > 0 ? String(items[0].id) : "";
      }
      setSelectedSubmissionMessageId(nextMessageId);
      if (nextMessageId) {
        await fetchSubmissionMessageDetail(nextMessageId);
      } else {
        setSelectedSubmissionMessage(null);
      }
    } catch (e) {
      setSubmissionMessages([]);
      setSelectedSubmissionMessageId("");
      setSelectedSubmissionMessage(null);
      setSubmissionMessagesErr(e?.message || "Unable to load submission messages");
    } finally {
      setSubmissionMessagesLoading(false);
    }
  }

  async function downloadSubmissionMessage(messageId) {
    if (!messageId) return;
    setSubmissionMessagesErr("");
    try {
      const res = await fetch(`/api/v1/order_submissions/messages/${messageId}?download=true`, {
        method: "GET",
        credentials: "include",
      });
      if (!res.ok) {
        const text = await res.text().catch(() => "");
        throw new Error(text || res.statusText);
      }
      const blob = await res.blob();
      const cd = res.headers.get("Content-Disposition");
      const filename = parseFilenameFromDisposition(cd, `submission_message_${messageId}.xml`);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setSubmissionMessagesErr(e?.message || String(e));
    }
  }

  async function fetchDraft() {
    if (!canChangeStatus) return;
    setDraftErr("");
    setDraftLoading(true);
    try {
      const res = await api(`/api/admin/orders/${id}/draft`);
      const data = res?.data && typeof res.data === "object" ? res.data : {};
      setDraftData((prev) => ({
        ...prev,
        ...data,
      }));
    } catch (e) {
      setDraftErr(e?.message || "Unable to load draft");
    } finally {
      setDraftLoading(false);
    }
  }

  async function saveDraft(e) {
    e?.preventDefault?.();
    if (!canChangeStatus) return;
    setDraftErr("");
    setDraftOk("");
    setDraftSaving(true);
    try {
      await api(`/api/admin/orders/${id}/draft`, {
        method: "PUT",
        body: JSON.stringify({ data: draftData }),
      });
      setDraftOk("Draft saved");
      await fetchDraft();
    } catch (e) {
      setDraftErr(e?.message || "Unable to save draft");
    } finally {
      setDraftSaving(false);
    }
  }

  async function buildDatasetPreview() {
    if (!canChangeStatus) return;
    setDatasetPreviewErr("");
    setDatasetPreviewLoading(true);
    try {
      const res = await api(`/api/admin/orders/${id}/build_declaration_dataset_preview`, {
        method: "POST",
      });
      setDatasetPreview(res);
    } catch (e) {
      setDatasetPreviewErr(e?.message || "Unable to build dataset preview");
    } finally {
      setDatasetPreviewLoading(false);
    }
  }

  async function buildXmlPreview() {
    if (!canChangeStatus) return;
    setXmlPreviewErr("");
    setXmlPreviewLoading(true);
    try {
      const res = await api(`/api/admin/orders/${id}/build_declaration_xml_preview`, {
        method: "POST",
      });
      setXmlPreview(res);
      setXmlValidationFilter("all");
      setXmlValidationCategoryFilter("all");
    } catch (e) {
      setXmlPreviewErr(e?.message || "Unable to build XML preview");
    } finally {
      setXmlPreviewLoading(false);
    }
  }

  async function fetchDeclarations() {
    if (!canChangeStatus) return;
    setDeclarationsErr("");
    setDeclarationsLoading(true);
    try {
      const res = await api(`/api/admin/orders/${id}/declarations`);
      setDeclarations(Array.isArray(res) ? res : []);
    } catch (e) {
      setDeclarations([]);
      setDeclarationsErr(e?.message || "Unable to load declarations");
    } finally {
      setDeclarationsLoading(false);
    }
  }

  async function saveAsDraftDeclaration() {
    if (!canChangeStatus || declarationCreateLoading) return;
    setDeclarationCreateErr("");
    setDeclarationCreateOk("");
    setDeclarationDetailErr("");
    setDeclarationRebuildErr("");
    setDeclarationRebuildOk("");
    setDeclarationCreateLoading(true);
    try {
      const messageType = (xmlPreview?.message_type || "IE513");
      const created = await api(`/api/admin/orders/${id}/declarations`, {
        method: "POST",
        body: JSON.stringify({ message_type: messageType }),
      });
      setDeclarationCreateOk(`Draft declaration saved (#${created?.id || "new"})`);
      await fetchDeclarations();
    } catch (e) {
      setDeclarationCreateErr(e?.message || "Unable to save declaration");
    } finally {
      setDeclarationCreateLoading(false);
    }
  }

  async function openDeclarationDetail(declarationId) {
    if (!declarationId) return;
    setDeclarationDetailErr("");
    setDeclarationRevisionsErr("");
    setDeclarationSubmitErr("");
    setDeclarationSubmitResult(null);
    setDeclarationReadinessErr("");
    setDeclarationSubmitAttemptsErr("");
    setDeclarationPayloadPreviewErr("");
    setDeclarationPayloadPreview(null);
    setSubmitArmStateErr("");
    setDeclarationDetailLoading(true);
    setDeclarationRevisionsLoading(true);
    setDeclarationReadinessLoading(true);
    setDeclarationSubmitAttemptsLoading(true);
    setSubmitArmStateLoading(true);
    try {
      const [detail, revisions, readiness, submitAttempts, armState] = await Promise.all([
        api(`/api/admin/declarations/${declarationId}`),
        api(`/api/admin/declarations/${declarationId}/revisions`),
        api(`/api/admin/declarations/${declarationId}/submit_readiness`),
        api(`/api/admin/declarations/${declarationId}/submission_attempts`),
        api(`/api/admin/system/submit_arm_state`),
      ]);
      setDeclarationDetail(detail);
      setDeclarationRevisions(Array.isArray(revisions) ? revisions : []);
      setDeclarationReadiness(readiness || null);
      setDeclarationSubmitAttempts(Array.isArray(submitAttempts) ? submitAttempts : []);
      setSubmitArmState(armState || null);
    } catch (e) {
      setDeclarationDetail(null);
      setDeclarationRevisions([]);
      setDeclarationReadiness(null);
      setDeclarationSubmitAttempts([]);
      setSubmitArmState(null);
      setDeclarationDetailErr(e?.message || "Unable to load declaration detail");
      setDeclarationRevisionsErr(e?.message || "Unable to load declaration revisions");
      setDeclarationReadinessErr(e?.message || "Unable to load submit readiness");
      setDeclarationSubmitAttemptsErr(e?.message || "Unable to load submission attempts");
      setSubmitArmStateErr(e?.message || "Unable to load submit arm state");
    } finally {
      setDeclarationDetailLoading(false);
      setDeclarationRevisionsLoading(false);
      setDeclarationReadinessLoading(false);
      setDeclarationSubmitAttemptsLoading(false);
      setSubmitArmStateLoading(false);
    }
  }

  async function rebuildDeclarationRevision() {
    if (!declarationDetail?.id || declarationRebuildLoading) return;
    setDeclarationRebuildErr("");
    setDeclarationRebuildOk("");
    setDeclarationRevisionsErr("");
    setDeclarationRebuildLoading(true);
    try {
      const rebuilt = await api(`/api/admin/declarations/${declarationDetail.id}/rebuild`, {
        method: "POST",
        body: JSON.stringify({ message_type: declarationDetail?.message_type || "IE513" }),
      });
      setDeclarationRebuildOk(`Revision rebuilt (#${rebuilt?.id || "new"}, rev ${rebuilt?.revision_no || "?"})`);
      await fetchDeclarations();
      if (rebuilt?.id) {
        await openDeclarationDetail(rebuilt.id);
      }
    } catch (e) {
      setDeclarationRebuildErr(e?.message || "Unable to rebuild declaration revision");
    } finally {
      setDeclarationRebuildLoading(false);
    }
  }

  async function submitDeclarationSafety() {
    if (!declarationDetail?.id || declarationSubmitLoading) return;
    setDeclarationSubmitErr("");
    setDeclarationSubmitLoading(true);
    try {
      const res = await fetch(`/api/admin/declarations/${declarationDetail.id}/submit`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const text = await res.text();
      let data = null;
      try {
        data = text ? JSON.parse(text) : null;
      } catch {
        data = null;
      }
      if (res.status === 409 && data && typeof data === "object") {
        setDeclarationReadiness(data);
        const blockers = Array.isArray(data.blockers) ? data.blockers.join(", ") : "submit blocked";
        setDeclarationSubmitErr(`Submit blocked: ${blockers || "policy checks failed"}`);
        setDeclarationSubmitResult(null);
        return;
      }
      if (!res.ok) {
        throw new Error(text || res.statusText);
      }
      setDeclarationSubmitResult(data);
      await checkDeclarationReadiness();
      if (declarationDetail?.id) {
        const attempts = await api(`/api/admin/declarations/${declarationDetail.id}/submission_attempts`);
        setDeclarationSubmitAttempts(Array.isArray(attempts) ? attempts : []);
      }
    } catch (e) {
      setDeclarationSubmitErr(e?.message || "Unable to submit declaration");
      setDeclarationSubmitResult(null);
    } finally {
      setDeclarationSubmitLoading(false);
    }
  }

  async function checkDeclarationReadiness() {
    if (!declarationDetail?.id || declarationReadinessLoading) return;
    setDeclarationReadinessErr("");
    setDeclarationReadinessLoading(true);
    try {
      const readiness = await api(`/api/admin/declarations/${declarationDetail.id}/submit_readiness`);
      setDeclarationReadiness(readiness || null);
    } catch (e) {
      setDeclarationReadiness(null);
      setDeclarationReadinessErr(e?.message || "Unable to load submit readiness");
    } finally {
      setDeclarationReadinessLoading(false);
    }
  }

  async function refreshSubmitArmState() {
    setSubmitArmStateErr("");
    setSubmitArmStateLoading(true);
    try {
      const state = await api("/api/admin/system/submit_arm_state");
      setSubmitArmState(state || null);
    } catch (e) {
      setSubmitArmState(null);
      setSubmitArmStateErr(e?.message || "Unable to load submit arm state");
    } finally {
      setSubmitArmStateLoading(false);
    }
  }

  async function updateSubmitArmState(nextArmed) {
    if (submitArmStateLoading) return;
    if (nextArmed && !window.confirm("Enable SUBMISSION ARMED state? This unlocks submit path when env lock is ON.")) {
      return;
    }
    setSubmitArmStateErr("");
    setSubmitArmStateLoading(true);
    try {
      const updated = await api("/api/admin/system/submit_arm_state", {
        method: "PUT",
        body: JSON.stringify({ armed: Boolean(nextArmed) }),
      });
      setSubmitArmState(updated || null);
      await checkDeclarationReadiness();
    } catch (e) {
      setSubmitArmStateErr(e?.message || "Unable to update submit arm state");
    } finally {
      setSubmitArmStateLoading(false);
    }
  }

  async function buildEmVartaiPayloadPreview() {
    if (!declarationDetail?.id || declarationPayloadPreviewLoading) return;
    setDeclarationPayloadPreviewErr("");
    setDeclarationPayloadPreviewLoading(true);
    try {
      const preview = await api(`/api/admin/declarations/${declarationDetail.id}/em_vartai_payload_preview`, {
        method: "POST",
        body: "{}",
      });
      setDeclarationPayloadPreview(preview || null);
    } catch (e) {
      setDeclarationPayloadPreview(null);
      setDeclarationPayloadPreviewErr(e?.message || "Unable to build EM-VARTAI payload preview");
    } finally {
      setDeclarationPayloadPreviewLoading(false);
    }
  }

  async function attachLrnToAttempt(attemptId) {
    if (!attemptId || submissionActionId === attemptId) return;
    const lrnInput = window.prompt("Įveskite LRN:");
    if (lrnInput == null) return;
    const lrn = lrnInput.trim();
    if (!lrn) {
      setSubmissionActionErr("LRN required");
      return;
    }
    const dateHintInput = window.prompt("Date hint (YYYY-MM-DD), optional:", "");
    const dateHint = (dateHintInput || "").trim();
    setSubmissionActionErr("");
    setSubmissionActionId(attemptId);
    setSubmissionActionType("attach_lrn");
    try {
      await api(`/api/orders/${id}/submissions/${attemptId}/attach_lrn`, {
        method: "POST",
        body: JSON.stringify({
          lrn,
          date_hint: dateHint || null,
        }),
      });
      await fetchSubmissions();
    } catch (e) {
      setSubmissionActionErr(e?.message || String(e));
    } finally {
      setSubmissionActionId(null);
      setSubmissionActionType("");
    }
  }

  async function pollRemoteAttempt(attemptId) {
    if (!attemptId || submissionActionId === attemptId) return;
    setSubmissionActionErr("");
    setSubmissionActionId(attemptId);
    setSubmissionActionType("poll_remote");
    try {
      await api(`/api/orders/${id}/submissions/${attemptId}/poll_remote`, {
        method: "POST",
      });
      await fetchSubmissions();
    } catch (e) {
      setSubmissionActionErr(e?.message || String(e));
    } finally {
      setSubmissionActionId(null);
      setSubmissionActionType("");
    }
  }

  async function fetchAiSuggestions() {
    setAiErr("");
    setAiLoading(true);
    try {
      const res = await api(`/api/orders/${id}/ai`);
      setAiSuggestions(res?.suggestions || null);
    } catch (e) {
      setAiSuggestions(null);
      setAiErr(e?.message || "Unable to load AI suggestions");
    } finally {
      setAiLoading(false);
    }
  }

  async function createSubmission(e) {
    e.preventDefault();
    if (submissionCreating) return;
    setSubmissionCreateErr("");
    setSubmissionCreateOk("");
    setSubmissionActionErr("");
    setSubmissionCreating(true);
    try {
      const providerConfig = {
        mode: submissionMode || "copy",
      };
      const drop = (submissionDropPath || "").trim();
      if (drop) providerConfig.drop_path = drop;
      await api(`/api/orders/${id}/submissions`, {
        method: "POST",
        body: JSON.stringify({
          provider: submissionProvider,
          provider_config: providerConfig,
        }),
      });
      setSubmissionCreateOk("Submission created");
      await fetchSubmissions();
    } catch (e2) {
      setSubmissionCreateErr(e2?.message || String(e2));
    } finally {
      setSubmissionCreating(false);
    }
  }

  async function generateSubmissionXml(submissionId) {
    if (submissionActionId === submissionId) return;
    setSubmissionActionErr("");
    setSubmissionActionId(submissionId);
    setSubmissionActionType("generate");
    try {
      await api(`/api/submissions/${submissionId}/generate_xml`, { method: "POST" });
      await fetchSubmissions();
    } catch (e) {
      setSubmissionActionErr(e?.message || String(e));
    } finally {
      setSubmissionActionId(null);
      setSubmissionActionType("");
    }
  }

  async function exportSubmissionBundle(submissionId) {
    if (submissionActionId === submissionId) return;
    setSubmissionActionErr("");
    setSubmissionActionId(submissionId);
    setSubmissionActionType("export");
    try {
      await api(`/api/submissions/${submissionId}/export_bundle`, { method: "POST" });
      await fetchSubmissions();
    } catch (e) {
      setSubmissionActionErr(e?.message || String(e));
    } finally {
      setSubmissionActionId(null);
      setSubmissionActionType("");
    }
  }

  async function downloadSubmissionArtifact(submissionId, artifactPath, fallbackName) {
    setSubmissionsErr("");
    try {
      const encoded = encodeURIComponent(artifactPath).replaceAll("%2F", "/");
      const res = await fetch(`/api/submissions/${submissionId}/artifacts/${encoded}`, {
        method: "GET",
        credentials: "include",
      });
      if (!res.ok) {
        const text = await res.text().catch(() => "");
        throw new Error(text || res.statusText);
      }
      const blob = await res.blob();
      const cd = res.headers.get("Content-Disposition");
      const fallback = fallbackName || artifactPath.split("/").pop() || "artifact";
      const filename = parseFilenameFromDisposition(cd, fallback);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setSubmissionsErr(e?.message || String(e));
    }
  }

  async function downloadSubmissionBundleZip(submissionId) {
    setSubmissionsErr("");
    try {
      const res = await fetch(`/api/submissions/${submissionId}/artifacts/bundle_zip`, {
        method: "GET",
        credentials: "include",
      });
      if (!res.ok) {
        const text = await res.text().catch(() => "");
        throw new Error(text || res.statusText);
      }
      const blob = await res.blob();
      const cd = res.headers.get("Content-Disposition");
      const filename = parseFilenameFromDisposition(cd, `submission_${submissionId}_bundle.zip`);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setSubmissionsErr(e?.message || String(e));
    }
  }

  async function loadDeclarationIfExists() {
    setDeclErr("");
    setDeclLoading(true);
    try {
      const r = await api(`/api/orders/${id}/declaration_data`);
      setDeclLoaded(true);
      setDeclMessageType(r.message_type || "IE513");
      setDeclJsonText(safeJsonStringify(r.data_json || {}));
      setDeclValidation(r.validation || null);
    } catch (e) {
      // If not found -> just treat as "no declaration yet"
      const msg = e.message || String(e);
      if (String(msg).includes("404")) {
        setDeclLoaded(false);
        setDeclValidation(null);
      } else {
        setDeclErr(msg);
      }
    } finally {
      setDeclLoading(false);
    }
  }

  async function load() {
    setErr("");
    setLoading(true);
    setEmailResendErr("");
    setCoveragesErr("");
    try {
      const o = await api(`/api/orders/${id}`);
      setOrder(o);
    } catch (e) {
      setErr(e.message || String(e));
      setOrder(null);
      setTimeline([]);
      setCoverages([]);
      setBillingEvents([]);
      setEmailStatus(null);
      setSubmissions([]);
      setSubmissionsErr("");
      setSelectedSubmissionId("");
      setSubmissionMessages([]);
      setSubmissionMessagesErr("");
      setSelectedSubmissionMessageId("");
      setSelectedSubmissionMessage(null);
      setSubmissionMessageDetailErr("");
      setDeclLoaded(false);
      setDeclValidation(null);
      setAiSuggestions(null);
      setAiErr("");
      setDeclarations([]);
      setDeclarationDetail(null);
      setDeclarationRevisions([]);
      setDeclarationSubmitResult(null);
      setDeclarationSubmitErr("");
      setDeclarationReadiness(null);
      setDeclarationReadinessErr("");
      setLoading(false);
      return;
    }

    await fetchDocs();

    try {
      const t = await api(`/api/orders/${id}/timeline`);
      setTimeline(Array.isArray(t) ? t : []);

      try {
        const c = await api(`/api/orders/${id}/document_coverages`);
        setCoverages(Array.isArray(c) ? c : []);
        setCoveragesErr("");
      } catch {
        setCoverages([]);
        setCoveragesErr("Unable to load document requirements");
      }

      const be = await api(`/api/orders/${id}/billing_events`);
      setBillingEvents(Array.isArray(be) ? be : []);

      await fetchEmailStatus();
      await fetchSubmissions();
      await fetchAiSuggestions();
      await fetchDraft();
      await fetchDeclarations();

      // Phase D: load declaration if exists (do not fail whole page on 404)
      await loadDeclarationIfExists();
    } finally {
      setLoading(false);
    }
  }

  async function resendEmail() {
    setEmailResendErr("");
    if (!emailStatus?.template) {
      setEmailResendErr("No template available to resend");
      return;
    }
    if (emailResendSending) return;

    const to = normalizeEmail(emailTo || emailStatus?.to || "");
    if (!isEmailValid(to)) {
      setEmailResendErr("Invalid email address");
      return;
    }

    setEmailResendSending(true);
    try {
      await api(`/api/orders/${id}/notify-email`, {
        method: "POST",
        body: JSON.stringify({ template: emailStatus.template, to }),
      });
      await fetchEmailStatus();
    } catch (e) {
      setEmailResendErr(e.message || String(e));
    } finally {
      setEmailResendSending(false);
    }
  }

  async function openEmailPreview() {
    setEmailPreviewErr("");
    setEmailPreviewData(null);
    setEmailPreviewLoading(true);
    setEmailPreviewOpen(true);

    if (!emailStatus?.template) {
      setEmailPreviewErr("No template available to resend");
      setEmailPreviewLoading(false);
      return;
    }

    const to = normalizeEmail(emailTo || emailStatus?.to || "");
    if (!isEmailValid(to)) {
      setEmailPreviewErr("Invalid email address");
      setEmailPreviewLoading(false);
      return;
    }

    try {
      const res = await api(`/api/orders/${id}/notify-email/preview`, {
        method: "POST",
        body: JSON.stringify({ to, template: emailStatus.template }),
      });
      setEmailPreviewData(res);
    } catch (e) {
      const msg = e?.message || String(e);
      if (msg.includes("403")) {
        setEmailPreviewErr("Forbidden");
      } else if (msg.includes("422")) {
        setEmailPreviewErr(msg);
      } else {
        setEmailPreviewErr("Unable to load preview");
      }
    } finally {
      setEmailPreviewLoading(false);
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    if (isBundlePdf) setDocType("other");
  }, [isBundlePdf]);
  async function upload(e) {
    e.preventDefault();
    if (!file) return;

    setUploading(true);
    setErr("");
    setUploadErr("");
    setUploadOk("");
    try {
      const fd = new FormData();
      const effectiveType = isBundlePdf ? "other" : docType;
      if (!effectiveType) throw new Error("doc_type required");
      fd.append("doc_type", effectiveType);
      fd.append("file", file);
      if (isBundlePdf) fd.append("covered_doc_types", JSON.stringify(Object.entries(bundleCovers).filter(([, value]) => value).map(([key]) => key)));

      const res = await fetch(`/api/orders/${id}/documents`, {
        method: "POST",
        credentials: "include",
        body: fd,
      });

      if (!res.ok) {
        let msg = "";
        try {
          msg = JSON.stringify(await res.json());
        } catch {
          msg = await res.text();
        }
        if (res.status === 422) {
          throw new Error(msg || "Invalid document data");
        }
        throw new Error("Upload failed, try again");
      }

      const createdDoc = await res.json();

      setFile(null);

      if (isBundlePdf && createdDoc?.id) {
        const covered = Object.entries(bundleCovers)
          .filter(([, v]) => v)
          .map(([k]) => k);

        if (covered.length > 0) {
          await api(`/api/orders/${id}/documents/${createdDoc.id}/coverages`, {
            method: "POST",
            body: JSON.stringify({ covered_doc_types: covered }),
          });
        }
      }

      await fetchDocs();
      try {
        const c = await api(`/api/orders/${id}/document_coverages`);
        setCoverages(Array.isArray(c) ? c : []);
        setCoveragesErr("");
      } catch {
        setCoverages([]);
        setCoveragesErr("Unable to load document requirements");
      }
      setUploadOk(res.status === 202 ? "Failas gautas. Laukiama saugos patikros ir nuskaitymo." : "Uploaded");
    } catch (e2) {
      setUploadErr(e2.message || String(e2));
    } finally {
      setUploading(false);
    }
  }

  async function addComment(e) {
    e.preventDefault();
    const text = comment.trim();
    if (!text) return;

    setCommenting(true);
    setErr("");
    try {
      await api(`/api/orders/${id}/timeline/comment`, {
        method: "POST",
        body: JSON.stringify({ comment: text }),
      });
      setComment("");
      const t = await api(`/api/orders/${id}/timeline`);
      setTimeline(Array.isArray(t) ? t : []);
    } catch (e2) {
      setErr(e2.message || String(e2));
    } finally {
      setCommenting(false);
    }
  }

  async function setStatus(newStatus) {
    if (!order) return;

    setErr("");
    try {
      await api(`/api/orders/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: newStatus }),
      });
      await load();
    } catch (e) {
      setErr(e.message || String(e));
    }
  }

  function initDeclarationTemplate() {
    const t = declMessageType || "IE513";
    const obj = defaultDeclarationJson(t);
    setDeclJsonText(safeJsonStringify(obj));
    setDeclValidation(null);
    setDeclErr("");
  }

  async function saveDeclaration() {
    setDeclErr("");
    setDeclSaving(true);
    try {
      let parsed = null;
      try {
        parsed = JSON.parse(declJsonText);
      } catch (e) {
        throw new Error("JSON parse error: patikrink Declaration JSON (netaisyklinga struktūra).");
      }

      const res = await api(`/api/orders/${id}/declaration_data`, {
        method: "PUT",
        body: JSON.stringify({
          message_type: declMessageType,
          data_json: parsed,
        }),
      });

      setDeclLoaded(true);
      setDeclValidation(res.validation || null);
      // normalize pretty JSON after save
      setDeclJsonText(safeJsonStringify(res.data_json || parsed));
    } catch (e) {
      setDeclErr(e.message || String(e));
    } finally {
      setDeclSaving(false);
    }
  }

  async function validateDeclaration() {
    setDeclErr("");
    setDeclValidating(true);
    try {
      const v = await api(`/api/orders/${id}/declaration_data/validate`, { method: "POST" });
      setDeclValidation(v);
    } catch (e) {
      setDeclErr(e.message || String(e));
    } finally {
      setDeclValidating(false);
    }
  }

  const declErrors = declValidation?.issues?.filter((i) => i.severity === "error") || [];
  const declWarnings = declValidation?.issues?.filter((i) => i.severity === "warn") || [];

  return (
    <div ref={detailRoot} style={{ fontFamily: "Arial", padding: 24, maxWidth: 1000, background: "#f2f5f7", color: "#202a30", minHeight: "100vh" }}>
      {originalPreview && <OrderOriginalPreview key={`${id}:${originalPreview.id}:${originalPreview.sha256}`}
        doc={originalPreview} orderId={Number(id)} onClose={() => setOriginalPreview(null)} />}
      <div style={{ marginBottom: 12 }}>
        <Link to="/orders"> Back</Link>
      </div>

      <h1>Order #{id}</h1>

      {loading && <div style={{ marginTop: 12 }}>Loading...</div>}

      {err && (
        <div style={{ marginTop: 12, padding: 12, border: "1px solid #c98787", background: "#fee2e2" }}>
          <b>Error:</b> {err}
        </div>
      )}

      {!loading && !err && order && (
        <div
          style={{
            marginTop: 12,
            padding: 14,
            borderRadius: 12,
            border:
              nextStep.tone === "warning"
                ? "1px solid #f59e0b"
                : nextStep.tone === "success"
                  ? "1px solid #10b981"
                  : "1px solid #aeb8bf",
            background:
              nextStep.tone === "warning"
                ? "#fef3c7"
                : nextStep.tone === "success"
                  ? "#dcfce7"
                  : "#ffffff",
          }}
        >
          <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
            <span
              style={{
                padding: "4px 10px",
                borderRadius: 999,
                fontSize: 12,
                fontWeight: 800,
                background: statusUi.badgeBg,
                color: statusUi.badgeFg,
                border: `1px solid ${statusUi.badgeBorder}`,
              }}
            >
              {statusUi.label}
            </span>
            <div style={{ fontWeight: 800, fontSize: 16 }}>{nextStep.title}</div>
          </div>
          <div style={{ marginTop: 6, opacity: 0.9 }}>{nextStep.message}</div>
          {order.status === "waiting_client" && missingInfoSummary ? (
            <div style={{ marginTop: 6, color: "#854d0e" }}>
              Reason: <b>{missingInfoSummary}</b>
            </div>
          ) : null}
          {order.status !== "waiting_client" && hasOpenTasks ? (
            <div style={{ marginTop: 6, color: "#854d0e" }}>
              <b>Yra atvirų užduočių</b>
            </div>
          ) : null}
          <div style={{ marginTop: 10, display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button
              type="button"
              onClick={() => scrollToSection('documents-section')}
              style={{
                padding: "8px 14px",
                background: nextStep.tone === "warning" ? "#f59e0b" : "#e9ecee",
                color: nextStep.tone === "warning" ? "#202a30" : "#202a30",
                border: "1px solid #aeb8bf",
                borderRadius: 6,
                fontWeight: 700,
                cursor: "pointer",
              }}
            >
              Upload documents
            </button>
            {canChangeStatus ? (
              <button
                type="button"
                onClick={() => scrollToSection('status-actions-section')}
                style={{
                  padding: "8px 14px",
                  background: "#e9ecee",
                  color: "#202a30",
                  border: "1px solid #aeb8bf",
                  borderRadius: 6,
                  fontWeight: 700,
                  cursor: "pointer",
                }}
              >
                Change status
              </button>
            ) : null}
          </div>
        </div>
      )}

      {!loading && !err && order && (
        <div style={{ marginTop: 12, padding: 12, border: "1px solid #aeb8bf", borderRadius: 10, background: "#ffffff" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
            <div style={{ fontWeight: 700 }}>AI advisory</div>
            <button type="button" onClick={fetchAiSuggestions} style={{ padding: "6px 10px" }} disabled={aiLoading}>
              {aiLoading ? "Refreshing..." : "Refresh"}
            </button>
          </div>
          {aiErr ? (
            <div style={{ marginTop: 8, color: "#991b1b", fontSize: 12 }}>
              {aiErr}
            </div>
          ) : null}
          {!aiLoading && !aiErr && aiSuggestions ? (
            <div style={{ marginTop: 10, display: "grid", gap: 10 }}>
              <div style={{ fontSize: 12, opacity: 0.8 }}>
                Confidence: <b>{aiSuggestions.confidence}</b>
              </div>
              <div>
                <div style={{ fontWeight: 700, marginBottom: 6 }}>Risk flags</div>
                {(aiSuggestions.risk_flags || []).length === 0 ? (
                  <div style={{ fontSize: 13, opacity: 0.8 }}>No risk flags.</div>
                ) : (
                  <div style={{ display: "grid", gap: 6 }}>
                    {aiSuggestions.risk_flags.map((f, idx) => (
                      <div key={`${f.code || "flag"}-${idx}`} style={{ padding: 8, borderRadius: 8, background: "#fee2e2", color: "#991b1b" }}>
                        <div style={{ fontSize: 12, opacity: 0.8 }}>{f.code || "risk"}</div>
                        <div>{f.message || "Risk detected"}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div>
                <div style={{ fontWeight: 700, marginBottom: 6 }}>Recommendations</div>
                {(aiSuggestions.recommendations || []).length === 0 ? (
                  <div style={{ fontSize: 13, opacity: 0.8 }}>No recommendations.</div>
                ) : (
                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                    {(aiSuggestions.recommendations || []).map((r, idx) => (
                      <li key={`${idx}-${r}`} style={{ marginBottom: 4 }}>{r}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ) : null}
        </div>
      )}

      {!loading && !err && order && (
        <div style={{ marginTop: 12, padding: 12, border: "1px solid #ccc" }}>
          <div><b>Order No:</b> {order.order_no}</div>
          <div style={{ marginTop: 6 }}><b>Title:</b> {order.title}</div>
          <div style={{ marginTop: 6 }}>
            <b>Status:</b> {order.status}
          </div>
          <div style={{ marginTop: 6 }}><b>Created:</b> {formatDateTime(order.created_at)}</div>
          <div style={{ marginTop: 10 }}>
            <b>Email:</b>{" "}
            {emailStatusLoading ? (
              <span
                style={{
                  marginLeft: 6,
                  padding: "2px 8px",
                  borderRadius: 999,
                  fontSize: 12,
                  fontWeight: 700,
                  background: "#dbeafe",
                  color: "#202a30",
                }}
              >
                PENDING
              </span>
            ) : emailStatus?.status && emailStatus.status !== "none" ? (
              <span
                style={{
                  marginLeft: 6,
                  padding: "2px 8px",
                  borderRadius: 999,
                  fontSize: 12,
                  fontWeight: 700,
                  background: emailStatus.status === "sent" ? "#dcfce7" : "#fee2e2",
                  color: "#202a30",
                }}
              >
                {emailStatus.status === "sent" ? "SENT" : "FAILED"}
              </span>
            ) : (
              <span style={{ opacity: 0.8, marginLeft: 6 }}>none</span>
            )}

            {emailStatusErr ? (
              <div style={{ marginTop: 6, color: "#991b1b", fontSize: 12 }}>
                {emailStatusErr}{" "}
                <button type="button" onClick={fetchEmailStatus} style={{ padding: "4px 8px", marginLeft: 6 }}>
                  Retry
                </button>
              </div>
            ) : null}

            {emailStatus?.status && emailStatus.status !== "none" ? (
              <div style={{ marginTop: 6, opacity: 0.85, fontSize: 12 }}>
                <div><b>Template:</b> {emailStatus.template || "-"}</div>
                <div><b>To:</b> {emailStatus.to || "-"}</div>
                <div><b>At:</b> {formatDateTime(emailStatus.ts_utc)}</div>
                {emailStatus.status === "failed" && emailStatus.error ? (
                  <div style={{ marginTop: 4, color: "#991b1b" }}>
                    <b>Error:</b> {emailStatus.error}
                  </div>
                ) : null}
              </div>
            ) : null}
            {canChangeStatus ? (
              <div style={{ marginTop: 8, display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <input
                  value={emailTo}
                  onChange={(e) => setEmailTo(e.target.value)}
                  placeholder="Recipient email"
                  style={{
                    padding: "6px 10px",
                    borderRadius: 6,
                    border: "1px solid #aeb8bf",
                    background: "#e9ecee",
                    color: "#202a30",
                    minWidth: 220,
                  }}
                />
                <button
                  type="button"
                  onClick={resendEmail}
                  disabled={
                    emailResendSending ||
                    !emailStatus?.template ||
                    !isEmailValid(normalizeEmail(emailTo || emailStatus?.to || ""))
                  }
                  style={{
                    padding: "6px 10px",
                    borderRadius: 6,
                    border: "1px solid #aeb8bf",
                    background: "#e9ecee",
                    color: "#202a30",
                    fontWeight: 700,
                    cursor: emailResendSending ? "not-allowed" : "pointer",
                    opacity: emailResendSending ? 0.6 : 1,
                  }}
                >
                  {emailResendSending ? "Sending..." : "Resend email"}
                </button>
                <button
                  type="button"
                  onClick={openEmailPreview}
                  disabled={
                    emailPreviewLoading ||
                    !emailStatus?.template ||
                    !isEmailValid(normalizeEmail(emailTo || emailStatus?.to || ""))
                  }
                  style={{
                    padding: "6px 10px",
                    borderRadius: 6,
                    border: "1px solid #aeb8bf",
                    background: "#ffffff",
                    color: "#202a30",
                    fontWeight: 700,
                    cursor: emailPreviewLoading ? "not-allowed" : "pointer",
                    opacity: emailPreviewLoading ? 0.6 : 1,
                  }}
                >
                  {emailPreviewLoading ? "Loading..." : "Preview"}
                </button>
                {emailResendErr ? (
                  <span style={{ color: "#991b1b", fontSize: 12 }}>Error: {emailResendErr}</span>
                ) : null}
                {!emailStatus?.template ? (
                  <span style={{ color: "#854d0e", fontSize: 12 }}>
                    No template available to resend
                  </span>
                ) : null}
                {emailTo && !isEmailValid(normalizeEmail(emailTo)) ? (
                  <span style={{ color: "#854d0e", fontSize: 12 }}>
                    Invalid email format
                  </span>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      )}

      {emailPreviewOpen ? (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.6)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 1000,
          }}
        >
          <div
            style={{
              background: "#f2f5f7",
              color: "#202a30",
              border: "1px solid #aeb8bf",
              borderRadius: 10,
              width: "min(720px, 92vw)",
              maxHeight: "80vh",
              overflow: "auto",
              padding: 16,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div style={{ fontWeight: 700 }}>Email preview</div>
              <button
                type="button"
                onClick={() => {
                  setEmailPreviewOpen(false);
                  setEmailPreviewErr("");
                  setEmailPreviewData(null);
                }}
                style={{
                  padding: "6px 10px",
                  borderRadius: 6,
                  border: "1px solid #aeb8bf",
                  background: "#e9ecee",
                  color: "#202a30",
                }}
              >
                Close
              </button>
            </div>

            {emailPreviewLoading ? (
              <div style={{ marginTop: 12, opacity: 0.8 }}>Loading preview...</div>
            ) : emailPreviewErr ? (
              <div style={{ marginTop: 12, color: "#991b1b" }}>{emailPreviewErr}</div>
            ) : emailPreviewData ? (
              <div style={{ marginTop: 12 }}>
                <div style={{ marginBottom: 10 }}>
                  <b>Subject:</b> {emailPreviewData.subject || "-"}
                </div>
                <div style={{ marginBottom: 8 }}>
                  <b>Body:</b>
                </div>
                <pre
                  style={{
                    whiteSpace: "pre-wrap",
                    background: "#ffffff",
                    padding: 12,
                    borderRadius: 8,
                    border: "1px solid #aeb8bf",
                    fontFamily: "Consolas, monospace",
                    fontSize: 12,
                  }}
                >
                  {emailPreviewData.body_text || "(empty)"}
                </pre>
              </div>
            ) : (
              <div style={{ marginTop: 12, opacity: 0.8 }}>No preview data.</div>
            )}
          </div>
        </div>
      ) : null}

      {/* Phase D: Declaration Data (minimal) */}
      {!loading && !err && order ? (
        <div style={{ marginTop: 20, padding: 12, border: "1px solid #aeb8bf", background: "#ffffff", borderRadius: 10 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
            <h2 style={{ margin: 0 }}>Declaration (Phase D)</h2>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
              <label style={{ display: "flex", gap: 8, alignItems: "center", fontWeight: 700 }}>
                message_type
                <select
                  value={declMessageType}
                  onChange={(e) => setDeclMessageType(e.target.value)}
                  style={{ padding: 8, background: "#f2f5f7", color: "#202a30", border: "1px solid #aeb8bf", borderRadius: 8 }}
                >
                  {DECLARATION_MESSAGE_TYPES.map((t) => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </label>

              <button
                type="button"
                onClick={initDeclarationTemplate}
                style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid #aeb8bf", background: "#f2f5f7", color: "#202a30", cursor: "pointer" }}
              >
                Init template
              </button>

              <button
                type="button"
                onClick={loadDeclarationIfExists}
                disabled={declLoading}
                style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid #aeb8bf", background: "#f2f5f7", color: "#202a30", cursor: "pointer", opacity: declLoading ? 0.6 : 1 }}
              >
                {declLoading ? "Loading..." : "Reload"}
              </button>

              {!isClient ? (
                <>
                  <button
                    type="button"
                    onClick={saveDeclaration}
                    disabled={declSaving}
                    style={{ padding: "8px 12px", borderRadius: 8, border: "none", background: "#2563eb", color: "#fff", fontWeight: 800, cursor: "pointer", opacity: declSaving ? 0.6 : 1 }}
                  >
                    {declSaving ? "Saving..." : "Save (PUT)"}
                  </button>

                  <button
                    type="button"
                    onClick={validateDeclaration}
                    disabled={declValidating}
                    style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid #aeb8bf", background: "#e9ecee", color: "#202a30", fontWeight: 800, cursor: "pointer", opacity: declValidating ? 0.6 : 1 }}
                  >
                    {declValidating ? "Validating..." : "Validate (POST)"}
                  </button>
                </>
              ) : (
                <span style={{ opacity: 0.85, fontSize: 12 }}>
                  Client režime: Declaration redaguoti negalima (Phase D).
                </span>
              )}
            </div>
          </div>

          <div style={{ marginTop: 10, display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
            <span style={{ opacity: 0.85 }}>
              Status: <b>{declLoaded ? "loaded" : "none"}</b>
            </span>
            {declValidation ? (
              <span style={{ opacity: 0.85 }}>
                Validation: <b>{declValidation.level}</b> /{" "}
                <b style={{ color: declValidation.status === "valid" ? "#166534" : "#991b1b" }}>
                  {declValidation.status}
                </b>
              </span>
            ) : (
              <span style={{ opacity: 0.75 }}>Validation: -</span>
            )}
          </div>

          {declErr ? (
            <div style={{ marginTop: 10, padding: 10, border: "1px solid #c98787", background: "#fee2e2", borderRadius: 8 }}>
              <b>Declaration error:</b> {declErr}
            </div>
          ) : null}

          {declValidation && (declErrors.length > 0 || declWarnings.length > 0) ? (
            <div style={{ marginTop: 10, padding: 10, border: "1px solid #aeb8bf", borderRadius: 8, background: "#f2f5f7" }}>
              <b>Checklist</b>
              {declErrors.length > 0 ? (
                <div style={{ marginTop: 8, color: "#991b1b" }}>
                  <b>Errors ({declErrors.length}):</b>
                  <ul style={{ marginTop: 6 }}>
                    {declErrors.map((i, idx) => (
                      <li key={`${i.json_path}-${idx}`}>
                        <b>{i.json_path}</b>: {i.message_lt} <span style={{ opacity: 0.7 }}>({i.code})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <div style={{ marginTop: 8, color: "#166534" }}>
                  <b>No errors.</b>
                </div>
              )}

              {declWarnings.length > 0 ? (
                <div style={{ marginTop: 8, color: "#854d0e" }}>
                  <b>Warnings ({declWarnings.length}):</b>
                  <ul style={{ marginTop: 6 }}>
                    {declWarnings.map((i, idx) => (
                      <li key={`${i.json_path}-${idx}`}>
                        <b>{i.json_path}</b>: {i.message_lt} <span style={{ opacity: 0.7 }}>({i.code})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ) : null}

          <div style={{ marginTop: 12 }}>
            <textarea
              value={declJsonText}
              onChange={(e) => setDeclJsonText(e.target.value)}
              spellCheck={false}
              style={{
                width: "100%",
                minHeight: 280,
                fontFamily: "Consolas, monospace",
                fontSize: 12,
                padding: 12,
                borderRadius: 10,
                border: "1px solid #aeb8bf",
                background: "#f2f5f7",
                color: "#202a30",
              }}
            />
            <div style={{ marginTop: 6, opacity: 0.7, fontSize: 12 }}>
              Tip: čia laikom normalized JSON snapshot (Phase D). “Save” daro PUT, “Validate” daro POST validate.
            </div>
          </div>
        </div>
      ) : null}
      {!loading && !err && order ? (
        <ValidationReports orderId={order?.id} />
      ) : null}
      {!loading && !err && order ? (
        <div style={{ marginTop: 20, padding: 12, border: "1px solid #ccc" }}>
          <h2 style={{ marginTop: 0 }}>Billing events</h2>

          {billingEvents.length === 0 ? (
            <div style={{ opacity: 0.8 }}>No billing events yet.</div>
          ) : (
            <div style={{ marginTop: 16, overflowX: "auto" }}>
              <table width="100%" cellPadding="10" style={{ borderCollapse: "collapse" }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf" }}>
                    <th>ID</th>
                    <th>Service</th>
                    <th>Qty</th>
                    <th>Unit price</th>
                    <th>Amount</th>
                    <th>VAT</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {billingEvents.map((b) => (
                    <tr key={b.id} style={{ borderBottom: "1px solid #aeb8bf" }}>
                      <td>{b.id}</td>
                      <td>
                        <b>{b.service_code}</b>
                        <div style={{ opacity: 0.8, fontSize: 12 }}>{b.service_name}</div>
                      </td>
                      <td>{b.qty}</td>
                      <td>{formatMoney(b.unit_price)}</td>
                      <td><b>{formatMoney(b.amount)}</b></td>
                      <td>{b.vat_rate}</td>
                      <td style={{ opacity: 0.8 }}>{formatDateTime(b.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div style={{ marginTop: 10, opacity: 0.75 }}>
            Įvykiai naudojami apskaitos CSV eksportui (Contour).
          </div>
        </div>
      ) : null}

      {!loading && !err && order && canChangeStatus ? (
        <div id="status-actions-section" style={{ marginTop: 12, padding: 12, border: "1px solid #ccc" }}>
          <b>Status actions (admin/manager)</b>
          <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              onClick={() => setStatus("in_review")}
              style={{
                padding: "8px 12px",
                background: order.status === "in_review" ? "#2563eb" : "#e9ecee",
                color: order.status === "in_review" ? "#ffffff" : "#202a30",
                border: order.status === "in_review" ? "1px solid #3b82f6" : "1px solid #aeb8bf",
                borderRadius: 6,
                fontWeight: order.status === "in_review" ? 700 : 500,
                cursor: "pointer",
              }}
            >
              in_review
            </button>
            <button
              onClick={() => setStatus("waiting_client")}
              style={{
                padding: "8px 12px",
                background: order.status === "waiting_client" ? "#2563eb" : "#e9ecee",
                color: order.status === "waiting_client" ? "#ffffff" : "#202a30",
                border: order.status === "waiting_client" ? "1px solid #3b82f6" : "1px solid #aeb8bf",
                borderRadius: 6,
                fontWeight: order.status === "waiting_client" ? 700 : 500,
                cursor: "pointer",
              }}
            >
              waiting_client
            </button>
            <button
              onClick={() => setStatus("prepared")}
              disabled={!canMarkPreparedWithBundle}
              style={{
                padding: "8px 12px",
                background: order.status === "prepared" ? "#2563eb" : "#e9ecee",
                color: order.status === "prepared" ? "#ffffff" : "#202a30",
                border: order.status === "prepared" ? "1px solid #3b82f6" : "1px solid #aeb8bf",
                borderRadius: 6,
                fontWeight: order.status === "prepared" ? 700 : 500,
                cursor: !canMarkPreparedWithBundle ? "not-allowed" : "pointer",
                opacity: !canMarkPreparedWithBundle ? 0.5 : 1,
              }}
            >
              prepared
            </button>
            <button
              onClick={() => setStatus("submitted")}
              style={{
                padding: "8px 12px",
                background: order.status === "submitted" ? "#2563eb" : "#e9ecee",
                color: order.status === "submitted" ? "#ffffff" : "#202a30",
                border: order.status === "submitted" ? "1px solid #3b82f6" : "1px solid #aeb8bf",
                borderRadius: 6,
                fontWeight: order.status === "submitted" ? 700 : 500,
                cursor: "pointer",
              }}
            >
              submitted
            </button>
            <button
              onClick={() => setStatus("released")}
              style={{
                padding: "8px 12px",
                background: order.status === "released" ? "#2563eb" : "#e9ecee",
                color: order.status === "released" ? "#ffffff" : "#202a30",
                border: order.status === "released" ? "1px solid #3b82f6" : "1px solid #aeb8bf",
                borderRadius: 6,
                fontWeight: order.status === "released" ? 700 : 500,
                cursor: "pointer",
              }}
            >
              released
            </button>
            <button
              onClick={() => setStatus("done")}
              style={{
                padding: "8px 12px",
                background: order.status === "done" ? "#2563eb" : "#e9ecee",
                color: order.status === "done" ? "#ffffff" : "#202a30",
                border: order.status === "done" ? "1px solid #3b82f6" : "1px solid #aeb8bf",
                borderRadius: 6,
                fontWeight: order.status === "done" ? 700 : 500,
                cursor: "pointer",
              }}
            >
              done
            </button>
          </div>

          <div style={{ marginTop: 8, opacity: 0.8 }}>
            Current: <b>{order.status}</b>
          </div>

          <div style={{ marginTop: 14, padding: 12, background: "#ffffff", border: "1px solid #aeb8bf", borderRadius: 8 }}>
            <b>Required for prepared</b>
            <div style={{ marginTop: 10, display: "flex", gap: 10, flexWrap: "wrap" }}>
              {REQUIRED_FOR_PREPARED.map((t) => {
                const isCovered = !presentDocTypes.has(t) && coveredDocTypes.has(t);

                return (
                  <span
                    key={t}
                    style={{
                      padding: "4px 10px",
                      borderRadius: 999,
                      fontSize: 12,
                      fontWeight: 700,
                      border: "1px solid #aeb8bf",
                      background: presentDocTypes.has(t) ? "#dcfce7" : isCovered ? "#fef3c7" : "#fee2e2",
                      color: presentDocTypes.has(t) ? "#166534" : isCovered ? "#854d0e" : "#991b1b",
                    }}
                  >
                    {presentDocTypes.has(t) ? "✓" : isCovered ? "🟨" : "⛔"} {t}
                  </span>
                );
              })}
            </div>

            {!canMarkPrepared ? (
              hasBundle ? (
                <div style={{ marginTop: 10, color: "#854d0e" }}>
                  Missing typed docs: <b>{missingRequired.join(", ")}</b> — covered by bundle PDF (<b>other</b>).
                </div>
              ) : (
                <div style={{ marginTop: 10, color: "#854d0e" }}>
                  Missing: <b>{missingRequired.join(", ")}</b>
                </div>
              )
            ) : (
              <div style={{ marginTop: 10, color: "#166534" }}>
                All required documents uploaded — you can set status to <b>prepared</b>.
              </div>
            )}
          </div>
        </div>
      ) : null}

      {!loading && !err && order && order.status === "waiting_client" ? (
        <div
          style={{
            marginTop: 12,
            padding: 12,
            border: "1px solid #f59e0b",
            background: "#e9ecee",
            color: "#854d0e",
            borderRadius: 8,
          }}
        >
          <b style={{ fontSize: 15 }}>
            Reikia kliento veiksmo:
          </b>{" "}
          papildykite trūkstamus dokumentus.
          <div style={{ marginTop: 6, opacity: 0.9 }}>
            Jei turite kelis dokumentus viename PDF — pažymekite „Viename PDF yra keli dokumentai“ (bundle).
          </div>
          <div style={{ marginTop: 10 }}>
            <button
              type="button"
              onClick={() => scrollToSection('documents-section')}
              style={{
                padding: "8px 14px",
                background: "#f59e0b",
                color: "#202a30",
                border: "none",
                borderRadius: 6,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Įkelti dokumentus
            </button>
          </div>
        </div>
      ) : null}

      <div id="documents-section" style={{ marginTop: 20, padding: 12, border: "1px solid #ccc" }}>
        <h2 style={{ marginTop: 0 }}>4. Užsakymo dokumentai</h2>

        {coveragesErr ? (
          <div style={{ marginTop: 10, padding: 10, border: "1px solid #c98787", background: "#fee2e2" }}>
            {coveragesErr}
          </div>
        ) : coverages.length > 0 ? (
          <div style={{ marginTop: 10, padding: 12, border: "1px solid #aeb8bf", borderRadius: 8, background: "#ffffff" }}>
            <div style={{ fontWeight: 700 }}>What's missing</div>
            {missingRequired.length > 0 ? (
              <>
                <div style={{ marginTop: 6, opacity: 0.85 }}>
                  These documents are required to complete the order.
                </div>
                <div style={{ marginTop: 8, display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {missingRequired.map((t) => (
                    <span
                      key={`missing-${t}`}
                      style={{
                        padding: "4px 10px",
                        borderRadius: 999,
                        fontSize: 12,
                        fontWeight: 700,
                        border: "1px solid #c98787",
                        background: "#fee2e2",
                        color: "#991b1b",
                      }}
                    >
                      ⚠️ {docTypeLabel(t)}
                    </span>
                  ))}
                </div>
                <div style={{ marginTop: 10 }}>
                  <button
                    type="button"
                    onClick={() => {
                      if (missingRequired[0]) setDocType(missingRequired[0]);
                      scrollToSection('documents-section');
                    }}
                    style={{ padding: "8px 12px" }}
                  >
                    Upload missing document
                  </button>
                </div>
              </>
            ) : (
              <div style={{ marginTop: 6, color: "#166534" }}>
                ✔️ All required documents are covered.
              </div>
            )}

            <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap" }}>
              {REQUIRED_FOR_PREPARED.map((t) => {
                const ok = hasRequired(t);
                return (
                  <span
                    key={`req-${t}`}
                    style={{
                      padding: "4px 10px",
                      borderRadius: 999,
                      fontSize: 12,
                      fontWeight: 700,
                      border: "1px solid #aeb8bf",
                      background: ok ? "#dcfce7" : "#fee2e2",
                      color: ok ? "#166534" : "#991b1b",
                    }}
                  >
                    {ok ? "✔️" : "⚠️"} {docTypeLabel(t)}
                  </span>
                );
              })}
            </div>
          </div>
        ) : null}

        <form onSubmit={upload} style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", padding: 12, background: "#ffffff", border: "1px solid #aeb8bf", borderRadius: 8, marginBottom: 12 }}>
          <select
            value={docType}
            onChange={(e) => setDocType(e.target.value)}
            disabled={isBundlePdf}
            style={{ padding: 10, background: "#ffffff", color: "#202a30", border: "1px solid #aeb8bf", borderRadius: 6 }}
          >
            {DOC_TYPES.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>

          <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <input
              type="checkbox"
              checked={isBundlePdf}
              onChange={(e) => setIsBundlePdf(e.target.checked)}
            />
            Viename PDF yra keli dokumentai
          </label>

          {isBundlePdf ? (
            <div style={{ width: "100%", opacity: 0.8 }}>
              Bundle režimas įjungtas: doc_type automatiškai nustatomas į <b>other</b>.
            </div>
          ) : null}

          {isBundlePdf ? (
            <div style={{ width: "100%", marginTop: 8, padding: 10, background: "#ffffff", border: "1px solid #aeb8bf", borderRadius: 8 }}>
              <b>Bundle covers:</b>
              <div style={{ marginTop: 8, display: "flex", gap: 14, flexWrap: "wrap" }}>
                {["invoice", "packing_list", "cmr"].map((k) => (
                  <label key={k} style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <input
                      type="checkbox"
                      checked={bundleCovers[k]}
                      onChange={(e) => setBundleCovers((prev) => ({ ...prev, [k]: e.target.checked }))}
                    />
                    {k}
                  </label>
                ))}
              </div>
              <div style={{ marginTop: 8, opacity: 0.85 }}>
                Pažymek, ka šitas vienas PDF realiai apima. Po ikelimo sistema užregistruos coverages.
              </div>
            </div>
          ) : null}

          <input
            type="file"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            style={{ padding: 6, background: "#ffffff", color: "#202a30", border: "1px solid #aeb8bf", borderRadius: 6 }}
          />

          <button type="submit" disabled={uploading || !file || !docType} style={{ padding: "10px 14px" }}>
            {uploading ? "Uploading..." : "Upload"}
          </button>

          <button type="button" onClick={load} disabled={loading} style={{ padding: "10px 14px" }}>
            Refresh
          </button>

          {uploadErr ? (
            <div style={{ width: "100%", marginTop: 6, color: "#991b1b" }}>
              {uploadErr}
            </div>
          ) : null}
          {uploadOk ? (
            <div style={{ width: "100%", marginTop: 6, color: "#166534" }}>
              {uploadOk}
            </div>
          ) : null}
        </form>

        <div className="wa-table-wrap" style={{ marginTop: 16 }}>
          {docsErr ? (
            <div style={{ padding: 10, border: "1px solid #c98787", background: "#fee2e2" }}>
              {docsErr}
              <div style={{ marginTop: 8 }}>
                <button type="button" onClick={fetchDocs} style={{ padding: "6px 10px" }}>
                  Retry
                </button>
              </div>
            </div>
          ) : null}

          {documentIngests.filter((item) => item.work_status !== "COMPLETE").map((item) => (
            <div key={item.ingest_id} role="status" style={{ marginBottom: 8, color: "#854d0e" }}>
              {item.filename}: {["QUEUED", "RUNNING"].includes(item.work_status)
                ? "Laukiama saugos patikros ir apdorojimo."
                : "Failas užblokuotas arba patikra nepavyko. Kreipkitės į darbuotoją."}
            </div>
          ))}
          {docsLoading ? (
            <div style={{ opacity: 0.8 }}>Loading documents...</div>
          ) : docs.length === 0 ? (
            <div style={{ opacity: 0.8 }}>No documents uploaded yet.</div>
          ) : (
            <table className="wa-table" width="100%" cellPadding="10">
              <thead>
                <tr style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>
                  <th className="wa-col-type wa-nowrap">Type</th>
                  <th className="wa-col-filename wa-nowrap">File name</th>
                  <th className="wa-col-size wa-nowrap">Size</th>
                  <th className="wa-col-uploaded wa-nowrap">Uploaded</th>
                  <th className="wa-col-by wa-nowrap">Qty</th>
                  <th className="wa-col-coverage wa-nowrap">Coverage</th>
                  <th className="wa-col-downloads wa-cell-right wa-nowrap">Downloads</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id} style={{ borderBottom: "1px solid #f0f0f0" }}>
                    <td className="wa-col-type wa-nowrap">
                      {docTypeLabel(d.doc_type)}
                      {d.doc_type_code ? (
                        <div style={{ fontSize: 12, opacity: 0.8 }}>Code: {d.doc_type_code}</div>
                      ) : null}
                    </td>
                    <td
                      className="wa-col-filename wa-ellipsis"
                      title={d.filename_original || "-"}
                    >
                      {d.filename_original || "-"}
                    </td>
                    <td className="wa-col-size wa-nowrap">{formatBytes(d.size) || "-"}</td>
                    <td className="wa-col-uploaded wa-nowrap" style={{ opacity: 0.8 }}>
                      {formatDate(d.uploaded_at) || formatDateTime(d.uploaded_at) || "-"}
                    </td>
                    <td className="wa-col-by wa-nowrap">{d.quantity ?? d.qty ?? "-"}</td>
                    <td className="wa-col-coverage wa-nowrap" style={{ fontSize: 12, opacity: 0.9 }}>
                      {Array.from(coveragesByDocId.get(d.id) || []).length > 0 ? (
                        Array.from(coveragesByDocId.get(d.id)).map((t) => docTypeLabel(t)).join(", ")
                      ) : (
                        "-"
                      )}
                      {me?.role_name === "admin" ? (
                        <div style={{ marginTop: 6 }}>
                          <button
                            type="button"
                            onClick={async () => {
                              const current = Array.from(coveragesByDocId.get(d.id) || []);
                              const input = window.prompt(
                                "Cover doc types (comma separated):",
                                current.join(", ")
                              );
                              if (input == null) return;
                              const types = input
                                .split(",")
                                .map((s) => s.trim())
                                .filter(Boolean);
                              try {
                                await api(`/api/orders/${id}/documents/${d.id}/coverages`, {
                                  method: "POST",
                                  body: JSON.stringify({ covered_doc_types: types }),
                                });
                                await fetchDocs();
                                const c = await api(`/api/orders/${id}/document_coverages`);
                                setCoverages(Array.isArray(c) ? c : []);
                                setCoveragesErr("");
                              } catch {
                                setCoveragesErr("Unable to load document requirements");
                              }
                            }}
                            style={{ padding: "4px 8px", fontSize: 12 }}
                          >
                            Edit
                          </button>
                        </div>
                      ) : null}
                    </td>
                    <td className="wa-col-downloads wa-cell-right wa-nowrap">
                      <div className="wa-actions">
                        {windowActive && orderOriginalUrl(d, Number(id)) ? <a
                          href={orderOriginalUrl(d, Number(id))} download={d.filename_original}
                          aria-label={`4.2. Atsisiųsti originalą — dokumentas ${d.id}: ${d.filename_original || "be pavadinimo"}`}
                          style={{ padding: "6px 10px" }}>4.2. Atsisiųsti originalą</a>
                          : <span aria-disabled="true">4.2. Atsisiųsti originalą</span>}
                        <button type="button" disabled={!windowActive || !orderOriginalUrl(d, Number(id)) || !orderOriginalPreviewMime(d)}
                          aria-label={`4.3. Atverti originalą — dokumentas ${d.id}: ${d.filename_original || "be pavadinimo"}`}
                          onClick={() => setOriginalPreview(d)} style={{ padding: "6px 10px" }}>4.3. Atverti originalą</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {canChangeStatus ? <WorkingResultPanel orderId={Number(id)} /> : null}
      {canChangeStatus ? (
        <div style={{ marginTop: 20, padding: 12, border: "1px solid #ccc" }}>
          <h2 style={{ marginTop: 0 }}>Draft Fields (MVP)</h2>
          {draftLoading ? <div style={{ opacity: 0.8 }}>Loading draft...</div> : null}
          {draftErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{draftErr}</div> : null}
          {draftOk ? <div style={{ color: "#166534", marginBottom: 8 }}>{draftOk}</div> : null}
          <form onSubmit={saveDraft} style={{ display: "grid", gap: 10, gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
            <label>
              Invoice number
              <input
                value={draftData.invoice_number || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, invoice_number: e.target.value }))}
              />
            </label>
            <label>
              Invoice date
              <input
                type="date"
                value={draftData.invoice_date || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, invoice_date: e.target.value }))}
              />
            </label>
            <label>
              Invoice total amount
              <input
                value={draftData.invoice_total_amount || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, invoice_total_amount: e.target.value }))}
              />
            </label>
            <label>
              Invoice currency
              <input
                value={draftData.invoice_currency || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, invoice_currency: e.target.value }))}
              />
            </label>
            <label>
              Packages count
              <input
                value={draftData.packages_count || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, packages_count: e.target.value }))}
              />
            </label>
            <label>
              Gross weight (kg)
              <input
                value={draftData.gross_weight_kg || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, gross_weight_kg: e.target.value }))}
              />
            </label>
            <label>
              Net weight (kg)
              <input
                value={draftData.net_weight_kg || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, net_weight_kg: e.target.value }))}
              />
            </label>
            <label>
              Transport doc no (CMR/AWB)
              <input
                value={draftData.transport_doc_no || ""}
                onChange={(e) => setDraftData((prev) => ({ ...prev, transport_doc_no: e.target.value }))}
              />
            </label>
            <div style={{ gridColumn: "1 / -1" }}>
              <button type="submit" disabled={draftSaving} style={{ padding: "10px 14px" }}>
                {draftSaving ? "Saving..." : "Save draft"}
              </button>
              <button
                type="button"
                onClick={buildDatasetPreview}
                disabled={datasetPreviewLoading}
                style={{ padding: "10px 14px", marginLeft: 8 }}
              >
                {datasetPreviewLoading ? "Building..." : "Build dataset preview"}
              </button>
              <button
                type="button"
                onClick={buildXmlPreview}
                disabled={xmlPreviewLoading}
                style={{ padding: "10px 14px", marginLeft: 8 }}
              >
                {xmlPreviewLoading ? "Building..." : "Build XML preview"}
              </button>
              <button
                type="button"
                onClick={saveAsDraftDeclaration}
                disabled={declarationCreateLoading}
                style={{ padding: "10px 14px", marginLeft: 8 }}
              >
                {declarationCreateLoading ? "Saving..." : "Save as Draft Declaration"}
              </button>
            </div>
          </form>
          {declarationCreateErr ? (
            <div style={{ color: "#991b1b", marginTop: 8 }}>{declarationCreateErr}</div>
          ) : null}
          {declarationCreateOk ? (
            <div style={{ color: "#166534", marginTop: 8 }}>{declarationCreateOk}</div>
          ) : null}
          {datasetPreviewErr ? (
            <div style={{ color: "#991b1b", marginTop: 8 }}>{datasetPreviewErr}</div>
          ) : null}
          {datasetPreview ? (
            <div style={{ marginTop: 12 }}>
              <div style={{ marginBottom: 6 }}>
                Missing fields:{" "}
                {Array.isArray(datasetPreview.missing_fields) && datasetPreview.missing_fields.length > 0
                  ? datasetPreview.missing_fields.join(", ")
                  : "none"}
              </div>
              <pre
                style={{
                  margin: 0,
                  padding: 10,
                  border: "1px solid #aeb8bf",
                  borderRadius: 6,
                  maxHeight: 320,
                  overflow: "auto",
                }}
              >
                {safeJsonStringify(datasetPreview.dataset || {})}
              </pre>
            </div>
          ) : null}
          {xmlPreviewErr ? (
            <div style={{ color: "#991b1b", marginTop: 8 }}>{xmlPreviewErr}</div>
          ) : null}
          {xmlPreview ? (
            <div style={{ marginTop: 12 }}>
              <div style={{ marginBottom: 6, fontWeight: 600 }}>
                XML validation: {(xmlPreview.validation && xmlPreview.validation.ok) ? "ok" : "has issues"}
              </div>
              <div style={{ marginBottom: 6 }}>
                Dataset missing fields:{" "}
                {Array.isArray(xmlPreview.dataset_missing_fields) && xmlPreview.dataset_missing_fields.length > 0
                  ? xmlPreview.dataset_missing_fields.join(", ")
                  : "none"}
              </div>
              {xmlPreview.validation?.summary ? (
                <div style={{ marginBottom: 8 }}>
                  <div>
                    Summary: errors={xmlPreview.validation.summary.errors || 0}, warnings={xmlPreview.validation.summary.warnings || 0}
                  </div>
                  <div>
                    By category: schema={xmlPreview.validation.summary.schema_errors || 0}, business={xmlPreview.validation.summary.business_errors || 0}, missing={xmlPreview.validation.summary.missing_field_errors || 0}
                  </div>
                </div>
              ) : null}
              <div style={{ marginBottom: 8, display: "flex", gap: 12, flexWrap: "wrap" }}>
                <label>
                  Validation filter:{" "}
                  <select value={xmlValidationFilter} onChange={(e) => setXmlValidationFilter(e.target.value)}>
                    <option value="all">All</option>
                    <option value="error">Errors</option>
                    <option value="warning">Warnings</option>
                  </select>
                </label>
                <label>
                  Category:{" "}
                  <select
                    value={xmlValidationCategoryFilter}
                    onChange={(e) => setXmlValidationCategoryFilter(e.target.value)}
                  >
                    <option value="all">All</option>
                    <option value="schema">Schema</option>
                    <option value="missing">Missing</option>
                    <option value="business">Business</option>
                  </select>
                </label>
              </div>
              {xmlValidationFilteredItems.length > 0 ? (
                <div style={{ marginBottom: 8 }}>
                  <div style={{ marginBottom: 4 }}>Validation items:</div>
                  {["schema", "missing", "business"].map((category) => {
                    const group = xmlValidationGroupedItems.get(category) || [];
                    if (group.length === 0) return null;
                    return (
                      <div key={category} style={{ marginBottom: 6 }}>
                        <div style={{ fontWeight: 600, textTransform: "capitalize" }}>
                          {category} ({group.length})
                        </div>
                        <ul style={{ margin: "4px 0 0 18px" }}>
                          {group.map((item, idx) => (
                            <li key={`${category}-${item?.code || "validation"}-${idx}`}>
                              [{item?.severity || "error"}] {item?.path || "-"} {item?.code ? `(${item.code})` : ""}:{" "}
                              {item?.message || "Validation issue"}
                            </li>
                          ))}
                        </ul>
                      </div>
                    );
                  })}
                </div>
              ) : null}
              <pre
                style={{
                  margin: 0,
                  padding: 10,
                  border: "1px solid #aeb8bf",
                  borderRadius: 6,
                  maxHeight: 320,
                  overflow: "auto",
                }}
              >
                {xmlPreview.xml_text || ""}
              </pre>
            </div>
          ) : null}
        </div>
      ) : null}

      {canChangeStatus ? (
        <div style={{ marginTop: 20, padding: 12, border: "1px solid #ccc" }}>
          <h2 style={{ marginTop: 0 }}>Declarations</h2>
          <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 10 }}>
            <button type="button" onClick={fetchDeclarations} disabled={declarationsLoading} style={{ padding: "10px 14px" }}>
              Refresh
            </button>
          </div>
          {declarationsErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationsErr}</div> : null}
          {declarationDetailErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationDetailErr}</div> : null}
          {declarationRebuildErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationRebuildErr}</div> : null}
          {declarationRebuildOk ? <div style={{ color: "#166534", marginBottom: 8 }}>{declarationRebuildOk}</div> : null}
          {declarationRevisionsErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationRevisionsErr}</div> : null}
          {declarationSubmitErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationSubmitErr}</div> : null}
          {declarationReadinessErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationReadinessErr}</div> : null}
          {declarationSubmitAttemptsErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationSubmitAttemptsErr}</div> : null}
          {declarationPayloadPreviewErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{declarationPayloadPreviewErr}</div> : null}
          {submitArmStateErr ? <div style={{ color: "#991b1b", marginBottom: 8 }}>{submitArmStateErr}</div> : null}
          {declarationsLoading ? (
            <div style={{ opacity: 0.8 }}>Loading declarations...</div>
          ) : declarations.length === 0 ? (
            <div style={{ opacity: 0.8 }}>No declarations yet.</div>
          ) : (
            <table className="wa-table" width="100%" cellPadding="10">
              <thead>
                <tr style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>
                  <th>ID</th>
                  <th>Revision</th>
                  <th>Root</th>
                  <th>Status</th>
                  <th>Message type</th>
                  <th>Created</th>
                  <th>Validation</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {declarations.map((d) => (
                  <tr key={d.id} style={{ borderBottom: "1px solid #f0f0f0" }}>
                    <td>{d.id}</td>
                    <td>{d.revision_no || 1}</td>
                    <td>{d.parent_declaration_id || "self(root)"}</td>
                    <td>{d.status || "-"}</td>
                    <td>{d.message_type || "-"}</td>
                    <td>{formatDateTime(d.created_at) || "-"}</td>
                    <td>{d.validation_ok ? "ok" : "has issues"}</td>
                    <td>
                      <button
                        type="button"
                        onClick={() => openDeclarationDetail(d.id)}
                        disabled={declarationDetailLoading}
                        style={{ padding: "6px 10px" }}
                      >
                        {declarationDetailLoading ? "Loading..." : "View"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {declarationDetail ? (
            <div style={{ marginTop: 12 }}>
              <div style={{ marginBottom: 6, fontWeight: 600 }}>
                Declaration #{declarationDetail.id} ({declarationDetail.status || "draft_xml"})
              </div>
              <div style={{ marginBottom: 8, opacity: 0.9 }}>
                Revision: {declarationDetail.revision_no || 1} · Root: {declarationDetail.parent_declaration_id || "self(root)"}
              </div>
              <div style={{ marginBottom: 8, opacity: 0.9 }}>
                Submission status: {declarationDetail.submission_status || "-"}
              </div>
              <div style={{ marginBottom: 10 }}>
                <button
                  type="button"
                  onClick={rebuildDeclarationRevision}
                  disabled={declarationRebuildLoading}
                  style={{ padding: "8px 12px" }}
                >
                  {declarationRebuildLoading ? "Rebuilding..." : "Rebuild revision"}
                </button>
                <button
                  type="button"
                  onClick={submitDeclarationSafety}
                  disabled={declarationSubmitLoading}
                  style={{ padding: "8px 12px", marginLeft: 8 }}
                >
                  {declarationSubmitLoading ? "Submitting..." : "Submit"}
                </button>
                <button
                  type="button"
                  onClick={checkDeclarationReadiness}
                  disabled={declarationReadinessLoading}
                  style={{ padding: "8px 12px", marginLeft: 8 }}
                >
                  {declarationReadinessLoading ? "Checking..." : "Check readiness"}
                </button>
                <button
                  type="button"
                  onClick={buildEmVartaiPayloadPreview}
                  disabled={declarationPayloadPreviewLoading}
                  style={{ padding: "8px 12px", marginLeft: 8 }}
                >
                  {declarationPayloadPreviewLoading ? "Building..." : "Build EM-VARTAI SOAP preview"}
                </button>
              </div>
              <div style={{ marginBottom: 8, fontSize: 12, opacity: 0.9 }}>
                DRY_RUN safety harness active. Real submit is disabled by default.
              </div>
              {submitArmState ? (
                <div style={{ marginBottom: 10, padding: 8, border: "1px solid #aeb8bf", borderRadius: 6 }}>
                  {submitArmState.env_master_lock && submitArmState.armed ? (
                    <div style={{ marginBottom: 6, color: "#991b1b", fontWeight: 700 }}>
                      SUBMISSION ARMED
                    </div>
                  ) : null}
                  <div style={{ marginBottom: 6 }}>
                    ENV master lock: {submitArmState.env_master_lock ? "ON" : "OFF"} · DB armed state: {submitArmState.armed ? "ON" : "OFF"}
                  </div>
                  <div style={{ marginBottom: 6, fontSize: 12, opacity: 0.9 }}>
                    updated_at={submitArmState.updated_at || "-"} · updated_by={submitArmState.updated_by_user_id || "-"}
                  </div>
                  <div>
                    <button
                      type="button"
                      onClick={refreshSubmitArmState}
                      disabled={submitArmStateLoading}
                      style={{ padding: "6px 10px" }}
                    >
                      {submitArmStateLoading ? "Refreshing..." : "Refresh arm state"}
                    </button>
                    <button
                      type="button"
                      onClick={() => updateSubmitArmState(true)}
                      disabled={submitArmStateLoading}
                      style={{ padding: "6px 10px", marginLeft: 8 }}
                    >
                      Arm ON
                    </button>
                    <button
                      type="button"
                      onClick={() => updateSubmitArmState(false)}
                      disabled={submitArmStateLoading}
                      style={{ padding: "6px 10px", marginLeft: 8 }}
                    >
                      Arm OFF
                    </button>
                  </div>
                </div>
              ) : null}
              {declarationPayloadPreview ? (
                <div style={{ marginBottom: 10, padding: 8, border: "1px solid #aeb8bf", borderRadius: 6 }}>
                  <div style={{ marginBottom: 6, fontSize: 12, color: "#854d0e" }}>
                    NO NETWORK / PREVIEW ONLY
                  </div>
                  <div style={{ marginBottom: 6 }}>
                    operation={declarationPayloadPreview.operation || "-"} · soap_action={declarationPayloadPreview.soap_action || "-"}
                  </div>
                  <div style={{ marginBottom: 6 }}>
                    endpoint_url={declarationPayloadPreview.endpoint_url || "-"}
                  </div>
                  <div style={{ marginBottom: 6 }}>
                    xml_size={declarationPayloadPreview.xml_size_bytes || 0} bytes · soap_size={declarationPayloadPreview.soap_size_bytes || 0} bytes
                  </div>
                  <div style={{ marginBottom: 6, fontWeight: 600 }}>HTTP headers</div>
                  <pre
                    style={{
                      margin: "0 0 8px 0",
                      padding: 10,
                      border: "1px solid #aeb8bf",
                      borderRadius: 6,
                      maxHeight: 180,
                      overflow: "auto",
                    }}
                  >
                    {safeJsonStringify(declarationPayloadPreview.http_headers || {})}
                  </pre>
                  <div style={{ marginBottom: 6, fontWeight: 600 }}>SOAP envelope</div>
                  <pre
                    style={{
                      margin: 0,
                      padding: 10,
                      border: "1px solid #aeb8bf",
                      borderRadius: 6,
                      maxHeight: 260,
                      overflow: "auto",
                    }}
                  >
                    {declarationPayloadPreview.soap_envelope || ""}
                  </pre>
                </div>
              ) : null}
              {declarationReadiness ? (
                <div style={{ marginBottom: 10, padding: 8, border: "1px solid #aeb8bf", borderRadius: 6 }}>
                  <div style={{ marginBottom: 6 }}>
                    Armed: {declarationReadiness.armed ? "ON" : "OFF"} · Ready: {declarationReadiness.ready ? "YES" : "NO"}
                  </div>
                  <div style={{ marginBottom: 6, fontSize: 12, opacity: 0.9 }}>
                    Policy: submit_armed={String(Boolean(declarationReadiness.policy?.submit_armed))}, submit_armed_env={String(Boolean(declarationReadiness.policy?.submit_armed_env))}, submit_armed_db={String(Boolean(declarationReadiness.policy?.submit_armed_db))}, require_validation_ok={String(Boolean(declarationReadiness.policy?.require_validation_ok))}, require_missing_fields_empty={String(Boolean(declarationReadiness.policy?.require_missing_fields_empty))}, require_latest_revision={String(Boolean(declarationReadiness.policy?.require_latest_revision))}
                  </div>
                  {Array.isArray(declarationReadiness.blockers) && declarationReadiness.blockers.length > 0 ? (
                    <div style={{ marginBottom: 6, color: "#991b1b" }}>
                      Blockers: {declarationReadiness.blockers.join(", ")}
                    </div>
                  ) : null}
                  {Array.isArray(declarationReadiness.checks) && declarationReadiness.checks.length > 0 ? (
                    <table className="wa-table" width="100%" cellPadding="6">
                      <thead>
                        <tr style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>
                          <th>Check</th>
                          <th>OK</th>
                          <th>Severity</th>
                          <th>Detail</th>
                        </tr>
                      </thead>
                      <tbody>
                        {declarationReadiness.checks.map((c, idx) => (
                          <tr key={`${c?.name || "check"}-${idx}`} style={{ borderBottom: "1px solid #f0f0f0" }}>
                            <td>{c?.name || "-"}</td>
                            <td>{c?.ok ? "true" : "false"}</td>
                            <td>{c?.severity || "-"}</td>
                            <td>{c?.detail || "-"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : null}
                </div>
              ) : null}
              {declarationSubmitResult ? (
                <div style={{ marginBottom: 8, fontSize: 13 }}>
                  Submit result: mode={declarationSubmitResult.mode || "-"}, allowed={String(Boolean(declarationSubmitResult.allowed))}, validation_ok={String(Boolean(declarationSubmitResult.validation_ok))}, provider={declarationSubmitResult.provider || "-"}, provider_ok={String(Boolean(declarationSubmitResult.provider_ok))}, provider_message={declarationSubmitResult.provider_message || "-"}, provider_error_code={declarationSubmitResult.provider_error_code || "-"}
                </div>
              ) : null}
              {declarationSubmitResult?.provider_details ? (
                <pre
                  style={{
                    margin: "0 0 8px 0",
                    padding: 10,
                    border: "1px solid #aeb8bf",
                    borderRadius: 6,
                    maxHeight: 180,
                    overflow: "auto",
                  }}
                >
                  {safeJsonStringify(declarationSubmitResult.provider_details)}
                </pre>
              ) : null}
              {declarationSubmitAttemptsLoading ? (
                <div style={{ marginBottom: 8, opacity: 0.8 }}>Loading submission attempts...</div>
              ) : declarationSubmitAttempts.length > 0 ? (
                <div style={{ marginBottom: 8 }}>
                  <div style={{ marginBottom: 4, fontWeight: 600 }}>Submission attempts (latest 10)</div>
                  <table className="wa-table" width="100%" cellPadding="6">
                    <thead>
                      <tr style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>
                        <th>ID</th>
                        <th>Created</th>
                        <th>Mode</th>
                        <th>Provider</th>
                        <th>Result</th>
                      </tr>
                    </thead>
                    <tbody>
                      {declarationSubmitAttempts.slice(0, 10).map((a) => (
                        <tr key={a.id} style={{ borderBottom: "1px solid #f0f0f0" }}>
                          <td>{a.id}</td>
                          <td>{formatDateTime(a.created_at) || "-"}</td>
                          <td>{a.mode || "-"}</td>
                          <td>{a.provider || "-"}</td>
                          <td>{a.result_status || "-"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
              {declarationRevisionsLoading ? (
                <div style={{ marginBottom: 8, opacity: 0.8 }}>Loading revisions...</div>
              ) : declarationRevisions.length > 0 ? (
                <div style={{ marginBottom: 8 }}>
                  Revisions:{" "}
                  {declarationRevisions.map((r) => `#${r.id}(rev ${r.revision_no || 1})`).join(", ")}
                </div>
              ) : null}
              {declarationDetail.validation_json?.summary ? (
                <div style={{ marginBottom: 8 }}>
                  Summary: errors={declarationDetail.validation_json.summary.errors || 0}, warnings={declarationDetail.validation_json.summary.warnings || 0}
                </div>
              ) : null}
              <pre
                style={{
                  margin: 0,
                  padding: 10,
                  border: "1px solid #aeb8bf",
                  borderRadius: 6,
                  maxHeight: 320,
                  overflow: "auto",
                }}
              >
                {declarationDetail.xml_text || ""}
              </pre>
            </div>
          ) : null}
        </div>
      ) : null}

      {canChangeStatus ? (
        <div id="submissions-section" style={{ marginTop: 20, padding: 12, border: "1px solid #ccc" }}>
          <h2 style={{ marginTop: 0 }}>Submissions</h2>
          <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 12 }}>
            <button type="button" onClick={fetchSubmissions} disabled={submissionsLoading} style={{ padding: "10px 14px" }}>
              Refresh
            </button>
            <select
              value={selectedSubmissionId}
              onChange={async (e) => {
                const value = e.target.value;
                setSelectedSubmissionId(value);
                setSelectedSubmissionMessageId("");
                setSelectedSubmissionMessage(null);
                await fetchSubmissionMessages(value);
              }}
              style={{ padding: "8px 10px", minWidth: 220 }}
              disabled={submissions.length === 0}
            >
              {submissions.length === 0 ? <option value="">No submissions</option> : null}
              {submissions.map((s) => (
                <option key={s.attempt_id} value={String(s.attempt_id)}>
                  #{s.attempt_id} {s.transport || "-"} {s.status ? `(${s.status})` : ""}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => fetchSubmissionMessages(selectedSubmissionId)}
              disabled={!selectedSubmissionId || submissionMessagesLoading}
              style={{ padding: "10px 14px" }}
            >
              {submissionMessagesLoading ? "Loading..." : "Refresh Messages"}
            </button>
          </div>

          {submissionsErr ? (
            <div style={{ padding: 10, border: "1px solid #c98787", background: "#fee2e2" }}>
              {submissionsErr}
            </div>
          ) : null}

          {submissionActionErr ? (
            <div style={{ marginTop: 10, color: "#991b1b" }}>
              {submissionActionErr}
            </div>
          ) : null}
          {submissionMessagesErr ? (
            <div style={{ marginTop: 10, color: "#991b1b" }}>
              {submissionMessagesErr}
            </div>
          ) : null}

          <div className="wa-table-wrap" style={{ marginTop: 12 }}>
            {submissionsLoading ? (
              <div style={{ opacity: 0.8 }}>Loading submissions...</div>
            ) : submissions.length === 0 ? (
              <div style={{ opacity: 0.8 }}>No submissions yet.</div>
            ) : (
              <table className="wa-table" width="100%" cellPadding="10">
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>
                    <th className="wa-col-updated wa-nowrap">Uploaded</th>
                    <th className="wa-col-type wa-nowrap">Transport</th>
                    <th className="wa-col-status wa-nowrap">Status</th>
                    <th className="wa-col-type wa-nowrap">LRN</th>
                    <th className="wa-col-type wa-nowrap">MRN</th>
                    <th className="wa-col-type wa-nowrap">SHA256</th>
                    <th className="wa-col-updated wa-nowrap">Last poll</th>
                    <th className="wa-col-error wa-ellipsis">Result</th>
                    <th className="wa-col-actions wa-nowrap">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {submissions.map((s) => {
                    const isAttach = submissionActionId === s.attempt_id && submissionActionType === "attach_lrn";
                    const isPoll = submissionActionId === s.attempt_id && submissionActionType === "poll_remote";
                    const errorsCount = Number.isFinite(s.errors_count) ? s.errors_count : 0;
                    const resultLabel = errorsCount > 0 ? `errors: ${errorsCount}` : "ok";
                    return (
                      <tr key={s.attempt_id} style={{ borderBottom: "1px solid #f0f0f0" }}>
                        <td className="wa-col-updated wa-nowrap">{formatDateTime(s.uploaded_at) || "-"}</td>
                        <td className="wa-col-type wa-nowrap">{s.transport || "-"}</td>
                        <td className="wa-col-status wa-nowrap">{s.status || "-"}</td>
                        <td className="wa-col-type wa-nowrap">{s.lrn || "-"}</td>
                        <td className="wa-col-type wa-nowrap">{s.mrn || "-"}</td>
                        <td className="wa-col-type wa-nowrap" title={s.sha256 || ""}>
                          {s.sha256 ? `${String(s.sha256).slice(0, 10)}...` : "-"}
                        </td>
                        <td className="wa-col-updated wa-nowrap">{formatDateTime(s.last_poll_at) || "-"}</td>
                        <td className="wa-col-error wa-ellipsis">{resultLabel}</td>
                        <td className="wa-col-actions wa-nowrap">
                          <div className="wa-actions">
                            <button
                              type="button"
                              onClick={() => attachLrnToAttempt(s.attempt_id)}
                              disabled={isAttach}
                              style={{ padding: "6px 10px" }}
                            >
                              {isAttach ? "Saving..." : "Attach LRN"}
                            </button>
                            <button
                              type="button"
                              onClick={() => pollRemoteAttempt(s.attempt_id)}
                              disabled={isPoll}
                              style={{ padding: "6px 10px" }}
                            >
                              {isPoll ? "Polling..." : "Poll remote"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>

          <div style={{ marginTop: 16, border: "1px solid #aeb8bf", borderRadius: 8, padding: 12 }}>
            <h3 style={{ marginTop: 0 }}>Messages</h3>
            {!selectedSubmissionId ? (
              <div style={{ opacity: 0.8 }}>Select submission to view message trace.</div>
            ) : (
              <div style={{ display: "grid", gridTemplateColumns: "minmax(280px, 38%) 1fr", gap: 12 }}>
                <div className="wa-table-wrap" style={{ maxHeight: 320, overflow: "auto", border: "1px solid #c3ccd2", borderRadius: 6 }}>
                  <table className="wa-table" width="100%" cellPadding="8">
                    <thead>
                      <tr style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>
                        <th>ID</th>
                        <th>Dir</th>
                        <th>Type</th>
                        <th>At</th>
                      </tr>
                    </thead>
                    <tbody>
                      {submissionMessages.map((m) => (
                        <tr
                          key={m.id}
                          onClick={async () => {
                            setSelectedSubmissionMessageId(String(m.id));
                            await fetchSubmissionMessageDetail(m.id);
                          }}
                          style={{
                            borderBottom: "1px solid #f0f0f0",
                            cursor: "pointer",
                            background: String(selectedSubmissionMessageId) === String(m.id) ? "#ffffff" : "transparent",
                          }}
                        >
                          <td>{m.id}</td>
                          <td>{m.direction || "-"}</td>
                          <td>{m.message_type || "-"}</td>
                          <td>{formatDateTime(m.created_at) || "-"}</td>
                        </tr>
                      ))}
                      {submissionMessages.length === 0 ? (
                        <tr>
                          <td colSpan={4}>No messages</td>
                        </tr>
                      ) : null}
                    </tbody>
                  </table>
                </div>
                <div style={{ border: "1px solid #c3ccd2", borderRadius: 6, padding: 10 }}>
                  {submissionMessageDetailLoading ? (
                    <div style={{ opacity: 0.8 }}>Loading message preview...</div>
                  ) : submissionMessageDetailErr ? (
                    <div style={{ color: "#991b1b" }}>{submissionMessageDetailErr}</div>
                  ) : selectedSubmissionMessage ? (
                    <>
                      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8, flexWrap: "wrap" }}>
                        <b>#{selectedSubmissionMessage.id}</b>
                        <span>{selectedSubmissionMessage.direction || "-"}</span>
                        <span>{selectedSubmissionMessage.message_type || "-"}</span>
                        <span style={{ opacity: 0.8 }}>{formatDateTime(selectedSubmissionMessage.created_at) || "-"}</span>
                        <button
                          type="button"
                          style={{ marginLeft: "auto", padding: "6px 10px" }}
                          onClick={() => downloadSubmissionMessage(selectedSubmissionMessage.id)}
                        >
                          Download XML
                        </button>
                      </div>
                      <pre
                        style={{
                          margin: 0,
                          padding: 10,
                          border: "1px solid #aeb8bf",
                          borderRadius: 6,
                          maxHeight: 320,
                          overflow: "auto",
                          background: "#ffffff",
                          color: "#202a30",
                          fontFamily: "Consolas, 'Courier New', monospace",
                          fontSize: 12,
                        }}
                      >
                        {selectedSubmissionMessage.payload_text || ""}
                      </pre>
                    </>
                  ) : (
                    <div style={{ opacity: 0.8 }}>Select message from list.</div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      ) : null}

      <div style={{ marginTop: 20, padding: 12, border: "1px solid #ccc" }}>
        <h2 style={{ marginTop: 0 }}>Timeline</h2>

        {!isClient ? (
          <form onSubmit={addComment} style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <input
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Add comment..."
              style={{ flex: 1, padding: 12, minWidth: 280, background: "#ffffff", color: "#202a30", border: "1px solid #475569", borderRadius: 6 }}
            />
            <button type="submit" disabled={commenting || !comment.trim()} style={{ padding: "10px 14px", background: "#2563eb", color: "#fff", border: "none", borderRadius: 6, fontWeight: 700, cursor: "pointer" }}>
              {commenting ? "Saving..." : "Add"}
            </button>
            <button type="button" onClick={load} disabled={loading} style={{ padding: "10px 14px" }}>
              Refresh
            </button>
          </form>
        ) : (
          <div style={{ opacity: 0.8, marginBottom: 10 }}>
            Timeline komentarus gali pridėti tik Assessor komanda. Jūs galite įkelti dokumentus aukščiau.
          </div>
        )}

        <div className="wa-table-wrap" style={{ marginTop: 16 }}>
          {timeline.length === 0 ? (
            <div style={{ opacity: 0.8 }}>No timeline events yet.</div>
          ) : (
            <table className="wa-table" width="100%" cellPadding="10">
              <thead>
                <tr style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>
                  <th className="wa-col-id wa-nowrap">ID</th>
                  <th className="wa-col-type wa-nowrap">Type</th>
                  <th className="wa-col-created wa-nowrap">At</th>
                  <th>Actor</th>
                  <th>Comment</th>
                </tr>
              </thead>
              <tbody>
                {timeline.map((t) => (
                  <tr key={t.id} style={{ borderBottom: "1px solid #f0f0f0" }}>
                    <td className="wa-col-id wa-nowrap">{t.id}</td>
                    <td className="wa-col-type wa-nowrap">{t.event_type}</td>
                    <td className="wa-col-created wa-nowrap" style={{ opacity: 0.8 }}>{formatDateTime(t.ts_utc)}</td>
                    <td>{t.actor_user_id}</td>
                    <td className="wa-ellipsis" title={t.comment || ""}>{t.comment || ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}


