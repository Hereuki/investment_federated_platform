// Every call of the typed client goes through portalFetch (the orval "mutator").
// Rules: docs/contracts/api/web.md, 4.1, and portal.md, 5.6 and 6.
//
// - fetch with credentials "same-origin" and Accept: application/json; never an
//   Authorization header (any such header given by a caller is removed).
// - POST, PUT, PATCH, DELETE carry the CSRF header named by GET /api/v1/me with the value of
//   the cookie it names.
// - 403 csrf_failed: GET /api/v1/me once (it sets the cookie again), then the request once more.
// - 401 unauthenticated: the handler set by the application runs (drop all data, go to the
//   sign-in screen), and the call fails.
// - Any answer that is not 2xx becomes an ApiError with the code of the error body.

import { API_BASE } from "./base";

export interface CsrfSettings {
  cookie: string | null;
  header: string;
}

const csrf: CsrfSettings = { cookie: null, header: "X-CSRFToken" };

/** Taken from `me.csrf` each time GET /api/v1/me is read. */
export function setCsrfSettings(settings: { cookie: string; header: string }): void {
  csrf.cookie = settings.cookie;
  csrf.header = settings.header;
}

export function getCsrfSettings(): CsrfSettings {
  return { ...csrf };
}

let onUnauthenticated: (() => void) | null = null;

/** The application's reaction to 401 unauthenticated on any call. */
export function setUnauthenticatedHandler(handler: (() => void) | null): void {
  onUnauthenticated = handler;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly auditRef: string | null;

  constructor(status: number, code: string, message: string, auditRef: string | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.auditRef = auditRef;
  }
}

const CHANGING = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/** The value of one cookie of this page, or null. */
export function readCookie(name: string): string | null {
  for (const part of document.cookie.split(";")) {
    const eq = part.indexOf("=");
    if (eq < 0) continue;
    if (part.slice(0, eq).trim() === name) {
      return decodeURIComponent(part.slice(eq + 1).trim());
    }
  }
  return null;
}

function buildHeaders(method: string, given: HeadersInit | undefined): Headers {
  const headers = new Headers(given);
  headers.delete("Authorization");
  headers.set("Accept", "application/json");
  if (CHANGING.has(method)) {
    const value = csrf.cookie ? readCookie(csrf.cookie) : null;
    if (value) headers.set(csrf.header, value);
  }
  return headers;
}

function assertSameOrigin(url: string): void {
  if (!url.startsWith(`${API_BASE}/`) || url.startsWith("//")) {
    throw new ApiError(0, "validation_failed", `Refused to call an address outside ${API_BASE}.`, null);
  }
}

async function send(url: string, options: RequestInit): Promise<Response> {
  const method = (options.method ?? "GET").toUpperCase();
  try {
    return await fetch(url, {
      ...options,
      method,
      headers: buildHeaders(method, options.headers),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "portal_unavailable", "The portal cannot be reached.", null);
  }
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function toError(response: Response, body: unknown): ApiError {
  const detail = (body as { error?: { code?: unknown; message?: unknown; audit_ref?: unknown } } | null)?.error;
  if (detail && typeof detail.code === "string") {
    return new ApiError(
      response.status,
      detail.code,
      typeof detail.message === "string" ? detail.message : "",
      typeof detail.audit_ref === "string" ? detail.audit_ref : null,
    );
  }
  const code = response.status >= 500 ? "portal_unavailable" : "internal_error";
  return new ApiError(response.status, code, `The portal answered ${response.status}.`, null);
}

/** GET /api/v1/me without the typed client: used to get the CSRF cookie again. */
async function refreshCsrf(): Promise<void> {
  const response = await send(`${API_BASE}/me`, { method: "GET" });
  if (!response.ok) return;
  const body = (await readBody(response)) as { csrf?: { cookie?: unknown; header?: unknown } } | null;
  if (body?.csrf && typeof body.csrf.cookie === "string" && typeof body.csrf.header === "string") {
    setCsrfSettings({ cookie: body.csrf.cookie, header: body.csrf.header });
  }
}

/**
 * The mutator of the generated client. Resolves with `{ data, status, headers }` for a 2xx
 * answer; throws ApiError for anything else.
 */
export async function portalFetch<T>(url: string, options: RequestInit): Promise<T> {
  assertSameOrigin(url);
  let response = await send(url, options);
  let body = await readBody(response);
  let error = response.ok ? null : toError(response, body);

  if (error?.status === 403 && error.code === "csrf_failed") {
    await refreshCsrf();
    response = await send(url, options);
    body = await readBody(response);
    error = response.ok ? null : toError(response, body);
  }
  if (error) {
    if (error.status === 401 && error.code === "unauthenticated" && onUnauthenticated) {
      onUnauthenticated();
    }
    throw error;
  }
  return { data: body, status: response.status, headers: response.headers } as T;
}

/** The body of a 2xx answer of a generated call. */
export async function data<R extends { status: number; data: unknown }>(
  call: Promise<R>,
): Promise<Extract<R, { status: 200 | 201 }>["data"]> {
  const result = await call;
  return result.data as Extract<R, { status: 200 | 201 }>["data"];
}
