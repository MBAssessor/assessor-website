import { api } from "../api";

import { createAiApplyPayload } from '../aiSuggestionReview.js';

export type OrderDraftStatus = "draft" | "confirmed" | "rejected" | "archived";

export type DraftDocumentStatus =
  | "pending"
  | "blocked"
  | "classified"
  | "extracted"
  | "needs_review"
  | "accepted"
  | "rejected";

export type DraftDocument = {
  id: number;
  doc_code: string;
  filename: string | null;
  mime_type: string | null;
  size_bytes?: number | null;
  sha256?: string | null;
  storage_key?: string | null;
  status: DraftDocumentStatus;
  extracted_fields: Record<string, any>;
};

export type DraftChecklist = {
  scenario: string;
  required_all: string[];
  required_any_of_groups: string[][];
  present: string[];
  missing: string[];
};

export type OrderDraftDetails = {
  id: number;
  inbound_message_id: number | null;
  status: OrderDraftStatus;
  extracted_data: Record<string, any>;
  reviewer_notes: string | null;
  documents: DraftDocument[];
  checklist?: DraftChecklist;
  order_id?: number | null;
  created_at: string;
  updated_at: string;
};

export type OrderDraftListItem = {
  id: number;
  inbound_message_id: number | null;
  status: OrderDraftStatus;
  created_at: string;
  updated_at: string;
};

export type OrderDraftListResponse = {
  items: OrderDraftListItem[];
  total: number;
};

export type ConfirmDraftRequest = {
  overrides?: {
    client_id?: number;
  };
};

export type ConfirmDraftResponse = {
  order_id: number;
  summary_warnings?: string[];
};

export type RejectDraftRequest = {
  reason: string;
};

export type CreateDraftRequest = {
  client_id: number;
};

export type CreateDraftResponse = {
  draft_id: number;
};

export type UploadDraftItem = {
  draft_document_id: number;
  filename: string | null;
  doc_code: string;
  status: DraftDocumentStatus;
};

export type UploadDraftResponse = {
  uploaded: UploadDraftItem[];
};

export type AiSuggestionsResponse = {
  draft_id: number;
  suggested_summary_patch: Record<string, any>;
  suggested_doc_code_overrides: Array<Record<string, any>>;
  notes: string;
  warnings: string[];
  context_fingerprint: string;
  requires_review: true;
  ready_for_submission: false;
  handoff_available: false;
};

export type DeclarationDatasetBuildResponse = {
  dataset: Record<string, any>;
  validation: {
    ok: boolean;
    errors: string[];
  };
};

export type DeclarationAttachmentsBuildResponse = {
  ok: boolean;
  package_ready: boolean;
  package_filename: string | null;
  accepted_count: number;
  rejected_count: number;
  errors: string[];
  fingerprint: string;
  state: string;
};

export type ApiError = {
  status: number;
  message: string;
  detail?: any;
};

function toApiError(error: unknown): ApiError {
  if (error && typeof error === "object" && "status" in error && "message" in error) {
    return error as ApiError;
  }

  const message = error instanceof Error ? error.message : String(error ?? "Request failed");
  const match = message.match(/^(\d{3})\s/);

  return {
    status: match ? Number(match[1]) : 0,
    message,
    detail: undefined,
  };
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  try {
    return (await api(url, init)) as T;
  } catch (error) {
    throw toApiError(error);
  }
}

const BASE = "/api/admin/order_drafts";

export async function listOrderDrafts(params?: {
  status?: OrderDraftStatus;
  limit?: number;
  offset?: number;
}): Promise<OrderDraftListResponse> {
  const sp = new URLSearchParams();
  if (params?.status) sp.set("status", params.status);
  if (params?.limit != null) sp.set("limit", String(params.limit));
  if (params?.offset != null) sp.set("offset", String(params.offset));
  const qs = sp.toString() ? `?${sp.toString()}` : "";
  return await fetchJson<OrderDraftListResponse>(`${BASE}${qs}`);
}

export async function getOrderDraft(draftId: number): Promise<OrderDraftDetails> {
  return await fetchJson<OrderDraftDetails>(`${BASE}/${draftId}`);
}

export async function createDraftFromInbound(
  inboundMessageId: number,
  body?: { force_recreate?: boolean },
): Promise<{ draft_id: number }> {
  return await fetchJson<{ draft_id: number }>(`${BASE}/from_inbound/${inboundMessageId}`, {
    method: "POST",
    body: JSON.stringify(body || {}),
  });
}

