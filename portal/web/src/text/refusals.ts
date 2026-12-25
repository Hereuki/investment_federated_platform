// Refusals: one plain sentence and at most one action per code (web.md, section 6).
// This is the only file that holds these sentences. A test fails if a code of portal.md
// (sections 6, 7.4, 7.7 and 8.4) has no entry here.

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

export const ACTION_LABELS: Record<Exclude<RefusalAction, "reload_contexts">, string> = {
  choose_context: "Choose another context",
  build_one: "Build one (takes minutes)",
  try_again: "Try again",
  ask_again: "Ask again",
  new_question: "New question",
  sign_in_again: "Sign in again",
  sign_in: "Sign in",
};

const r = (sentence: string, action: RefusalAction | null = null): RefusalText => ({ sentence, action });

const BUILD_PLACES = r("All places for views on request are in use. Try again later.");
const NOT_CHECKED_TOTAL = r("The total from the other cell could not be checked, so it is not shown.", "ask_again");
const PLATFORM_PART = r("A part of the platform cannot be reached. Nothing was done without its check.", "try_again");
const PORTAL_TO_PLATFORM = r("The portal cannot reach the platform right now.", "try_again");

/** The sentences of web.md, section 6, word for word. */
export const REFUSALS: Readonly<Record<string, RefusalText>> = {
  not_entitled: r("You are not entitled to work in this context.", "choose_context"),
  policy_denied: r("Your role does not allow this agent to be used for this purpose here."),
  no_agent_for_context: r("No agent you may use has a view for this context.", "choose_context"),
  no_build_for_time_pair: r("No view exists for that date.", "build_one"),
  build_too_stale: r("The view is too old for this agent. It is rebuilt on the next refresh."),
  build_unavailable: r("The view cannot be read at the moment.", "try_again"),
  build_failed: r("The view for that date could not be built."),
  no_free_slot: BUILD_PLACES,
  queue_cap_reached: BUILD_PLACES,
  row_cap_exceeded: r("A view for that date would be larger than this installation allows."),
  no_model_permitted: r(
    "No language model is permitted for this data in this cell, or the permitted one is not running.",
  ),
  model_route_not_shown: r(
    "The model that would answer has changed since this screen was loaded. Check the line above the Send button and send again.",
    "reload_contexts",
  ),
  live_db_unavailable: r("The live price feed cannot be read right now.", "try_again"),
  build_not_ready: r("The view for that date is still being built. Ask again in a few minutes.", "ask_again"),
  time_pair_not_allowed: r("A view cannot be built for that pair of dates."),
  too_many_turns: r("You already have two questions being answered. Wait for one to finish."),
  turn_not_answered: r("Only an answered question can be rated."),
  transcript_too_large: r(
    "This question needs more data than the model can read at once. Ask a narrower question.",
    "new_question",
  ),
  live_needs_latest: r("Live values exist only for the latest view, not for an earlier date."),
  conversation_pinned: r(
    "A conversation keeps its context, agent and date. Start a new question to change them.",
    "new_question",
  ),
  turn_in_progress: r("The previous question in this conversation is still being answered."),
  xregion_broker_unavailable: r(
    "Totals from the other cell cannot be fetched right now. Ask again without them, or try later.",
    "try_again",
  ),
  xregion_remote_invalid: NOT_CHECKED_TOTAL,
  xregion_leg_unknown: NOT_CHECKED_TOTAL,
  aggregate_only: r("Only totals can be asked across cells."),
  xregion_budget_exhausted: r("You have reached today's limit of questions across regions."),
  answer_not_recorded: r("The answer could not be recorded, so it is not shown. Ask again.", "ask_again"),
  run_interrupted: r("The service restarted while answering. Ask again.", "ask_again"),
  run_failed: r("The answer could not be produced.", "ask_again"),
  model_refused: r("The language model declined to answer this question."),
  // Branch 39: the platform writes the whole sentence, with what the agent can answer (web.md,
  // section 6); refusalText shows the platform's message for this code, this one without it.
  no_approved_query: r(
    "This agent has no approved query for this kind of question, so nothing was looked up.",
    "new_question",
  ),
  oversight_session_required: r("This is for the compliance function only."),
  oversight_service_unavailable: r("The steward and oversight screens cannot be reached right now.", "try_again"),
  cancelled: r("You cancelled this question."),
  fresh_sign_in_required: r("This action needs a fresh sign-in.", "sign_in_again"),
  validation_failed: r("The request was not understood. Check what you entered."),
  not_found: r("This does not exist, or it is not yours."),
  audit_unavailable: r("The audit record cannot be written right now, so nothing was done.", "try_again"),
  policy_unavailable: PLATFORM_PART,
  session_state_unavailable: PLATFORM_PART,
  identity_unavailable: r("The sign-in service cannot be reached.", "try_again"),
  ask_service_unavailable: PORTAL_TO_PLATFORM,
  portal_db_unavailable: PORTAL_TO_PLATFORM,
  portal_unavailable: PORTAL_TO_PLATFORM,

  // Codes of portal.md that web.md, section 6 gives no sentence. Added here in the same
  // style; listed as a contract gap in TESTPLAN.md.
  unauthenticated: r("You are not signed in, or your session has ended. Sign in again.", "sign_in"),
  csrf_failed: r("The page's security check did not pass. Reload the page and try again."),
  method_not_allowed: r("The request was not understood. Check what you entered."),
  payload_too_large: r("The request is too large."),
  internal_error: r("Something went wrong in the portal."),
  not_implemented: r("This part of the portal is not available in this build."),
  turn_finished: r("This question has already finished, so it cannot be cancelled."),
  // Never shown: the reader reconnects by itself (portal.md 8.4).
  stream_interrupted: r("The connection was interrupted. Reconnecting."),
};

