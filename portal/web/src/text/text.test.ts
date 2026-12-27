// The fixed texts: the refusal table (web.md 6, W20, W21), the model route lines (section 7,
// WB1), the progress lines (5.4), dates and the time chip.
import { describe, expect, it } from "vitest";
import { formatDate, formatDateTime, formatDuration } from "../lib/dates";
import { modelRouteView } from "../lib/modelRoute";
import { timeInWords, timeProblem, timeRequest } from "../lib/timeChoice";
import { CONTEXTS, contextsWith } from "../test/fixtures";
import { actionLabel, REFUSALS, refusalTable, refusalText, refusalTitle } from "./refusals";
import { progressLine, routeChip, routeReason } from "./status";
import { outsideViewSentence, sourceLeftOutSentence, standingNotice, STANDING_NOTICE } from "./withheld";

// Every error code of docs/contracts/api/portal.md: section 6 (the portal's own), 7.4 (call 1,
// cancel, feedback), 7.7 (the relay) and 8.4 (the stream). Copied from the contract; a new
// code there must be added here and get a sentence in src/text/refusals.ts.
const PORTAL_CODES = [
  // 6
  "unauthenticated", "csrf_failed", "not_found", "method_not_allowed", "payload_too_large", "validation_failed",
  "internal_error", "not_implemented", "identity_unavailable", "ask_service_unavailable", "portal_db_unavailable",
  // 7.4
  "not_entitled", "policy_denied", "conversation_pinned", "turn_in_progress", "no_agent_for_context",
  "model_route_not_shown", "too_many_turns", "audit_unavailable", "turn_finished", "turn_not_answered",
  // 7.7
  "fresh_sign_in_required", "oversight_service_unavailable",
  // 8.4
  "no_build_for_time_pair", "build_too_stale", "build_unavailable", "build_failed", "no_free_slot",
  "queue_cap_reached", "row_cap_exceeded", "no_model_permitted", "build_not_ready", "time_pair_not_allowed",
  "live_needs_latest", "live_db_unavailable", "model_refused", "no_approved_query", "xregion_broker_unavailable",
  "xregion_budget_exhausted", "xregion_remote_invalid", "xregion_leg_unknown", "policy_unavailable",
  "session_state_unavailable", "run_failed", "transcript_too_large", "answer_not_recorded", "run_interrupted",
  "cancelled", "stream_interrupted",
];

describe("the refusal table", () => {
  it("has an entry for every code of portal.md sections 6, 7.4, 7.7 and 8.4", () => {
    const missing = PORTAL_CODES.filter((code) => !Object.hasOwn(REFUSALS, code));
    expect(missing).toEqual([]);
  });

  it("shows the platform's whole sentence for no_approved_query (branch 39), and its own part without it", () => {
    const whole =
      "This agent has no approved query for this kind of question, so nothing was looked up. It can answer: Issuers with their peers.";
    expect(refusalText("no_approved_query", whole)).toEqual({ sentence: whole, action: "new_question" });
    expect(refusalText("no_approved_query", "")).toEqual({
      sentence: "This agent has no approved query for this kind of question, so nothing was looked up.",
      action: "new_question",
    });
    expect(refusalText("no_approved_query", "Anything else.").sentence).not.toContain("Anything else");
  });

  it("uses the sentences and actions of web.md section 6", () => {
    expect(refusalText("not_entitled", "x")).toEqual({ sentence: "You are not entitled to work in this context.", action: "choose_context" });
    expect(refusalText("no_build_for_time_pair", "x")).toEqual({ sentence: "No view exists for that date.", action: "build_one" });
    expect(refusalText("no_model_permitted", "x").sentence).toBe(
      "No language model is permitted for this data in this cell, or the permitted one is not running.",
    );
    expect(refusalText("answer_not_recorded", "x")).toEqual({
      sentence: "The answer could not be recorded, so it is not shown. Ask again.",
      action: "ask_again",
    });
    expect(refusalText("live_db_unavailable", "x").action).toBe("try_again");
    expect(refusalText("build_too_stale", "x").action).toBeNull();
  });

  it("gives any other code ending in _unavailable the sentence of a part of the platform", () => {
    expect(refusalText("registry_unavailable", "Registry is down.").sentence).toBe(
      "A part of the platform cannot be reached. Nothing was done without its check.",
    );
  });

  it("shows the message and the code of a code it does not know (W21)", () => {
    expect(refusalText("something_new", "A new refusal.")).toEqual({ sentence: "A new refusal. (code: something_new)", action: null });
    expect(refusalText("toString", "Odd.").sentence).toBe("Odd. (code: toString)");
  });
});

