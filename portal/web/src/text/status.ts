// The progress line of a running turn, one per `status` code (web.md 5.4). Unknown codes
// give null and are ignored.

import { formatDateTime } from "../lib/dates";

const BUILD_STATES: Record<string, string> = {
  queued: "queued",
  building: "building",
  testing: "testing",
  live: "ready",
  ready: "ready",
};

function field(detail: unknown, name: string): string | null {
  if (detail === null || typeof detail !== "object") return null;
  const v = (detail as Record<string, unknown>)[name];
  return typeof v === "string" ? v : null;
}

export function progressLine(code: unknown, detail: unknown): string | null {
  switch (code) {
    case "checking_access":
      return "Checking your access...";
    case "access_confirmed":
      return `Access confirmed for ${field(detail, "label") ?? "this context"}.`;
    case "build_requested":
      return "Building a view for that date: queued. This takes minutes.";
    case "build_progress": {
      const state = BUILD_STATES[field(detail, "state") ?? ""] ?? "building";
      return `Building a view for that date: ${state}. This takes minutes.`;
    }
    case "reading_view":
      return `Reading the view built on ${formatDateTime(field(detail, "built_at"))}.`;
    case "calling_operation":
      return `Looking up: ${field(detail, "summary") ?? field(detail, "operation") ?? "an approved operation"}`;
    case "writing_answer":
      return `Writing the answer with the ${field(detail, "route") === "hosted" ? "hosted" : "local"} model...`;
    case "filing_answer":
      return "Checking the evidence and recording the answer...";
    default:
      return null;
  }
}

/** The agent chip after routing: "Risk agent - chosen automatically" (web.md 5.4). */
export function routeChip(displayName: string, routed: unknown): string {
  return `${displayName} - ${routed === "chosen" ? "chosen by you" : "chosen automatically"}`;
}

/** The one-line reason of the `route` event's reason_code. */
export function routeReason(reasonCode: unknown): string {
  switch (reasonCode) {
    case "role_default":
      return "It is the usual agent for your role in this context.";
    case "similarity":
      return "It is the closest match to your question.";
    case "rule":
      return "A routing rule chose it.";
    case "chosen":
      return "You chose it.";
    default:
      return "The platform chose it.";
  }
}
