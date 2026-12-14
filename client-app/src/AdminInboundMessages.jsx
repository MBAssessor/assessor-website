import React, { useEffect, useMemo, useRef, useState } from "react";
import { useWorkWindowActive } from './WorkWindowContext';
import { Link } from "react-router-dom";
import { apiGet, apiPatch, apiPost } from "./api";

function fmtDt(dt) {
  if (!dt) return "";
  try {
    return new Date(dt).toLocaleString();
  } catch {
    return String(dt);
  }
}

function fmtSize(bytes) {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n <= 0) return "0 B";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function isPdf(mime, filename) {
  const m = String(mime || "").toLowerCase();
  const f = String(filename || "").toLowerCase();
  return m.includes("pdf") || f.endsWith(".pdf");
}

function isImage(mime, filename) {
  const m = String(mime || "").toLowerCase();
  const f = String(filename || "").toLowerCase();
  return m.startsWith("image/") || /\.(png|jpg|jpeg|gif|webp|bmp|svg)$/.test(f);
}

function statusBadge(status) {
  const key = String(status || "");
  const map = {
    new: { bg: "#dbeafe", color: "#075985" },
    waiting_client: { bg: "#fef3c7", color: "#854d0e" },
    linked: { bg: "#dcfce7", color: "#166534" },
    closed: { bg: "#e9ecee", color: "#26343c" },
    unassigned: { bg: "#e9ecee", color: "#26343c" },
  };
  return map[key] || { bg: "#e9ecee", color: "#202a30" };
}