export async function createDraft(req: CreateDraftRequest): Promise<CreateDraftResponse> {
  return await fetchJson<CreateDraftResponse>(`${BASE}`, {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export async function uploadDraftFiles(draftId: number, files: File[]): Promise<UploadDraftResponse> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }

  const res = await fetch(`${BASE}/${draftId}/upload`, {
    method: "POST",
    body: form,
    credentials: "include",
  });

  if (!res.ok) {
    let detail: any = null;
    try {
      detail = await res.json();
    } catch {
      detail = null;
    }
    const err: ApiError = {
      status: res.status,
      message: `Request failed: ${res.status}`,
      detail,
    };
    throw err;
  }

  if (res.status === 204) {
    return { uploaded: [] };
  }
  return (await res.json()) as UploadDraftResponse;
}

export async function confirmOrderDraft(
  draftId: number,
  req?: ConfirmDraftRequest,
): Promise<ConfirmDraftResponse> {
  return await fetchJson<ConfirmDraftResponse>(`${BASE}/${draftId}/confirm`, {
    method: "PATCH",
    body: JSON.stringify(req || {}),
  });
}

export async function rejectOrderDraft(
  draftId: number,
  req: RejectDraftRequest,
): Promise<{ status: OrderDraftStatus }> {
  return await fetchJson<{ status: OrderDraftStatus }>(`${BASE}/${draftId}/reject`, {
    method: "PATCH",
    body: JSON.stringify(req),
  });
}

export async function reprocessDraftDocument(
  draftDocumentId: number,
): Promise<{ draft_document_id: number; doc_code: string; status: DraftDocumentStatus }> {
  return await fetchJson<{ draft_document_id: number; doc_code: string; status: DraftDocumentStatus }>(
    `/api/admin/draft_documents/${draftDocumentId}/reprocess`,
    {
      method: "POST",
      body: "{}",
    },
  );
}

export async function reprocessDraft(
  draftId: number,
): Promise<{ draft_id: number; reprocessed: number }> {
  return await fetchJson<{ draft_id: number; reprocessed: number }>(
    `${BASE}/${draftId}/reprocess`,
    {
      method: "POST",
      body: "{}",
    },
  );
}

export async function buildDraftSummary(
  draftId: number,
): Promise<{ summary: Record<string, any> }> {
  return await fetchJson<{ summary: Record<string, any> }>(
    `${BASE}/${draftId}/build_summary`,
    {
      method: "POST",
      body: "{}",
    },
  );
}

export async function getAiSuggestions(
  draftId: number,
  focus = "all",
): Promise<AiSuggestionsResponse> {
  return await fetchJson<AiSuggestionsResponse>(`${BASE}/${draftId}/ai_suggestions`, {
    method: "POST",
    body: JSON.stringify({ focus }),
  });
}

export async function applyAiSuggestions(
  draftId: number,
  suggestions: AiSuggestionsResponse,
  reviewed: boolean,
): Promise<{ ok: boolean }> {
  return await fetchJson<{ ok: boolean }>(`${BASE}/${draftId}/apply_ai_suggestions`, {
    method: "POST",
    body: JSON.stringify(createAiApplyPayload(suggestions, draftId, reviewed)),
  });
}

export async function buildDeclarationDataset(
  draftId: number,
): Promise<DeclarationDatasetBuildResponse> {
  return await fetchJson<DeclarationDatasetBuildResponse>(
    `${BASE}/${draftId}/build_declaration_dataset`,
    {
      method: "POST",
      body: "{}",
    },
  );
}

export async function buildDeclarationAttachments(
  draftId: number,
): Promise<DeclarationAttachmentsBuildResponse> {
  return await fetchJson<DeclarationAttachmentsBuildResponse>(
    `${BASE}/${draftId}/build_declaration_attachments`,
    {
      method: "POST",
      body: "{}",
      credentials: "include",
    },
  );
}

export async function getAttachmentPlan(draftId: number, signal?: AbortSignal): Promise<any> {
  return fetchJson(`${BASE}/${draftId}/attachment_plan`, { signal });
}

export async function getPreparationStatus(draftId: number, signal?: AbortSignal): Promise<any> {
  return fetchJson(`${BASE}/${draftId}/preparation`, { signal });
}

export async function preparationGet(draftId: number, suffix: string): Promise<any> {
  return fetchJson(`${BASE}/${draftId}/preparation/${suffix}`);
}

export async function preparationPost(draftId: number, suffix: string, payload: any): Promise<any> {
  return fetchJson(`${BASE}/${draftId}/preparation/${suffix}`, { method: "POST", body: JSON.stringify(payload) });
}

export async function saveAttachmentPlan(draftId: number, selection: any, expectedFingerprint: string | null): Promise<any> {
  return fetchJson(`${BASE}/${draftId}/attachment_plan`, {
    method: "PUT", body: JSON.stringify({ selection, expected_fingerprint: expectedFingerprint }),
  });
}

export async function approveAttachmentPackage(draftId: number, fingerprint: string): Promise<any> {
  return fetchJson(`${BASE}/${draftId}/attachment_package/approve`, {
    method: "POST", body: JSON.stringify({ fingerprint }),
  });
}

function resolveDownloadFilename(contentDisposition: string | null, fallback: string): string {
  if (!contentDisposition) {
    return fallback;
  }
  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    return decodeURIComponent(utf8Match[1]);
  }
  const basicMatch = contentDisposition.match(/filename=\"?([^\";]+)\"?/i);
  if (basicMatch?.[1]) {
    return basicMatch[1];
  }
  return fallback;
}

export async function downloadDraftDocument(draftDocumentId: number): Promise<void> {
  const res = await fetch(`/api/admin/draft_documents/${draftDocumentId}/download`, {
    method: "GET",
    credentials: "include",
  });

  if (!res.ok) {
    let detail: any = null;
    try {
      detail = await res.json();
    } catch {
      detail = null;
    }
    const err: ApiError = {
      status: res.status,
      message: `Request failed: ${res.status}`,
      detail,
    };
    throw err;
  }

  const blob = await res.blob();
  const fallbackName = `draft-document-${draftDocumentId}`;
  const filename = resolveDownloadFilename(res.headers.get("Content-Disposition"), fallbackName);
  const url = window.URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    window.URL.revokeObjectURL(url);
  }
}

