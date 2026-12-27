// The progress line of a running turn, one per `status` code (web.md 5.4). Unknown codes
// give null and are ignored. The words, in English and French, are in i18n/messages/screens.ts
// (web.md 4.4); every function takes the language, English by default.

import { messages } from "../i18n";
import type { Lang } from "../i18n/lang";
import { formatDateTime } from "../lib/dates";

const BUILD_STATES: Record<string, "queued" | "building" | "testing" | "ready"> = {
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

export function progressLine(code: unknown, detail: unknown, lang: Lang = "en"): string | null {
  const words = messages(lang).screens.status;
  switch (code) {
    case "checking_access":
      return words.checkingAccess;
    case "access_confirmed":
      return words.accessConfirmed(field(detail, "label"));
    case "build_requested":
      return words.building(words.buildStates.queued);
    case "build_progress":
      return words.building(words.buildStates[BUILD_STATES[field(detail, "state") ?? ""] ?? "building"]);
    case "reading_view":
      return words.readingView(formatDateTime(field(detail, "built_at"), lang));
    case "calling_operation":
      return words.lookingUp(field(detail, "summary") ?? field(detail, "operation"));
    case "writing_answer":
      return words.writingAnswer(field(detail, "route") === "hosted");
    case "filing_answer":
      return words.filingAnswer;
    default:
      return null;
  }
}

/** The agent chip after routing: "Risk agent - chosen automatically" (web.md 5.4). */
export function routeChip(displayName: string, routed: unknown, lang: Lang = "en"): string {
  return messages(lang).screens.status.routeChip(displayName, routed === "chosen");
}

/** The one-line reason of the `route` event's reason_code. */
export function routeReason(reasonCode: unknown, lang: Lang = "en"): string {
  const reasons = messages(lang).screens.status.routeReasons;
  switch (reasonCode) {
    case "role_default":
    case "similarity":
    case "rule":
    case "chosen":
      return reasons[reasonCode];
    default:
      return reasons.other;
  }
}
