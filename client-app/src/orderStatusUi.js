const STATUS_UI = {
  new: { label: "new", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
  in_review: { label: "in review", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
  waiting_client: { label: "waiting client", badgeBg: "#f59e0b", badgeFg: "#111827", badgeBorder: "#b45309", attention: true },
  prepared: { label: "prepared", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
  submitted: { label: "submitted", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
  released: { label: "released", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
  done: { label: "done", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
  linked: { label: "linked", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
  closed: { label: "closed", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false },
};

const DEFAULT_STATUS_UI = { label: "unknown", badgeBg: "#1f2937", badgeFg: "#e5e7eb", badgeBorder: "#334155", attention: false };

export function getStatusUi(status) {
  if (!status) return DEFAULT_STATUS_UI;
  return STATUS_UI[status] || { ...DEFAULT_STATUS_UI, label: String(status).replaceAll("_", " ") };
}

export function getNeedsAttention(order) {
  if (!order) return false;
  const statusUi = getStatusUi(order.status);
  if (statusUi.attention) return true;
  if (order.needs_attention === true) return true;
  if (order.has_open_tasks === true) return true;
  const countCandidates = [
    order.missing_info_count,
    order.open_tasks_count,
    order.tasks_open_count,
    order.tasks_count,
  ];
  const count = countCandidates.find((v) => Number.isFinite(Number(v)));
  return Number(count) > 0;
}
