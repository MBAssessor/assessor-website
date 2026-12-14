function isOpenTask(t) {
  if (!t || typeof t !== "object") return false;
  if (t.is_done === true) return false;
  if (t.status && String(t.status).toLowerCase() === "done") return false;
  return true;
}

function truncateSummary(text, maxLen = 120) {
  if (!text) return null;
  const s = String(text).trim();
  if (!s) return null;
  if (s.length <= maxLen) return s;
  return `${s.slice(0, maxLen - 1)}…`;
}

export function getHasOpenTasks(order) {
  if (!order) return false;
  if (order.has_open_tasks === true) return true;
  if (Number(order.open_tasks_count) > 0) return true;
  if (Number(order.tasks_open_count) > 0) return true;
  if (Number(order.tasks_count) > 0) return true;
  if (Array.isArray(order.tasks) && order.tasks.some(isOpenTask)) return true;
  return false;
}

export function getMissingInfoSummary(order) {
  if (!order) return null;
  const reason =
    order.waiting_client_reason ||
    order.waiting_client_reason_text ||
    order.waiting_client_reason_code;
  if (reason) return truncateSummary(reason);

  const summary = order.missing_info_summary || order.missing_info;
  if (summary) return truncateSummary(summary);

  if (Number(order.open_tasks_count) > 0 || Number(order.tasks_open_count) > 0) {
    return "Yra atvirų užduočių";
  }

  return null;
}

export function getNeedsAttention(order) {
  if (!order) return false;
  if (order.status === "waiting_client") return true;
  if (order.needs_attention === true) return true;
  if (getHasOpenTasks(order)) return true;
  return false;
}
