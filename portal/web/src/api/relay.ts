// The relayed calls of the steward and oversight areas (portal.md 7.7; web.md 5.8, 5.9), on
// top of the generated client. Each method of the relay has its own operation since branch 31
// (stewardshipApiSteward{Get,Post,Delete}, oversightApiOversight{Get,Post,Delete}). The paths and
// bodies are those of the contract of oversight-service; the portal passes them on unchanged.
// Each call returns the body of a 2xx answer or throws ApiError (src/api/http.ts).

import {
  oversightApiOversightDelete,
  oversightApiOversightGet,
  oversightApiOversightPost,
  stewardshipApiStewardGet,
  stewardshipApiStewardPost,
} from "./generated/portal";

export type Query = Record<string, string | string[] | number | boolean | null | undefined>;

/** One path segment, encoded; ":" stays as it is (glossary terms such as ifp:Issuer). */
function segment(part: string): string {
  return encodeURIComponent(part).replace(/%3A/gi, ":");
}

/** "glossary/ifp:Issuer" plus a query, as the <rest> of /api/v1/steward/<rest>. */
export function relayPath(path: string, query?: Query): string {
  const rest = path.split("/").map(segment).join("/");
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(query ?? {})) {
    if (value === null || value === undefined || value === "") continue;
    for (const item of Array.isArray(value) ? value : [value]) search.append(name, String(item));
  }
  const text = search.toString();
  return text ? `${rest}?${text}` : rest;
}

function json(payload: unknown): RequestInit {
  return { body: JSON.stringify(payload), headers: { "Content-Type": "application/json" } };
}

async function bodyOf<T>(call: Promise<{ data: unknown; status: number }>): Promise<T> {
  return (await call).data as T;
}

export const stewardGet = <T>(path: string, query?: Query) =>
  bodyOf<T>(stewardshipApiStewardGet(relayPath(path, query)));
export const stewardPost = <T>(path: string, payload: unknown) =>
  bodyOf<T>(stewardshipApiStewardPost(relayPath(path), json(payload)));
export const oversightGet = <T>(path: string, query?: Query) =>
  bodyOf<T>(oversightApiOversightGet(relayPath(path, query)));
export const oversightPost = <T>(path: string, payload?: unknown) =>
  bodyOf<T>(oversightApiOversightPost(relayPath(path), payload === undefined ? {} : json(payload)));
export const oversightDelete = <T>(path: string, query?: Query) =>
  bodyOf<T>(oversightApiOversightDelete(relayPath(path, query)));

// ---- the shapes the screens read (api/oversight-service.md, section 5; tokens.md 5.2)

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export type ApprovalKind = "all_walls_session" | "restriction_add" | "restriction_remove" | "erasure";

export interface Approval {
  approval_id: string;
  kind: ApprovalKind;
  status: "pending" | "approved" | "rejected" | "cancelled" | "expired" | "used";
  requested_by: string;
  requested_at: string;
  target: Record<string, unknown>;
  reason_code: string;
  decided_by: string | null;
  decided_at: string | null;
  valid_until: string | null;
  used_at: string | null;
}

export interface Execution {
  state: "not_needed" | "done" | "failed";
  code: string | null;
  restriction_id: string | null;
  audit_ref: string | null;
}

export interface Decision {
  approval: Approval;
  execution: Execution;
}

export interface Entity {
  class: string;
  id: string;
}

export interface Restriction {
  restriction_id: string;
  entities: Entity[];
  reason_code: string;
  added_at: string;
  removed_at: string | null;
}

export interface StewardFact {
  fact_id: string;
  statement: string;
  values: Record<string, string | null>;
}

export interface ConsoleAnswer {
  envelope: { facts: StewardFact[]; truncated: boolean };
  verified: boolean;
  all_walls: boolean;
  all_walls_basis: string | null;
  session_id: string;
  audit_ref: string;
  /** Operation "cypher" (branch 46): when the steward copy that answered was loaded; null for "sparql". */
  copy_loaded_at?: string | null;
}
