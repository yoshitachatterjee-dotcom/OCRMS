/**
 * ClassFlow API client wrapper with in-memory bearer auth and session-timeout handling.
 * Keeping auth state in memory ensures the Login page is always displayed first on app open.
 */

let authToken = null;
let authUser = null;
let sessionExpiredHandler = null;

export function setSessionExpiredHandler(fn) {
  sessionExpiredHandler = fn;
}

export function getStoredToken() {
  return authToken;
}

export function getStoredUser() {
  return authUser;
}

export function storeAuth(token, user) {
  authToken = token;
  authUser = user;
}

export function clearAuth() {
  authToken = null;
  authUser = null;
}

export function extractErrorMessage(payload, fallback = "Request failed. Please try again.") {
  if (!payload) return fallback;
  if (typeof payload.detail === "string") return payload.detail;
  if (payload.detail && typeof payload.detail.message === "string") return payload.detail.message;
  if (typeof payload.message === "string") return payload.message;
  return fallback;
}

export async function apiRequest(path, options = {}) {
  const { method = "GET", body = null, skipAuthHandling = false, headers = {} } = options;
  const reqHeaders = { ...headers };
  if (authToken) {
    reqHeaders.Authorization = `Bearer ${authToken}`;
  }
  if (body !== null && !(body instanceof FormData)) {
    reqHeaders["Content-Type"] = "application/json";
  }

  let response;
  try {
    response = await fetch(path, {
      method,
      headers: reqHeaders,
      body: body !== null ? (body instanceof FormData ? body : JSON.stringify(body)) : undefined,
    });
  } catch {
    throw new Error("Unable to connect to the ClassFlow Server. Please ensure the application is running.");
  }

  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      data = await response.json();
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    const code = data?.detail?.code || "";
    const msg = extractErrorMessage(data, `Request failed (${response.status}).`);
    if (
      response.status === 401 &&
      !skipAuthHandling &&
      (code === "SESSION_EXPIRED" || code === "SESSION_INVALID" || code === "AUTH_REQUIRED")
    ) {
      if (typeof sessionExpiredHandler === "function") {
        sessionExpiredHandler(msg, code);
      }
    }
    const err = new Error(msg);
    err.status = response.status;
    err.code = code;
    err.data = data;
    throw err;
  }

  return data;
}

export async function downloadCsv(path, filename = "classflow_routine.csv") {
  const response = await fetch(path, {
    headers: authToken ? { Authorization: `Bearer ${authToken}` } : {},
  });
  if (!response.ok) {
    let msg = "Unable to export CSV.";
    try {
      const errData = await response.json();
      msg = extractErrorMessage(errData, msg);
    } catch {
      // ignore parse failure
    }
    throw new Error(msg);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
