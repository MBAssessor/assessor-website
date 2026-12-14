export async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    credentials: 'include', // <-- ŠITA eilutė svarbiausia cookie auth
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {})
    }
  });

  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }

  if (!res.ok) {
    const error = new Error(
      `${res.status} ${res.statusText}: ${data?.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : text || res.statusText}`
    );
    if (data?.detail !== undefined) {
      error.detail = data.detail;
    }
      error.mismatches = data?.detail?.mismatches || data?.mismatches || [];
      error.status = res.status;
      throw error;
    }

  if (res.status === 204) return null;
  return data;
}

export function interpretApiError(err) {
  if (!err) {
    return { code: "unknown_error", message: "Nežinoma klaida.", hint: "Pabandykite dar kartą." };
  }

  if (err.status === 401 || err.status === 403) {
    return {
      code: "unauthorized",
      message: "Seansas pasibaigė arba neturite teisių.",
      hint: "Prisijunkite dar kartą arba atnaujinkite puslapį.",
      mismatches: err.mismatches || [],
    };
  }

  if (err.status === 422) {
    return {
      code: "validation_error",
      message: err.message || "Validacijos klaida.",
      hint: err.detail?.hint || "Patikrinkite pateiktus duomenis ir bandykite dar kartą.",
      mismatches: Array.isArray(err.mismatches) ? err.mismatches : [],
    };
  }

  if (err.status >= 500) {
    return {
      code: "server_error",
      message: "Serverio klaida.",
      hint: "Bandykite dar kartą po kelių sekundžių.",
      mismatches: err.mismatches || [],
    };
  }

  if (err.name === "TypeError" || err.message?.includes("Failed to fetch")) {
    return {
      code: "network_error",
      message: "Tinklo klaida.",
      hint: "Patikrinkite interneto ryšį ir bandykite dar kartą.",
      mismatches: err.mismatches || [],
    };
  }

  return {
    code: err.code || String(err.status || "error"),
    message: err.message || "Nežinoma klaida.",
    hint: typeof err.detail === "string" ? err.detail : err.detail?.hint || "Pabandykite dar kartą.",
    mismatches: Array.isArray(err.mismatches) ? err.mismatches : [],
  };
}

export function apiGet(path, options = {}) {
  return api(path, { ...options, method: "GET" });
}

export function apiPost(path, body, options = {}) {
  return api(path, {
    ...options,
    method: "POST",
    body: body ? JSON.stringify(body) : "{}",
  });
}

export function apiPatch(path, body, options = {}) {
  return api(path, {
    ...options,
    method: "PATCH",
    body: body ? JSON.stringify(body) : "{}",
  });
}

export async function getBapCertSetupWizard(requestId) {
  return api(`/api/admin/bap-cert-requests/${requestId}/setup-wizard`);
}