export async function downloadDeclarationXml(draftId: number): Promise<void> {
  const res = await fetch(`${BASE}/${draftId}/declaration_xml`, {
    method: "GET",
    credentials: "include",
  });

  if (!res.ok) {
    let detail: any = null;
    try {
      detail = await res.json();
    } catch {
      detail = null;
    }
    const err: ApiError = {
      status: res.status,
      message: `Request failed: ${res.status}`,
      detail,
    };
    throw err;
  }

  const blob = await res.blob();
  const fallbackName = `declaration-draft-${draftId}.xml`;
  const filename = resolveDownloadFilename(res.headers.get("Content-Disposition"), fallbackName);
  const url = window.URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    window.URL.revokeObjectURL(url);
  }
}

export async function downloadDeclarationAttachments(
  draftId: number,
): Promise<{ filename: string }> {
  const res = await fetch(`${BASE}/${draftId}/declaration_attachments`, {
    method: "GET",
    credentials: "include",
  });

  if (!res.ok) {
    let detail: any = null;
    try {
      detail = await res.json();
    } catch {
      detail = null;
    }
    const err: ApiError = {
      status: res.status,
      message: `Request failed: ${res.status}`,
      detail,
    };
    throw err;
  }

  const blob = await res.blob();
  const fallbackName = `declaration-attachments-draft-${draftId}.zip`;
  const filename = resolveDownloadFilename(res.headers.get("Content-Disposition"), fallbackName);
  const url = window.URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    window.URL.revokeObjectURL(url);
  }

  return { filename };
}

export async function previewDeclarationXml(
  draftId: number,
): Promise<{ xml: string; validationOk: boolean | null }> {
  const res = await fetch(`${BASE}/${draftId}/declaration_xml`, {
    method: "GET",
    credentials: "include",
  });

  if (!res.ok) {
    let detail: any = null;
    try {
      detail = await res.json();
    } catch {
      detail = null;
    }
    const err: ApiError = {
      status: res.status,
      message: `Request failed: ${res.status}`,
      detail,
    };
    throw err;
  }

  const validationHeader = res.headers.get("X-Validation-Ok");
  const validationOk =
    validationHeader === null ? null : validationHeader.toLowerCase() === "true";
  const xml = await res.text();
  return { xml, validationOk };
}