describe("the model route line (section 7, WB1)", () => {
  const view = (route: "local" | "hosted" | "none", agent = "risk", engine: string | null = "llama") =>
    modelRouteView(contextsWith(route, engine).items[0], agent, "EU");

  it("local with llama: inside the EU cell; the turn carries [local]", () => {
    expect(view("local")).toEqual({
      line: "Your question will be answered by the local model, inside the EU cell. Nothing leaves the cell.",
      routes: ["local"],
      permitted: true,
    });
  });

  it("local with the stand-in", () => {
    expect(view("local", "risk", "stub").line).toBe(
      "Your question will be answered by the built-in stand-in model, inside the EU cell. No real language model is running.",
    );
    expect(view("local", "automatic", "stub").line).toContain("built-in stand-in model");
  });

  it("hosted: the turn carries [hosted]", () => {
    expect(view("hosted").routes).toEqual(["hosted"]);
    expect(view("hosted").line).toContain("sent to the hosted model, outside this cell");
  });

  it("automatic with both routes names both and carries both", () => {
    const ctx = { ...CONTEXTS.items[0], automatic_model_routes: ["local", "hosted"] };
    const v = modelRouteView(ctx, "automatic", "US");
    expect(v.routes).toEqual(["hosted", "local"]);
    expect(v.line).toBe(
      "Depending on the agent chosen, your question goes to the local model inside the US cell or to the hosted model outside it. Choose an agent to know before sending.",
    );
  });

  it("none: refused before sending (WB2)", () => {
    for (const agent of ["risk", "automatic"]) {
      expect(view("none", agent)).toEqual({
        line: "No language model is permitted for this data here. A question would be refused.",
        routes: [],
        permitted: false,
      });
    }
  });
});

describe("progress lines (5.4)", () => {
  it("has a line for each status code and ignores unknown ones", () => {
    expect(progressLine("checking_access", null)).toBe("Checking your access...");
    expect(progressLine("access_confirmed", { label: "Mandate M-EU-001 (EU)" })).toBe("Access confirmed for Mandate M-EU-001 (EU).");
    expect(progressLine("build_progress", { state: "testing" })).toBe("Building a view for that date: testing. This takes minutes.");
    expect(progressLine("build_progress", { state: "live" })).toBe("Building a view for that date: ready. This takes minutes.");
    expect(progressLine("reading_view", { built_at: "2026-12-21T08:40:58Z" })).toBe("Reading the view built on 21 Dec 2026 08:40 UTC.");
    expect(progressLine("calling_operation", { summary: "Factor exposures of one portfolio." })).toBe(
      "Looking up: Factor exposures of one portfolio.",
    );
    expect(progressLine("writing_answer", { route: "local" })).toBe("Writing the answer with the local model...");
    expect(progressLine("filing_answer", null)).toBe("Checking the evidence and recording the answer...");
    expect(progressLine("something_new", null)).toBeNull();
  });
});

describe("dates and the time chip", () => {
  it("writes D Mon YYYY and UTC times", () => {
    expect(formatDate("2026-12-18")).toBe("18 Dec 2026");
    expect(formatDate("2026-12-21T23:59:59Z")).toBe("21 Dec 2026");
    expect(formatDateTime("2026-12-21T08:40:58Z")).toBe("21 Dec 2026 08:40 UTC");
    expect(formatDuration(2073)).toBe("35 minutes");
    expect(formatDuration(7200)).toBe("2 hours");
    expect(formatDuration(604800)).toBe("7 days");
  });

  it("refuses a date in the future and true-as-of after as-known-on", () => {
    const today = "2026-12-23";
    expect(timeProblem({ mode: "latest" }, today)).toBeNull();
    expect(timeProblem({ mode: "fixed", asOf: "2026-06-30", knownOn: "2026-07-15" }, today)).toBeNull();
    expect(timeProblem({ mode: "fixed", asOf: "2026-12-24", knownOn: "2026-12-24" }, today)).toBe("A date cannot be in the future.");
    expect(timeProblem({ mode: "fixed", asOf: "2026-07-16", knownOn: "2026-07-15" }, today)).toContain("cannot be after");
    expect(timeProblem({ mode: "fixed", asOf: "", knownOn: "2026-07-15" }, today)).toBe("Enter both dates.");
  });

  it('sends "as known on" as the end of that day in UTC', () => {
    expect(timeRequest({ mode: "fixed", asOf: "2026-06-30", knownOn: "2026-07-15" })).toEqual({
      mode: "fixed",
      as_of: "2026-06-30",
      known_at: "2026-07-15T23:59:59Z",
    });
    expect(timeRequest({ mode: "latest" })).toEqual({ mode: "latest" });
    expect(timeInWords({ mode: "fixed", as_of: "2026-06-30", known_at: "2026-07-15T23:59:59Z" })).toBe(
      "True as of 30 Jun 2026, as known on 15 Jul 2026",
    );
  });
});

