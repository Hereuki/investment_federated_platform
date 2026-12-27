// Refusals: one plain sentence and at most one action per code (web.md, section 6).
// The sentences, in English and French, are in i18n/messages/screens.ts (web.md 4.4); this file
// gives each code its action. A test fails if a code of portal.md (sections 6, 7.4, 7.7 and 8.4)
// has no entry here.

import { messages, type Messages } from "../i18n";
import type { Lang } from "../i18n/lang";

export type RefusalAction =
  | "choose_context" // "Choose another context" -> /contexts
  | "build_one" // "Build one (takes minutes)" -> the same question with build_if_missing true
  | "try_again" // "Try again" -> the same request once more, by hand
  | "ask_again" // "Ask again" -> the same question if still in memory, otherwise /ask
  | "new_question" // "New question" -> /ask
  | "sign_in_again" // "Sign in again" -> /api/v1/auth/login?fresh=1&next=<route>
  | "sign_in" // "Sign in" -> /signin?next=<route>
  | "reload_contexts"; // no button: the contexts are read again

export interface RefusalText {
  sentence: string;
  action: RefusalAction | null;
}

export type RefusalCode = keyof Messages["screens"]["refusals"]["sentences"];

/** The action of each code (web.md, section 6); the sentences are in i18n/messages/screens.ts. */
const ACTIONS: Readonly<Record<RefusalCode, RefusalAction | null>> = {
  not_entitled: "choose_context",
  policy_denied: null,
  no_agent_for_context: "choose_context",
  no_build_for_time_pair: "build_one",
  build_too_stale: null,
  build_unavailable: "try_again",
  build_failed: null,
  no_free_slot: null,
  queue_cap_reached: null,
  row_cap_exceeded: null,
  no_model_permitted: null,
  model_route_not_shown: "reload_contexts",
  live_db_unavailable: "try_again",
  build_not_ready: "ask_again",
  time_pair_not_allowed: null,
  too_many_turns: null,
  turn_not_answered: null,
  transcript_too_large: "new_question",
  live_needs_latest: null,
  conversation_pinned: "new_question",
  turn_in_progress: null,
  xregion_broker_unavailable: "try_again",
  xregion_remote_invalid: "ask_again",
  xregion_leg_unknown: "ask_again",
  aggregate_only: null,
  xregion_budget_exhausted: null,
  answer_not_recorded: "ask_again",
  run_interrupted: "ask_again",
  run_failed: "ask_again",
  model_refused: null,
  // Branch 39: the platform writes the whole sentence, with what the agent can answer (web.md,
  // section 6); refusalText shows the platform's message for this code, this one without it.
  no_approved_query: "new_question",
  oversight_session_required: null,
  oversight_service_unavailable: "try_again",
  cancelled: null,
  fresh_sign_in_required: "sign_in_again",
  validation_failed: null,
  not_found: null,
  audit_unavailable: "try_again",
  policy_unavailable: "try_again",
  session_state_unavailable: "try_again",
  identity_unavailable: "try_again",
  ask_service_unavailable: "try_again",
  portal_db_unavailable: "try_again",
  portal_unavailable: "try_again",

  // Codes of portal.md that web.md, section 6 gives no sentence. Added in the same style; listed
  // as a contract gap in TESTPLAN.md.
  unauthenticated: "sign_in",
  csrf_failed: null,
  method_not_allowed: null,
  payload_too_large: null,
  internal_error: null,
  not_implemented: null,
  turn_finished: null,
  // Never shown: the reader reconnects by itself (portal.md 8.4).
  stream_interrupted: null,
};

/** The table of one language: the sentence and the action of every code. */
export function refusalTable(lang: Lang = "en"): Readonly<Record<string, RefusalText>> {
  const sentences = messages(lang).screens.refusals.sentences;
  return Object.fromEntries(
    (Object.keys(ACTIONS) as RefusalCode[]).map((code) => [code, { sentence: sentences[code], action: ACTIONS[code] }]),
  );
}

