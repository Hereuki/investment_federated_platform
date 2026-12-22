// Calls to the portal's API (docs/contracts/api/web.md, 4.1). Same origin, the cookie only;
// never an Authorization header. Changing requests carry the CSRF header named by /me.

export interface ApiErrorBody {
  code: string;
  message: string;
  audit_ref: string | null;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly body: ApiErrorBody,
  ) {
    super(body.message);
  }
}

export interface Me {
  signed_in: boolean;
  user: { sub: string; username: string; display_name: string; job_roles: string[] } | null;
  cell: string;
  region: string;
  cells: { cell: string; region: string; url: string; current: boolean }[];
  csrf: { cookie: string; header: string };
  sign_in_url: string;
}

export interface ModelRoute {
  route: "local" | "hosted" | "none";
  engine: string | null;
  rule: string | null;
  hosted_configured: boolean | null;
}

export interface ContextAgent {
  agent: string;
  display_name: string;
  description: string;
  default: boolean;
  model_route: ModelRoute;
}

export interface WorkingContext {
  context_id: string;
  label: string;
  region: string;
  barrier: string;
  agents: ContextAgent[];
  automatic_model_routes: string[];
}

export interface CreatedTurn {
  turn_id: string;
  conversation_id: string;
  title: string;
  events_url: string;
  route: { agent: string; display_name: string; model_route: ModelRoute };
}

let csrf: Me["csrf"] | null = null;

function cookie(name: string): string {
  for (const part of document.cookie.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return rest.join("=");
  }
  return "";
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers[csrf.header] = cookie(csrf.cookie);
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = data?.error ?? { code: "internal_error", message: "Something went wrong.", audit_ref: null };
    throw new ApiError(response.status, error);
  }
  return data as T;
}

export async function getMe(): Promise<Me> {
  const me = await call<Me>("GET", "/api/v1/me");
  csrf = me.csrf;
  return me;
}

export const getContexts = () =>
  call<{ items: WorkingContext[] }>("GET", "/api/v1/contexts").then((b) => b.items);

export const createTurn = (body: unknown) => call<CreatedTurn>("POST", "/api/v1/turns", body);

export const readTurn = (turnId: string) => call<{ turn: Record<string, unknown> }>("GET", `/api/v1/turns/${turnId}`);

export const signOut = () => call<{ redirect_to: string }>("POST", "/api/v1/auth/logout");
