// The one place that names where the API is (docs/contracts/api/web.md, section 3).
// A relative path: the API is always on the page's own origin. Never an address, never
// a port, never a cell: the same files serve the EU and the US cell.

export const API_BASE = "/api/v1";

/** A path of this site: starts with one "/", not "//" or "/\", and has no scheme. */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) {
    return "/";
  }
  return next;
}

/** The sign-in address (portal.md, 7.2). A plain page load, never a fetch. */
export function signInUrl(next: string, fresh = false, lang?: "en" | "fr"): string {
  const query = new URLSearchParams();
  if (fresh) query.set("fresh", "1");
  query.set("next", safeNext(next));
  // The language of Keycloak's sign-in page (web.md 5.1, portal.md 5.2: sent on as ui_locales).
  if (lang) query.set("lang", lang);
  return `${API_BASE}/auth/login?${query.toString()}`;
}

/** The event stream of a turn (portal.md, section 8). */
export function turnEventsUrl(turnId: string): string {
  return `${API_BASE}/turns/${encodeURIComponent(turnId)}/events`;
}

/**
 * The event stream address the portal returned. Taken only if it is a path of this
 * site's API; otherwise the address is built from the turn id.
 */
export function trustedEventsUrl(eventsUrl: string | undefined, turnId: string): string {
  if (eventsUrl && eventsUrl.startsWith(`${API_BASE}/`) && !eventsUrl.includes("//")) {
    return eventsUrl;
  }
  return turnEventsUrl(turnId);
}