const TABLES: Record<Lang, Readonly<Record<string, RefusalText>>> = { en: refusalTable("en"), fr: refusalTable("fr") };

/** The sentences of web.md, section 6, word for word (English). */
export const REFUSALS: Readonly<Record<string, RefusalText>> = TABLES.en;

/** The button of each action, in English; `actionLabel` gives it in a language. */
export const ACTION_LABELS: Record<Exclude<RefusalAction, "reload_contexts">, string> =
  messages("en").screens.refusals.actions;

export function actionLabel(action: Exclude<RefusalAction, "reload_contexts">, lang: Lang = "en"): string {
  return messages(lang).screens.refusals.actions[action];
}

/** Codes that are never drawn as a refusal panel. */
export const SILENT_CODES: ReadonlySet<string> = new Set(["stream_interrupted"]);

/**
 * The sentence and action for a code. Any other code ending in `_unavailable` gets the
 * sentence of `policy_unavailable`; any other code at all: its message, then "(code: <code>)".
 *
 * no_approved_query: the platform's message (in English) starts with the table's English sentence
 * and goes on with what the agent can answer. That rest is the platform's and is shown as sent,
 * after the table's sentence in the language in use.
 */
export function refusalText(code: string, message: string, lang: Lang = "en"): RefusalText {
  const table = TABLES[lang];
  const own = REFUSALS.no_approved_query.sentence;
  if (code === "no_approved_query" && message.trim().startsWith(own)) {
    const rest = message.trim().slice(own.length);
    return { sentence: `${table.no_approved_query.sentence}${rest}`, action: table.no_approved_query.action };
  }
  if (Object.hasOwn(table, code)) return table[code];
  if (code.endsWith("_unavailable")) return table.policy_unavailable;
  return { sentence: messages(lang).screens.refusals.unknown(message.trim(), code), action: null };
}

// ---------------------------------------------------------------------------------------------
// The title of a refusal notice (branch 38). The sentence above stays the platform's word for
// word; the title only says what kind of refusal it is.
// ---------------------------------------------------------------------------------------------

/** The titles in English; `refusalTitle` gives them in a language. */
export const REFUSAL_TITLES = messages("en").screens.refusals.titles;

const ACCESS = new Set([
  "not_entitled",
  "policy_denied",
  "no_agent_for_context",
  "oversight_session_required",
  "not_found",
  "aggregate_only",
  "no_model_permitted",
  "same_person",
  "forbidden",
]);
const VIEW = new Set([
  "no_build_for_time_pair",
  "build_too_stale",
  "build_failed",
  "build_not_ready",
  "row_cap_exceeded",
  "time_pair_not_allowed",
  "live_needs_latest",
]);
const BUSY = new Set(["no_free_slot", "queue_cap_reached", "too_many_turns", "turn_in_progress", "xregion_budget_exhausted"]);
const REQUEST = new Set([
  "validation_failed",
  "model_route_not_shown",
  "transcript_too_large",
  "conversation_pinned",
  "turn_not_answered",
  "method_not_allowed",
  "payload_too_large",
  "csrf_failed",
  "turn_finished",
]);
const STOPPED = new Set([
  "run_interrupted",
  "run_failed",
  "answer_not_recorded",
  "model_refused",
  "no_approved_query",
  "xregion_remote_invalid",
  "xregion_leg_unknown",
  "internal_error",
]);

export function refusalTitle(code: string, lang: Lang = "en"): string {
  const titles = messages(lang).screens.refusals.titles;
  if (code === "cancelled") return titles.cancelled;
  if (code === "fresh_sign_in_required" || code === "unauthenticated") return titles.signIn;
  if (ACCESS.has(code)) return titles.access;
  if (VIEW.has(code)) return titles.view;
  if (BUSY.has(code) || code.endsWith("_unavailable")) return titles.unavailable;
  if (REQUEST.has(code)) return titles.request;
  if (STOPPED.has(code)) return titles.stopped;
  return titles.other;
}