// Branch 56a: the same texts in French (web.md 4.4); English stays the default.
describe("the fixed texts in French (4.4)", () => {
  it("has a French sentence, different from the English one, for every code, with the same action", () => {
    const fr = refusalTable("fr");
    expect(Object.keys(fr).sort()).toEqual(Object.keys(REFUSALS).sort());
    for (const [code, english] of Object.entries(REFUSALS)) {
      expect(fr[code].action).toBe(english.action);
      expect(fr[code].sentence).toBeTruthy();
      expect(fr[code].sentence).not.toBe(english.sentence);
    }
  });

  it("gives the refusal sentence, title and action in French", () => {
    expect(refusalText("not_entitled", "x", "fr")).toEqual({
      sentence: "Vous n'êtes pas habilité à travailler dans ce contexte.",
      action: "choose_context",
    });
    expect(refusalText("registry_unavailable", "Registry is down.", "fr").sentence).toBe(
      "Une partie de la plateforme est injoignable. Rien n'a été fait sans sa vérification.",
    );
    expect(refusalText("something_new", "A new refusal.", "fr")).toEqual({
      sentence: "A new refusal. (code : something_new)",
      action: null,
    });
    expect(refusalTitle("policy_denied", "fr")).toBe("Non autorisé ici");
    expect(refusalTitle("policy_denied")).toBe("Not allowed here");
    expect(actionLabel("build_one", "fr")).toBe("En construire une (quelques minutes)");
    expect(actionLabel("build_one")).toBe("Build one (takes minutes)");
  });

  it("keeps the platform's list of what the agent can answer, after the French sentence (no_approved_query)", () => {
    const whole =
      "This agent has no approved query for this kind of question, so nothing was looked up. It can answer: Issuers with their peers.";
    expect(refusalText("no_approved_query", whole, "fr").sentence).toBe(
      "Cet agent n'a pas de requête approuvée pour ce type de question, rien n'a donc été recherché. It can answer: Issuers with their peers.",
    );
  });

  it("writes the model route line in French", () => {
    const local = modelRouteView(contextsWith("local").items[0], "risk", "EU", "fr");
    expect(local).toEqual({
      line: "Votre question recevra une réponse du modèle local, dans la cellule EU. Rien ne sort de la cellule.",
      routes: ["local"],
      permitted: true,
    });
    expect(modelRouteView(contextsWith("hosted").items[0], "risk", "EU", "fr").line).toContain("modèle hébergé");
    expect(modelRouteView(contextsWith("none").items[0], "risk", "EU", "fr").line).toBe(
      "Aucun modèle de langage n'est autorisé ici pour ces données. Une question serait refusée.",
    );
  });

  it("writes the progress lines and the route chip in French", () => {
    expect(progressLine("checking_access", null, "fr")).toBe("Vérification de vos accès...");
    expect(progressLine("build_progress", { state: "live" }, "fr")).toBe(
      "Construction d'une vue pour cette date : prête. Cela prend quelques minutes.",
    );
    expect(progressLine("reading_view", { built_at: "2026-12-21T08:40:58Z" }, "fr")).toBe(
      "Lecture de la vue construite le 21 déc. 2026 08:40 UTC.",
    );
    expect(progressLine("writing_answer", { route: "hosted" }, "fr")).toBe("Rédaction de la réponse avec le modèle hébergé...");
    expect(progressLine("something_new", null, "fr")).toBeNull();
    expect(routeChip("Risk agent", "chosen", "fr")).toBe("Risk agent - choisi par vous");
    expect(routeChip("Risk agent", "automatic")).toBe("Risk agent - chosen automatically");
    expect(routeReason("rule", "fr")).toBe("Une règle de routage l'a choisi.");
    expect(routeReason("other", "fr")).toBe("La plateforme l'a choisi.");
  });

  it("writes the Withheld sentences in French, with the count", () => {
    expect(outsideViewSentence(0, "fr")).toBe("Rien dans ce périmètre n'est hors de votre vue.");
    expect(outsideViewSentence(1, "fr")).toMatch(/^1 élément est hors de votre vue\. Il se trouve/);
    expect(outsideViewSentence(3, "fr")).toMatch(/^3 éléments sont hors de votre vue\. Ils se trouvent/);
    expect(outsideViewSentence(3)).toMatch(/^3 items are outside your view\. They sit/);
    expect(standingNotice("fr")).toContain("Les restrictions de cette cellule ont changé");
    expect(standingNotice()).toBe(STANDING_NOTICE);
    expect(sourceLeftOutSentence("internal.engagements", "fr")).toMatch(/^internal\.engagements ne fait pas partie de cette vue/);
  });

  it("writes the time chip and its problems in French", () => {
    const today = "2026-12-23";
    expect(timeProblem({ mode: "fixed", asOf: "", knownOn: "2026-07-15" }, today, "fr")).toBe("Saisissez les deux dates.");
    expect(timeProblem({ mode: "fixed", asOf: "2026-12-24", knownOn: "2026-12-24" }, today, "fr")).toBe(
      "Une date ne peut pas être dans le futur.",
    );
    expect(timeProblem({ mode: "fixed", asOf: "2026-07-16", knownOn: "2026-07-15" }, today, "fr")).toBe(
      "« Valable au » ne peut pas être postérieur à « Connu au ».",
    );
    expect(timeInWords({ mode: "fixed", as_of: "2026-06-30", known_at: "2026-07-15T23:59:59Z" }, "fr")).toBe(
      "Valable au 30 juin 2026, connu au 15 juil. 2026",
    );
    expect(timeInWords({ mode: "latest" }, "fr")).toBe("Le plus récent");
  });
});