/** Codes that are never drawn as a refusal panel. */
export const SILENT_CODES: ReadonlySet<string> = new Set(["stream_interrupted"]);

/**
 * The sentence and action for a code. Any other code ending in `_unavailable` gets the
 * sentence of `policy_unavailable`; any other code at all: its message, then "(code: <code>)".
 */
export function refusalText(code: string, message: string): RefusalText {
  if (code === "no_approved_query" && message.trim().startsWith(REFUSALS.no_approved_query.sentence)) {
    return { sentence: message.trim(), action: REFUSALS.no_approved_query.action };
  }
  if (Object.hasOwn(REFUSALS, code)) return REFUSALS[code];
  if (code.endsWith("_unavailable")) return PLATFORM_PART;
  const text = message.trim() ? `${message.trim()} (code: ${code})` : `(code: ${code})`;
  return { sentence: text, action: null };
}

// ---------------------------------------------------------------------------------------------
// The title of a refusal notice (branch 38). The sentence above stays the platform's word for
// word; the title only says what kind of refusal it is.
// ---------------------------------------------------------------------------------------------

export const REFUSAL_TITLES = {
  access: "Not allowed here",
  unavailable: "Not available right now",
  view: "No view for this",
  request: "Check the question",
  stopped: "No answer this time",
  cancelled: "You stopped this question",
  signIn: "Sign-in needed",
  other: "This could not be done",
} as const;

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

export function refusalTitle(code: string): string {
  if (code === "cancelled") return REFUSAL_TITLES.cancelled;
  if (code === "fresh_sign_in_required" || code === "unauthenticated") return REFUSAL_TITLES.signIn;
  if (ACCESS.has(code)) return REFUSAL_TITLES.access;
  if (VIEW.has(code)) return REFUSAL_TITLES.view;
  if (BUSY.has(code) || code.endsWith("_unavailable")) return REFUSAL_TITLES.unavailable;
  if (REQUEST.has(code)) return REFUSAL_TITLES.request;
  if (STOPPED.has(code)) return REFUSAL_TITLES.stopped;
  return REFUSAL_TITLES.other;
}