function ContactCard({ title, contact }) {
  if (!contact) return null;
  return (
    <div
      style={{
        border: "1px solid #aeb8bf",
        borderRadius: 8,
        padding: 10,
        background: "#ffffff",
        color: "#202a30",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
        <strong style={{ fontSize: 13 }}>{title}</strong>
        <span style={{ fontSize: 12, opacity: 0.8 }}>client_id: {contact.client_id}</span>
      </div>
      <div style={{ marginTop: 6, fontSize: 13 }}>
        <strong>{contact.full_name}</strong>
      </div>
      <div style={{ marginTop: 2, fontSize: 12, opacity: 0.9 }}>
        {contact.email}
        {contact.role_title ? ` • ${contact.role_title}` : ""}
      </div>
      <div style={{ marginTop: 2, fontSize: 12, opacity: 0.8 }}>
        tel: {contact.phone || "-"} • active: {String(!!contact.is_active)}
      </div>
      <div style={{ marginTop: 2, fontSize: 11, opacity: 0.6 }}>contact_id: {contact.id}</div>
    </div>
  );
}

export default function AdminInboundMessages() {
  const windowActive = useWorkWindowActive();
  const windowActiveRef = useRef(windowActive);
  windowActiveRef.current = windowActive;
  const [items, setItems] = useState([]);
  const [statusFilter, setStatusFilter] = useState(""); // "", "new", "waiting_client", "linked", "closed", "needs_attention"
  const [filterUnreadOnly, setFilterUnreadOnly] = useState(false);
  const [filterHasAttachments, setFilterHasAttachments] = useState(false);
  const [filterNotLinked, setFilterNotLinked] = useState(false);
  const [orderSearch, setOrderSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [actionMsg, setActionMsg] = useState("");
  const [showFullBody, setShowFullBody] = useState(false);
  const [rowActionId, setRowActionId] = useState(null);
  const [orders, setOrders] = useState([]);
  const [rowOrderSelection, setRowOrderSelection] = useState({});
  const [previewItem, setPreviewItem] = useState(null);
  const [selectedMessageIds, setSelectedMessageIds] = useState([]);
  const [batchOrderId, setBatchOrderId] = useState("");
  const [retryAction, setRetryAction] = useState(null);

  const [pollerStatus, setPollerStatus] = useState(null);
  const [pollerError, setPollerError] = useState(null);
  const [isNarrowLayout, setIsNarrowLayout] = useState(
    typeof window !== "undefined" ? window.innerWidth <= 1100 : false
  );

  // Phase 2.6 suggestion state
  const [suggestion, setSuggestion] = useState(null);
  const [suggestionLoading, setSuggestionLoading] = useState(false);
  const [suggestionErr, setSuggestionErr] = useState("");

  const queryUrl = useMemo(() => {
    if (statusFilter === "needs_attention") {
      return `/api/admin/inbound_messages?needs_attention=1`;
    }
    const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
    return `/api/admin/inbound_messages${qs}`;
  }, [statusFilter]);

  const filteredItems = useMemo(() => {
    let next = [...items];
    next.sort((a, b) => {
      const ad = Date.parse(a?.received_at || a?.created_at || 0) || 0;
      const bd = Date.parse(b?.received_at || b?.created_at || 0) || 0;
      return bd - ad;
    });
    if (filterUnreadOnly) next = next.filter((m) => String(m?.status || "") === "new");
    if (filterHasAttachments) next = next.filter((m) => Number(m?.attachments_count || 0) > 0);
    if (filterNotLinked) next = next.filter((m) => !m?.order_id);
    return next;
  }, [items, filterHasAttachments, filterNotLinked, filterUnreadOnly]);

  const filteredOrders = useMemo(() => {
    const q = orderSearch.trim().toLowerCase();
    if (!q) return orders.slice(0, 200);
    return orders
      .filter((o) => {
        const orderNo = String(o.order_no || "").toLowerCase();
        const title = String(o.title || "").toLowerCase();
        return orderNo.includes(q) || title.includes(q) || String(o.id).includes(q);
      })
      .slice(0, 200);
  }, [orders, orderSearch]);

  async function loadList() {
    setErr("");
    setLoading(true);
    try {
      const data = await apiGet(queryUrl);
      setItems(Array.isArray(data) ? data : []);
      // Auto-select first item if none selected
      if (!selectedId && Array.isArray(data) && data.length > 0) {
        setSelectedId(data[0].id);
      }
    } catch (e) {
      setErr(e?.message || "Nepavyko gauti inbound messages");
    } finally {
      setLoading(false);
    }
  }

  async function loadOrders() {
    try {
      const data = await apiGet("/api/orders");
      setOrders(Array.isArray(data) ? data : []);
    } catch {
      setOrders([]);
    }
  }

  async function loadDetail(id) {
    if (!id) {
      setDetail(null);
      return;
    }
    setDetailLoading(true);
    setErr("");
    try {
      const data = await apiGet(`/api/admin/inbound_messages/${id}`);
      setDetail(data);
    } catch (e) {
      setErr(e?.message || "Nepavyko gauti inbound message detail");
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }

  async function loadSuggestion(id) {
    if (!id) {
      setSuggestion(null);
      setSuggestionErr("");
      return;
    }
    setSuggestionLoading(true);
    setSuggestionErr("");
    try {
      const data = await apiGet(`/api/admin/inbound_messages/${id}/suggested_contact`);
      setSuggestion(data);
    } catch (e) {
      // This should not block the rest of the detail UI
      setSuggestion(null);
      setSuggestionErr(e?.message || "Nepavyko gauti suggested contact");
    } finally {
      setSuggestionLoading(false);
    }
  }

  useEffect(() => {
    loadList();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queryUrl]);

  useEffect(() => {
    loadOrders();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    function onResize() {
      setIsNarrowLayout(window.innerWidth <= 1100);
    }
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    const idSet = new Set(filteredItems.map((m) => m.id));
    setSelectedMessageIds((prev) => prev.filter((id) => idSet.has(id)));
  }, [filteredItems]);

  useEffect(() => {
    loadDetail(selectedId);
    loadSuggestion(selectedId);
    setShowFullBody(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  useEffect(() => {
    if (!windowActive) return;
    let cancelled = false;

    async function fetchStatus() {
      try {
        setPollerError(null);
        const res = await fetch("/api/admin/imap_poller_status", { credentials: "include" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (!cancelled) setPollerStatus(data);
      } catch (e) {
        if (!cancelled) setPollerError(String(e?.message || e));
      }
    }

    fetchStatus();
    const t = setInterval(fetchStatus, 30000);
    return () => {
      cancelled = true;
      clearInterval(t);
    };
  }, [windowActive]);

  function applyMessageOptimistic(messageId, patch) {
    setItems((prev) => prev.map((it) => (it.id === messageId ? { ...it, ...patch } : it)));
    setDetail((prev) => {
      if (!prev?.message || prev.message.id !== messageId) return prev;
      return { ...prev, message: { ...prev.message, ...patch } };
    });
  }

  function handleActionError(message, retryFn) {
    setErr(message);
    setRetryAction(() => retryFn);
  }

  function clearActionError() {
    setErr("");
    setRetryAction(null);
  }

  useEffect(() => {
    if (!windowActive) return;
    function onKeyDown(e) {
      if (!windowActiveRef.current) return;
      if (e.key === "Escape" && previewItem) {
        e.preventDefault();
        setPreviewItem(null);
        return;
      }

      const active = document.activeElement;
      const tag = active?.tagName?.toLowerCase();
      const isTypingTarget =
        tag === "input" || tag === "textarea" || tag === "select" || active?.isContentEditable;
      if (isTypingTarget) return;

      if (!selectedId) return;

      if (e.key === "Enter" && e.ctrlKey) {
        e.preventDefault();
        createOrderFromInbound(selectedId, { fromShortcut: true });
        return;
      }
      if (e.key === "Enter") {
        e.preventDefault();
        loadDetail(selectedId);
        return;
      }
      if (e.key.toLowerCase() === "m") {
        e.preventDefault();
        updateInboundStatus(selectedId, "closed", { fromShortcut: true });
        return;
      }
      if (e.key.toLowerCase() === "l") {
        e.preventDefault();
        const selected = items.find((it) => it.id === selectedId);
        const suggestedOrderId = selected?.suggested_order?.id;
        const explicitOrderId = rowOrderSelection[selectedId];
        if (suggestedOrderId) {
          linkInboundToOrder(selectedId, suggestedOrderId, { fromShortcut: true });
          return;
        }
        if (explicitOrderId) {
          linkInboundToOrder(selectedId, explicitOrderId, { fromShortcut: true });
          return;
        }
        setErr("No suggested order for quick link. Pick an order first.");
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [items, previewItem, rowOrderSelection, selectedId, windowActive]);

  async function autoAssignByEmail(messageId) {
    if (!messageId) return;
    setActionMsg("");
    clearActionError();
    try {
      const res = await apiPost(`/api/admin/inbound_messages/${messageId}/auto_assign_by_email`, {});
      setActionMsg(`Auto-assign OK: client_id=${res?.client_id ?? "?"}, status=${res?.status ?? "?"}`);
      await loadList();
      await loadDetail(messageId);
      await loadSuggestion(messageId);
    } catch (e) {
      handleActionError(e?.message || "Auto-assign failed", () => autoAssignByEmail(messageId));
    }
  }

  async function assignSuggestedContact(messageId) {
    if (!messageId) return;
    setActionMsg("");
    clearActionError();
    setRowActionId(messageId);
    try {
      const res = await apiPost(`/api/admin/inbound_messages/${messageId}/assign_suggested_contact`, {});
      setActionMsg(`Assigned suggested contact: client_id=${res?.client_id ?? "?"}, status=${res?.status ?? "?"}`);
      await loadList();
      await loadDetail(messageId);
      await loadSuggestion(messageId);
    } catch (e) {
      handleActionError(e?.message || "Assign suggested contact failed", () => assignSuggestedContact(messageId));
    } finally {
      setRowActionId(null);
    }
  }

  async function createOrderFromInbound(messageId) {
    if (!messageId) return;
    setActionMsg("");
    clearActionError();
    setRowActionId(messageId);
    const snapshot = items;
    applyMessageOptimistic(messageId, { status: "linked", order_id: -1, optimistic_pending_order: true });
    try {
      const res = await apiPost(`/api/admin/inbound_messages/${messageId}/create_order`, {});
      applyMessageOptimistic(messageId, { status: "linked", order_id: res?.id ?? null, optimistic_pending_order: false });
      setActionMsg(`Linked to order #${res?.id ?? "?"} (${res?.order_no ?? "-"})`);
      await loadList();
      await loadOrders();
      await loadDetail(messageId);
    } catch (e) {
      setItems(snapshot);
      setDetail((prev) => (prev?.message?.id === messageId ? { ...prev, message: snapshot.find((x) => x.id === messageId) || prev.message } : prev));
      handleActionError(e?.message || "Create order failed", () => createOrderFromInbound(messageId));
    } finally {
      setRowActionId(null);
    }
  }

  async function linkInboundToOrder(messageId, orderId) {
    if (!messageId || !orderId) return;
    setActionMsg("");
    clearActionError();
    setRowActionId(messageId);
    const snapshot = items;
    applyMessageOptimistic(messageId, { order_id: Number(orderId), linked_to_order: true });
    try {
      const res = await apiPost(`/api/admin/inbound_messages/${messageId}/assign_order`, { order_id: Number(orderId) });
      setActionMsg(`Linked to order #${res?.order_id ?? orderId}`);
      await loadList();
      await loadDetail(messageId);
    } catch (e) {
      setItems(snapshot);
      setDetail((prev) => (prev?.message?.id === messageId ? { ...prev, message: snapshot.find((x) => x.id === messageId) || prev.message } : prev));
      const err = String(e?.message || "");
      if (err.includes("404")) {
        handleActionError("Order or inbound message not found", () => linkInboundToOrder(messageId, orderId));
      } else if (err.includes("422")) {
        handleActionError("Invalid order_id payload", () => linkInboundToOrder(messageId, orderId));
      } else {
        handleActionError(err || "Link to order failed", () => linkInboundToOrder(messageId, orderId));
      }
    } finally {
      setRowActionId(null);
    }
  }

  async function attachInboundAttachments(messageId) {
    if (!messageId) return;
    setActionMsg("");
    clearActionError();
    try {
      const res = await apiPost(`/api/admin/inbound_messages/${messageId}/attach_attachments_to_order`, {});
      setActionMsg(
        `Attached ${res?.attached_count ?? 0}/${res?.attachments_total ?? 0} attachments to order`
      );
      await loadDetail(messageId);
    } catch (e) {
      handleActionError(e?.message || "Attach attachments failed", () => attachInboundAttachments(messageId));
    }
  }

  async function updateInboundStatus(messageId, status) {
    if (!messageId || !status) return;
    setActionMsg("");
    clearActionError();
    setRowActionId(messageId);
    const snapshot = items;
    applyMessageOptimistic(messageId, { status });
    try {
      const res = await apiPatch(`/api/admin/inbound_messages/${messageId}/status`, { status });
      setActionMsg(`Status updated: ${res?.status ?? "?"}`);
      await loadList();
      await loadDetail(messageId);
    } catch (e) {
      setItems(snapshot);
      setDetail((prev) => (prev?.message?.id === messageId ? { ...prev, message: snapshot.find((x) => x.id === messageId) || prev.message } : prev));
      handleActionError(e?.message || "Status update failed", () => updateInboundStatus(messageId, status));
    } finally {
      setRowActionId(null);
    }
  }

  function toggleSelectedMessage(messageId) {
    setSelectedMessageIds((prev) => (prev.includes(messageId) ? prev.filter((id) => id !== messageId) : [...prev, messageId]));
  }

  function toggleSelectAllVisible() {
    const visibleIds = filteredItems.map((m) => m.id);
    const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedMessageIds.includes(id));
    if (allSelected) {
      setSelectedMessageIds((prev) => prev.filter((id) => !visibleIds.includes(id)));
      return;
    }
    const merged = new Set([...selectedMessageIds, ...visibleIds]);
    setSelectedMessageIds(Array.from(merged));
  }

  async function batchMarkProcessed() {
    if (!selectedMessageIds.length) return;
    clearActionError();
    const snapshot = items;
    setItems((prev) => prev.map((it) => (selectedMessageIds.includes(it.id) ? { ...it, status: "closed" } : it)));
    try {
      await Promise.all(selectedMessageIds.map((id) => apiPatch(`/api/admin/inbound_messages/${id}/status`, { status: "closed" })));
      setActionMsg(`Marked processed: ${selectedMessageIds.length} messages.`);
      setSelectedMessageIds([]);
      await loadList();
    } catch (e) {
      setItems(snapshot);
      handleActionError(e?.message || "Batch mark processed failed", () => batchMarkProcessed());
    }
  }

  async function batchLinkToOrder() {
    if (!selectedMessageIds.length || !batchOrderId) return;
    clearActionError();
    const targetOrderId = Number(batchOrderId);
    const snapshot = items;
    setItems((prev) => prev.map((it) => (selectedMessageIds.includes(it.id) ? { ...it, order_id: targetOrderId } : it)));
    try {
      await Promise.all(
        selectedMessageIds.map((id) =>
          apiPost(`/api/admin/inbound_messages/${id}/assign_order`, { order_id: targetOrderId })
        )
      );
      setActionMsg(`Linked ${selectedMessageIds.length} messages to order #${targetOrderId}.`);
      setSelectedMessageIds([]);
      await loadList();
    } catch (e) {
      setItems(snapshot);
      handleActionError(e?.message || "Batch link failed", () => batchLinkToOrder());
    }
  }

  const detailMsg = detail?.message || null;
  const attachments = detail?.attachments || [];
  const bodyText = detail?.body_text || "";
  const bodyTextDisplay = showFullBody ? bodyText : bodyText.slice(0, 3000);
  const attachmentsTotal = Array.isArray(attachments) ? attachments.length : 0;
  const attachmentsAttachedCount = Array.isArray(attachments)
    ? attachments.filter((a) => a?.attached_order_id).length
    : 0;

  const suggestedContact = suggestion?.suggested_contact || null;
  const candidates = Array.isArray(suggestion?.candidates) ? suggestion.candidates : [];
  const strategy = suggestion?.strategy || "";

  const assignSuggestedDisabled = !suggestedContact || suggestionLoading;
  const assignSuggestedHint = suggestedContact
    ? "Assignment will be applied only after explicit admin click."
    : "No exact suggested contact match found.";

  const status = detailMsg?.status || "";
  const isClosed = status === "closed";
  const canCreateOrder = !!detailMsg?.client_id && !detailMsg?.order_id && status === "waiting_client";
  const canMarkWaitingClient = status === "new";
  const canCloseInbound = status === "new" || status === "waiting_client" || status === "linked";
  const canAutoAssign = status === "new" || status === "waiting_client";

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: isNarrowLayout ? "1fr" : "minmax(420px, 520px) minmax(0, 1fr)",
        gap: 24,
        alignItems: "start",
        width: "100%",
        maxWidth: 1400,
        margin: "0 auto",
        padding: "16px 24px",
        boxSizing: "border-box",
      }}
    >
      <div style={{ border: "1px solid #ddd", borderRadius: 8, padding: 12 }}>
        <div style={{ marginBottom: 12, padding: 10, border: "1px solid #ddd", borderRadius: 8 }}>
          <div style={{ fontWeight: 600 }}>IMAP Poller</div>

          {pollerError ? (
            <div style={{ marginTop: 6 }}>
              Status: <b>UNKNOWN</b> — {pollerError}
            </div>
          ) : !pollerStatus ? (
            <div style={{ marginTop: 6 }}>Loading...</div>
          ) : (
            <div style={{ marginTop: 6 }}>
              Status: <b>{pollerStatus.status?.toUpperCase?.() || "UNKNOWN"}</b>
              {pollerStatus.created_at ? <> — last: {String(pollerStatus.created_at)}</> : null}

              {pollerStatus.status === "ok" && pollerStatus.payload ? (
                <>
                  {" "}
                  — processed: {pollerStatus.payload.messages_processed ?? "?"}, uids:{" "}
                  {pollerStatus.payload.uids_found ?? "?"}, duration_ms:{" "}
                  {pollerStatus.payload.duration_ms ?? "?"}
                </>
              ) : null}

              {pollerStatus.status === "error" && pollerStatus.payload ? (
                <>
                  {" "}
                  — {pollerStatus.payload.error_type}: {pollerStatus.payload.error_message}
                </>
              ) : null}
            </div>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
          <h2 style={{ margin: 0 }}>Inbound messages</h2>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", minWidth: 0 }}>
            <button onClick={toggleSelectAllVisible} style={{ padding: "6px 10px", minHeight: 34, lineHeight: 1.2 }}>
              {filteredItems.length > 0 && filteredItems.every((m) => selectedMessageIds.includes(m.id))
                ? "Unselect visible"
                : "Select visible"}
            </button>
            <button
              onClick={batchMarkProcessed}
              disabled={!selectedMessageIds.length}
              style={{ padding: "6px 10px", minHeight: 34, lineHeight: 1.2 }}
            >
              Batch processed
            </button>
            <select
              value={batchOrderId}
              onChange={(e) => setBatchOrderId(e.target.value)}
              style={{ padding: "6px 8px", minWidth: 170, maxWidth: 280, minHeight: 34, lineHeight: 1.2 }}
            >
              <option value="">Batch link order...</option>
              {filteredOrders.map((o) => (
                <option key={o.id} value={o.id}>
                  #{o.id} | {o.order_no || "-"}
                </option>
              ))}
            </select>
            <button
              onClick={batchLinkToOrder}
              disabled={!selectedMessageIds.length || !batchOrderId}
              style={{ padding: "6px 10px", minHeight: 34, lineHeight: 1.2 }}
            >
              Batch link
            </button>
            <button onClick={loadList} disabled={loading} style={{ padding: "6px 10px", minHeight: 34, lineHeight: 1.2 }}>
              Refresh
            </button>
          </div>
        </div>

        <div style={{ marginTop: 10, display: "grid", gap: 8 }}>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", minWidth: 0 }}>
            <label style={{ fontSize: 12, opacity: 0.8 }}>Status:</label>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              style={{ padding: "6px 8px", flex: "1 1 220px", minWidth: 220, maxWidth: 420, minHeight: 34, lineHeight: 1.2 }}
            >
              <option value="">(all)</option>
              <option value="needs_attention">needs_attention</option>
              <option value="new">new</option>
              <option value="waiting_client">waiting_client</option>
              <option value="linked">linked</option>
              <option value="closed">closed</option>
            </select>
          </div>
          <label style={{ fontSize: 12 }}>
            <input type="checkbox" checked={filterUnreadOnly} onChange={(e) => setFilterUnreadOnly(e.target.checked)} /> unread only
          </label>
          <label style={{ fontSize: 12 }}>
            <input
              type="checkbox"
              checked={filterHasAttachments}
              onChange={(e) => setFilterHasAttachments(e.target.checked)}
            /> has attachments
          </label>
          <label style={{ fontSize: 12 }}>
            <input type="checkbox" checked={filterNotLinked} onChange={(e) => setFilterNotLinked(e.target.checked)} /> not linked
          </label>
          <input
            value={orderSearch}
            onChange={(e) => setOrderSearch(e.target.value)}
            placeholder="Order search (#id/order_no/title)"
            style={{ padding: "6px 8px", minHeight: 34, lineHeight: 1.2, minWidth: 0 }}
          />
        </div>

        {loading ? <p style={{ marginTop: 12 }}>Loading...</p> : null}
        {filteredItems.length === 0 && !loading ? <p style={{ marginTop: 12, opacity: 0.7 }}>No inbox messages.</p> : null}
        {selectedMessageIds.length > 0 ? (
          <p style={{ marginTop: 8, fontSize: 12, opacity: 0.8 }}>Selected: {selectedMessageIds.length}</p>
        ) : null}

        <div style={{ marginTop: 12, display: "grid", gap: 8 }}>
          {filteredItems.map((m) => {
            const suggested = m?.suggested_contact || null;
            const suggestedOrder = m?.suggested_order || null;
            const isRowLoading = rowActionId === m.id;
            const rowStatus = m?.status || "";
            const statusUi = statusBadge(rowStatus);
            const canAssign = !!suggested && (rowStatus === "new" || rowStatus === "waiting_client");
            const canWaiting = rowStatus === "new";
            const canClose = rowStatus === "new" || rowStatus === "waiting_client" || rowStatus === "linked";
            const canCreateOrder = !!m?.client_id && !m?.order_id;
            const selectedOrderId = rowOrderSelection[m.id] || "";
            return (
              <div
                key={m.id}
                onClick={() => setSelectedId(m.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") setSelectedId(m.id);
                }}
                style={{
                  textAlign: "left",
                  padding: 10,
                  borderRadius: 8,
                  border: selectedId === m.id ? "2px solid #627984" : "1px solid #aeb8bf",
                  background: "#ffffff",
                  color: "#202a30",
                  cursor: "pointer",
                  minWidth: 0,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <input
                      type="checkbox"
                      checked={selectedMessageIds.includes(m.id)}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleSelectedMessage(m.id)}
                    />
                    <strong style={{ fontSize: 13 }}>#{m.id}</strong>
                  </div>
                  <span
                    style={{
                      fontSize: 11,
                      padding: "2px 6px",
                      borderRadius: 6,
                      background: statusUi.bg,
                      color: statusUi.color,
                    }}
                  >
                    {m.status}
                  </span>
                </div>
                <div style={{ fontSize: 12, marginTop: 4, opacity: 0.9, fontWeight: rowStatus === "new" ? 700 : 400, overflowWrap: "anywhere" }}>
                  {m.from_email}
                </div>
                <div style={{ fontSize: 12, marginTop: 2, opacity: 0.7, overflowWrap: "anywhere", wordBreak: "break-word" }}>
                  {m.subject || "(no subject)"}
                </div>
                {m.body_preview ? (
                  <div style={{ fontSize: 12, marginTop: 4, opacity: 0.7, fontStyle: "italic", overflowWrap: "anywhere", wordBreak: "break-word" }}>
                    {m.body_preview}
                  </div>
                ) : null}
                <div style={{ marginTop: 6, display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {rowStatus === "new" ? (
                    <span style={{ fontSize: 11, padding: "2px 6px", borderRadius: 6, background: "#fee2e2", color: "#991b1b" }}>
                      UNREAD
                    </span>
                  ) : null}
                  <span style={{ fontSize: 11, padding: "2px 6px", borderRadius: 6, background: "#dbeafe" }}>
                    {Number(m.attachments_count || 0) > 0 ? "ATTACH" : "NO ATTACH"}: {m.attachments_count ?? 0}
                  </span>
                  <span style={{ fontSize: 11, padding: "2px 6px", borderRadius: 6, background: "#dbeafe" }}>
                    Client: {m.client_name || m.client_id || "-"}
                  </span>
                  {m.order_id && Number(m.order_id) > 0 ? (
                    <span style={{ fontSize: 11, padding: "2px 6px", borderRadius: 6, background: "#dcfce7", color: "#166534" }}>
                      Order #{m.order_id}
                    </span>
                  ) : m.optimistic_pending_order ? (
                    <span style={{ fontSize: 11, padding: "2px 6px", borderRadius: 6, background: "#dbeafe", color: "#075985" }}>
                      Creating order...
                    </span>
                  ) : (
                    <span style={{ fontSize: 11, padding: "2px 6px", borderRadius: 6, background: "#e9ecee", color: "#26343c" }}>
                      NOT LINKED
                    </span>
                  )}
                </div>
                {suggestedOrder && !m.order_id ? (
                  <div style={{ marginTop: 6, fontSize: 12, color: "#075985" }}>
                    Suggested match found: order #{suggestedOrder.id} ({suggestedOrder.order_no || "-"})
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        linkInboundToOrder(m.id, suggestedOrder.id);
                      }}
                      disabled={isRowLoading}
                      style={{ marginLeft: 8, padding: "4px 8px" }}
                    >
                      3.2. Susieti su siūlomu užsakymu — laiškas {m.id}, užsakymas {suggestedOrder.id}
                    </button>
                  </div>
                ) : null}
                <div style={{ fontSize: 11, marginTop: 4, opacity: 0.6 }}>
                  received: {fmtDt(m.received_at)} | client_id: {m.client_id ?? "-"} | order_id: {Number(m.order_id) > 0 ? m.order_id : "-"}
                </div>

                <div style={{ marginTop: 6, display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  {rowStatus === "linked" && m.order_id ? (
                    <a
                      href={`/orders/${m.order_id}`}
                      onClick={(e) => e.stopPropagation()}
                      style={{ padding: "6px 8px", display: "inline-block" }}
                    >
                      View Order
                    </a>
                  ) : null}
                  {canAssign ? (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        assignSuggestedContact(m.id);
                      }}
                      disabled={isRowLoading}
                      style={{ padding: "6px 8px" }}
                      title="K1. Priskirti siūlomą kontaktą (neprivaloma)"
                    >
                      K1. Priskirti siūlomą kontaktą (neprivaloma) — laiškas {m.id}
                    </button>
                  ) : null}
                  {canWaiting ? (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        updateInboundStatus(m.id, "waiting_client");
                      }}
                      disabled={isRowLoading}
                      style={{ padding: "6px 8px" }}
                    >
                      Waiting
                    </button>
                  ) : null}
                  {canClose ? (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        updateInboundStatus(m.id, "closed");
                      }}
                      disabled={isRowLoading}
                      style={{ padding: "6px 8px" }}
                    >
                      Mark processed
                    </button>
                  ) : null}
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      createOrderFromInbound(m.id);
                    }}
                    disabled={isRowLoading || !canCreateOrder}
                    style={{ padding: "6px 8px" }}
                  >
                    Create Order
                  </button>
                  <input
                    type="number"
                    min="1"
                    value={selectedOrderId}
                    onClick={(e) => e.stopPropagation()}
                    onChange={(e) => setRowOrderSelection((prev) => ({ ...prev, [m.id]: e.target.value }))}
                    placeholder="Order ID"
                    style={{ padding: "6px 8px", width: 120 }}
                  />
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      linkInboundToOrder(m.id, selectedOrderId);
                    }}
                    disabled={isRowLoading || !selectedOrderId}
                    style={{ padding: "6px 8px" }}
                  >
                    3.2. Priskirti pagal įvestą užsakymo ID — laiškas {m.id}, užsakymas {selectedOrderId || "nepasirinktas"}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div style={{ border: "1px solid #ddd", borderRadius: 8, padding: 12 }}>
        <h2 style={{ marginTop: 0 }}>Detail</h2>

        {err ? (
          <div style={{ marginBottom: 10, padding: 10, borderRadius: 8, background: "#fee2e2", color: "#991b1b" }}>
            <div>{String(err)}</div>
            {retryAction ? (
              <button
                style={{ marginTop: 8, padding: "6px 10px" }}
                onClick={() => {
                  if (retryAction) retryAction();
                }}
              >
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {actionMsg ? (
          <div style={{ marginBottom: 10, padding: 10, borderRadius: 8, background: "#dcfce7", color: "#166534" }}>
            {actionMsg}
          </div>
        ) : null}

        {!selectedId ? <p>Pasirink įrašą kairėje.</p> : null}
        {detailLoading ? <p>Loading...</p> : null}

        {detailMsg ? (
            <div style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "grid", gap: 6 }}>
              <div>
                <strong>ID:</strong> {detailMsg.id}
              </div>
              <div>
                <strong>From:</strong> {detailMsg.from_email}
              </div>
              <div>
                <strong>Subject:</strong> {detailMsg.subject || "(no subject)"}
              </div>
              <div>
                <strong>Current status:</strong> {detailMsg.status}
              </div>
              <div>
                <strong>client_id:</strong> {detailMsg.client_id ?? "-"} • <strong>order_id:</strong>{" "}
                {Number(detailMsg.order_id) > 0 ? detailMsg.order_id : "-"}
              </div>
              <div style={{ fontSize: 12, opacity: 0.7 }}>
                received: {fmtDt(detailMsg.received_at)} • created: {fmtDt(detailMsg.created_at)}
              </div>

              {!isClosed ? (
                <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {detailMsg.draft_id ? (
                    <Link to={`/drafts/${detailMsg.draft_id}`} style={{ padding: "8px 12px" }}>
                      Bendra dokumentų peržiūra
                    </Link>
                  ) : null}
                  {canAutoAssign ? (
                    <button
                      onClick={() => autoAssignByEmail(detailMsg.id)}
                      style={{ padding: "8px 12px" }}
                      disabled={!detailMsg.id}
                    >
                      Auto-assign by email
                    </button>
                  ) : null}

                  {canMarkWaitingClient ? (
                    <button
                      onClick={() => updateInboundStatus(detailMsg.id, "waiting_client")}
                      style={{ padding: "8px 12px" }}
                    >
                      Mark waiting_client
                    </button>
                  ) : null}

                  {status === "waiting_client" ? (
                    <button
                      onClick={() => createOrderFromInbound(detailMsg.id)}
                      style={{ padding: "8px 12px" }}
                      disabled={!canCreateOrder}
                      title={canCreateOrder ? "Create Order from inbound" : "Requires client_id"}
                    >
                      Create Order
                    </button>
                  ) : null}

                  {status === "linked" && Number(detailMsg.order_id) > 0 ? (
                    <a href={`/orders/${detailMsg.order_id}`} style={{ padding: "8px 12px", display: "inline-block" }}>
                      View Order #{detailMsg.order_id}
                    </a>
                  ) : null}

                  {Number.isSafeInteger(detailMsg.order_id) && detailMsg.order_id > 0 ? (
                    <button
                      onClick={() => attachInboundAttachments(detailMsg.id)}
                      style={{ padding: "8px 12px" }}
                      disabled={Number(detailMsg.order_id) <= 0 || attachmentsTotal === 0 || attachmentsAttachedCount === attachmentsTotal}
                      title={
                        Number(detailMsg.order_id) <= 0
                          ? "Requires order_id"
                          : attachmentsTotal === 0
                          ? "No attachments"
                          : attachmentsAttachedCount === attachmentsTotal
                          ? "All attachments already attached"
                          : "Attach inbound attachments to order"
                      }
                    >
                      3.3. Susieti laiško priedus su užsakymu — laiškas {detailMsg.id}, užsakymas {detailMsg.order_id} ({attachmentsAttachedCount}/{attachmentsTotal})
                    </button>
                  ) : null}

                  {canCloseInbound ? (
                    <button
                      onClick={() => updateInboundStatus(detailMsg.id, "closed")}
                      style={{ padding: "8px 12px" }}
                    >
                      Mark processed
                    </button>
                  ) : null}

                  <button
                    onClick={() => loadSuggestion(detailMsg.id)}
                    style={{ padding: "8px 12px" }}
                    disabled={!detailMsg.id || suggestionLoading}
                    title="Atnaujinti pasiūlymą"
                  >
                    Refresh suggestion
                  </button>
                </div>
              ) : null}
            </div>

            <div style={{ borderTop: "1px solid #eee", paddingTop: 12 }}>
              <h3 style={{ margin: "8px 0" }}>Email body</h3>
              {bodyText ? (
                <div style={{ display: "grid", gap: 8 }}>
                  <pre
                    style={{
                      margin: 0,
                      padding: 10,
                      background: "#ffffff",
                      border: "1px solid #aeb8bf",
                      borderRadius: 8,
                      color: "#202a30",
                      whiteSpace: "pre-wrap",
                      wordBreak: "break-word",
                      fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New', monospace",
                      fontSize: 12,
                      maxHeight: showFullBody ? "none" : 320,
                      overflow: "auto",
                    }}
                  >
                    {bodyTextDisplay}
                    {!showFullBody && bodyText.length > 3000 ? "…" : ""}
                  </pre>
                  {bodyText.length > 3000 ? (
                    <button onClick={() => setShowFullBody((v) => !v)} style={{ padding: "6px 10px", width: 120 }}>
                      {showFullBody ? "Show less" : "Show more"}
                    </button>
                  ) : null}
                </div>
              ) : (
                <p style={{ opacity: 0.7 }}>No email body available</p>
              )}
            </div>

            {/* Phase 2.6 Suggested contact block */}
            <div style={{ borderTop: "1px solid #eee", paddingTop: 12 }}>
              <h3 style={{ margin: "8px 0" }}>Suggested contact</h3>

              {suggestionLoading ? <p style={{ margin: "6px 0" }}>Loading suggestion...</p> : null}

              {suggestionErr ? (
                <div style={{ marginBottom: 10, padding: 10, borderRadius: 8, background: "#fef3c7", color: "#854d0e" }}>
                  {String(suggestionErr)}
                </div>
              ) : null}

              {!suggestionLoading && !suggestionErr ? (
                <div style={{ display: "grid", gap: 10 }}>
                  <div style={{ fontSize: 12, opacity: 0.75 }}>
                    strategy: <code>{strategy || "-"}</code>
                  </div>

                  {suggestedContact ? (
                    <ContactCard title="Suggested (top match)" contact={suggestedContact} />
                  ) : (
                    <p style={{ margin: "6px 0", opacity: 0.7 }}>No suggested contact.</p>
                  )}

                  {candidates.length > 0 ? (
                    <div style={{ display: "grid", gap: 8 }}>
                      <div style={{ fontSize: 12, opacity: 0.75 }}>Candidates:</div>
                      {candidates.map((c, idx) => (
                        <div key={`${c?.contact?.id ?? idx}-${idx}`} style={{ display: "grid", gap: 6 }}>
                          <div style={{ fontSize: 12, opacity: 0.8 }}>
                            score: <code>{c?.score ?? "-"}</code> • reason: <code>{c?.reason ?? "-"}</code>
                          </div>
                          <ContactCard title={`Candidate #${idx + 1}`} contact={c?.contact || null} />
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p style={{ margin: "6px 0", opacity: 0.7 }}>No candidates.</p>
                  )}

                  {!isClosed ? (
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 2 }}>
                      <button
                        disabled={assignSuggestedDisabled || !suggestedContact}
                        style={{ padding: "8px 12px" }}
                        title={assignSuggestedHint}
                        onClick={() => assignSuggestedContact(detailMsg.id)}
                      >
                        Assign suggested contact
                      </button>
                      <span style={{ fontSize: 12, opacity: 0.7 }}>{assignSuggestedHint}</span>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>

            <div style={{ marginTop: 6 }}>
              <h3 style={{ margin: "8px 0" }}>Attachments</h3>
              {attachments.length === 0 ? (
                <p style={{ opacity: 0.7 }}>No attachments.</p>
              ) : (
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {attachments.map((a) => {
                    const contentUrl = `/api/admin/inbound_messages/${detailMsg.id}/attachments/${a.id}/content`;
                    const canPreview = isPdf(a.content_type, a.filename) || isImage(a.content_type, a.filename);
                    return (
                      <li key={a.id} style={{ marginBottom: 6 }}>
                        <code>{a.filename}</code> ({a.content_type || "?"}, {fmtSize(a.size)}) | linked_doc: {a.linked_document_id ?? "-"}
                        <span style={{ marginLeft: 8, display: "inline-flex", gap: 6 }}>
                          {canPreview ? (
                            <button
                              style={{ padding: "4px 8px" }}
                              onClick={() =>
                                setPreviewItem({
                                  id: a.id,
                                  filename: a.filename,
                                  content_type: a.content_type,
                                  url: contentUrl,
                                })
                              }
                            >
                              Preview
                            </button>
                          ) : null}
                          <a href={contentUrl} target="_blank" rel="noreferrer" style={{ padding: "4px 8px", display: "inline-block" }}>
                            Open
                          </a>
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>
        ) : null}
      </div>

      {previewItem ? (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(2, 6, 23, 0.7)",
            zIndex: 1000,
            display: "grid",
            placeItems: "center",
            padding: 16,
          }}
          onClick={() => setPreviewItem(null)}
        >
          <div
            style={{
              width: "min(1100px, 96vw)",
              height: "min(85vh, 900px)",
              background: "#f2f5f7",
              border: "1px solid #aeb8bf",
              borderRadius: 10,
              display: "grid",
              gridTemplateRows: "auto 1fr",
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ padding: 12, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div style={{ color: "#202a30" }}>
                <strong>Attachment preview</strong> | {previewItem.filename}
              </div>
              <button onClick={() => setPreviewItem(null)} style={{ padding: "6px 10px" }}>
                Close
              </button>
            </div>
            <div style={{ padding: 12, overflow: "auto" }}>
              {isPdf(previewItem.content_type, previewItem.filename) ? (
                <iframe
                  title="attachment-preview"
                  src={previewItem.url}
                  style={{ width: "100%", height: "100%", border: "1px solid #aeb8bf", borderRadius: 8 }}
                />
              ) : isImage(previewItem.content_type, previewItem.filename) ? (
                <img src={previewItem.url} alt={previewItem.filename} style={{ maxWidth: "100%", maxHeight: "100%" }} />
              ) : (
                <p style={{ color: "#26343c" }}>Preview is not available for this file type.</p>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
