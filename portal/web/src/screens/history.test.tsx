// Branch 32 (feat/portal-history-and-reopen): History and Library (web.md 5.6, W7), feedback and
// the pin under an answer (5.4, W6, WEB-19), the follow-up box (5.4, W5), reopening an answer from
// History (WEB-16 at L1), the refusals of WEB-15 and the Help screen (5.7, WEB-22), all against a
// mocked portal.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { browserStorage, FakeEventSource, created, fail, mockApi, ok, renderApp } from "../test/fakes";
import {
  ANSWER_TEXT,
  CONTEXTS,
  CONVERSATION_ID,
  conversation,
  ME_EU,
  QUESTION,
  STREAM,
  SUGGESTIONS,
  TURN_CREATED,
  TURN_ID,
  turnRead,
} from "../test/fixtures";
import { REASONS, THANKS, THANKS_INCIDENT } from "../answer/TurnActions";
import { RESTRICTED_SINCE } from "../answer/TurnView";
import { FOLLOW_UP_BUSY } from "./FollowUp";
import { HISTORY_EMPTY_ARCHIVED } from "./History";
import { LIBRARY_EMPTY } from "./Library";

const BASE = {
  "GET /api/v1/me": ok(ME_EU),
  "GET /api/v1/contexts": ok(CONTEXTS),
  "GET /api/v1/contexts/eu-m001/suggestions": ok(SUGGESTIONS),
};
const CONV = `GET /api/v1/conversations/${CONVERSATION_ID}`;
const TURN = `GET /api/v1/turns/${TURN_ID}`;
const OTHER_CONVERSATION = "cnv_00000000000000000000000000000003";
const TITLE = TURN_CREATED.title;

const SUMMARY = {
  conversation_id: CONVERSATION_ID,
  title: TITLE,
  context_id: "eu-m001",
  agent: "risk",
  time: { mode: "latest" },
  turn_count: 2,
  created_at: "2026-12-21T09:14:40Z",
  last_turn_at: "2026-12-21T09:31:12Z",
  archived: false,
};
const PUBLIC_SUMMARY = {
  ...SUMMARY,
  conversation_id: OTHER_CONVERSATION,
  title: "Research agent - Public (EU) - 20 Dec 2026",
  context_id: "eu-public",
  agent: "research",
  turn_count: 1,
  last_turn_at: "2026-12-20T10:00:00Z",
};
const list = (...items: unknown[]) => ok({ items, next_cursor: null });

// ---------------------------------------------------------------------------------------

describe("History (5.6, W7)", () => {
  it("lists the conversations grouped by context, newest first: title, date of the last turn, number of turns", async () => {
    const { calls } = mockApi({ ...BASE, "GET /api/v1/conversations?archived=false": list(SUMMARY, PUBLIC_SUMMARY) });
    renderApp("/history");
    const link = await screen.findByRole("link", { name: TITLE });
    expect(link.getAttribute("href")).toBe(`/c/${CONVERSATION_ID}`);
    const page = document.querySelector("section.history") as HTMLElement;
    const groups = within(page).getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(groups).toEqual(["Mandate M-EU-001 (EU)", "Public (EU)"]);
    const first = within(screen.getByRole("region", { name: "Mandate M-EU-001 (EU)" }));
    expect(first.getByText("last question 21 Dec 2026")).toBeTruthy();
    expect(first.getByText("2 questions")).toBeTruthy();
    expect(screen.getByText("1 question")).toBeTruthy();
    // the index is the portal's own: no call reads a turn's content for the list
    expect(calls.some((c) => c.url.startsWith("/api/v1/turns"))).toBe(false);
    expect(browserStorage()).toEqual({ local: 0, session: 0 });
  });

  it("filters by context and shows archived conversations on request", async () => {
    const { calls } = mockApi({
      ...BASE,
      "GET /api/v1/conversations?archived=false": list(SUMMARY, PUBLIC_SUMMARY),
      "GET /api/v1/conversations?archived=false&context_id=eu-public": list(PUBLIC_SUMMARY),
      "GET /api/v1/conversations?archived=true&context_id=eu-public": list(),
    });
    renderApp("/history");
    await screen.findByRole("link", { name: TITLE });
    fireEvent.change(screen.getByRole("combobox", { name: /Context/ }), { target: { value: "eu-public" } });
    expect(await screen.findByRole("link", { name: PUBLIC_SUMMARY.title })).toBeTruthy();
    expect(screen.queryByRole("link", { name: TITLE })).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: "Show archived" }));
    expect(await screen.findByText(HISTORY_EMPTY_ARCHIVED)).toBeTruthy();
    expect(calls.map((c) => c.url)).toContain("/api/v1/conversations?archived=true&context_id=eu-public");
  });

  it('"Archive" and "Restore" call PATCH with the CSRF header and read the list again', async () => {
    document.cookie = "ifp_eu_csrf=h1; path=/";
    const { calls } = mockApi({
      ...BASE,
      "GET /api/v1/conversations?archived=false": (_c, n) => (n === 1 ? list(SUMMARY) : list()),
      [`PATCH /api/v1/conversations/${CONVERSATION_ID}`]: ok({ ...SUMMARY, archived: true }),
      "GET /api/v1/conversations?archived=true": list({ ...SUMMARY, archived: true }),
    });
    renderApp("/history");
    await screen.findByRole("link", { name: TITLE });
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: TITLE })).toBeNull());
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.body).toEqual({ archived: true });
    expect(patch?.headers.get("X-CSRFToken")).toBe("h1");
    fireEvent.click(screen.getByRole("checkbox", { name: "Show archived" }));
    expect(await screen.findByRole("button", { name: "Restore" })).toBeTruthy();
  });

  it("opens a conversation and reopens its answer with the platform's fresh check (WEB-16 first half)", async () => {
    FakeEventSource.install();
    const { calls } = mockApi({
      ...BASE,
      "GET /api/v1/conversations?archived=false": list(SUMMARY),
      [CONV]: ok(conversation("answered")),
      [TURN]: ok(turnRead()),
    });
    renderApp("/history");
    fireEvent.click(await screen.findByRole("link", { name: TITLE }));
    expect(await screen.findByText("Evidence verified")).toBeTruthy();
    expect(document.body.textContent).toContain(ANSWER_TEXT.slice(0, 40));
    expect(calls.some((c) => c.url === `/api/v1/turns/${TURN_ID}`)).toBe(true);
  });

  it("after a restriction the reopened answer shows only the notice (WEB-16 second half, at L1)", async () => {
    mockApi({
      ...BASE,
      "GET /api/v1/conversations?archived=false": list(SUMMARY),
      [CONV]: ok(conversation("answered")),
      [TURN]: ok(turnRead({ content_state: "restricted_since", answer: null, evidence: [], receipt: null })),
    });
    renderApp("/history");
    fireEvent.click(await screen.findByRole("link", { name: TITLE }));
    expect(await screen.findByText(RESTRICTED_SINCE)).toBeTruthy();
    expect(screen.getByText(QUESTION)).toBeTruthy();
    expect(document.body.textContent).not.toContain("Value at 0.42");
    // nothing to rate or pin when the answer is not shown
    expect(screen.queryByRole("button", { name: "Helpful" })).toBeNull();
  });

  it("still lists titles when the platform is down; the content does not open", async () => {
    mockApi({
      ...BASE,
      "GET /api/v1/conversations?archived=false": list(SUMMARY),
      [CONV]: ok(conversation("answered")),
      [TURN]: fail(503, "ask_service_unavailable"),
    });
    renderApp("/history");
    fireEvent.click(await screen.findByRole("link", { name: TITLE }));
    expect(await screen.findByText("The portal cannot reach the platform right now.")).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------------------

describe("Library (5.6, W7)", () => {
  const PIN = {
    turn_id: TURN_ID,
    conversation_id: CONVERSATION_ID,
    title: TITLE,
    context_id: "eu-m001",
    agent: "risk",
    pinned_at: "2026-12-21T09:22:00Z",
  };

  it("lists the pins with title, context and date; a pin opens the conversation at that turn", async () => {
    mockApi({ ...BASE, "GET /api/v1/library/pins": list(PIN) });
    renderApp("/library");
    const link = await screen.findByRole("link", { name: TITLE });
    expect(link.getAttribute("href")).toBe(`/c/${CONVERSATION_ID}?turn=${TURN_ID}`);
    const item = within(document.querySelector(".library-item") as HTMLElement);
    expect(item.getByText("Mandate M-EU-001 (EU)")).toBeTruthy();
    expect(item.getByText("pinned 21 Dec 2026")).toBeTruthy();
    // no saved questions, no shared links
    expect(screen.queryByText(/share/i)).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it('"Unpin" calls DELETE with the CSRF header and the list is read again', async () => {
    document.cookie = "ifp_eu_csrf=l1; path=/";
    const { calls } = mockApi({
      ...BASE,
      "GET /api/v1/library/pins": (_c, n) => (n === 1 ? list(PIN) : list()),
      [`DELETE /api/v1/library/pins/${TURN_ID}`]: ok({ turn_id: TURN_ID, pinned: false, pinned_at: null }),
    });
    renderApp("/library");
    fireEvent.click(await screen.findByRole("button", { name: "Unpin" }));
    expect(await screen.findByText(LIBRARY_EMPTY)).toBeTruthy();
    expect(calls.find((c) => c.method === "DELETE")?.headers.get("X-CSRFToken")).toBe("l1");
  });

  it("opening a pinned older turn draws it open, not folded", async () => {
    const second = "trn_00000000000000000000000000000002";
    const detail = conversation("answered");
    detail.turns = [...detail.turns, { ...detail.turns[0], turn_id: second, seq: 2 }];
    mockApi({
      ...BASE,
      [CONV]: ok(detail),
      [TURN]: ok(turnRead()),
      [`GET /api/v1/turns/${second}`]: ok(turnRead({ turn_id: second, seq: 2 })),
    });
    renderApp(`/c/${CONVERSATION_ID}?turn=${TURN_ID}`);
    await waitFor(() => expect(screen.getAllByText("Evidence verified")).toHaveLength(2));
    expect(screen.queryByRole("button", { name: /Question 1 -/ })).toBeNull();
  });
});

// ---------------------------------------------------------------------------------------

async function openAnswered(extra: Parameters<typeof mockApi>[0] = {}, read = turnRead()) {
  const api = mockApi({ ...BASE, [CONV]: ok(conversation("answered")), [TURN]: ok(read), ...extra });
  renderApp(`/c/${CONVERSATION_ID}`);
  await screen.findByText("Evidence verified");
  return api;
}

describe("feedback under an answer (5.4, W6, WEB-19)", () => {
  beforeEach(() => FakeEventSource.install());

  it('"Helpful" sends rating 1 and category helpful with the CSRF header', async () => {
    document.cookie = "ifp_eu_csrf=f1; path=/";
    const { calls } = await openAnswered({
      [`PUT /api/v1/turns/${TURN_ID}/feedback`]: ok({ turn_id: TURN_ID, rating: 1, category: "helpful", created_at: "x" }),
    });
    fireEvent.click(screen.getByRole("button", { name: "Helpful" }));
    expect(await screen.findByText(THANKS)).toBeTruthy();
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.url).toBe(`/api/v1/turns/${TURN_ID}/feedback`);
    expect(put?.body).toEqual({ rating: 1, category: "helpful" });
    expect(put?.headers.get("X-CSRFToken")).toBe("f1");
  });

  it('"Not helpful" asks for one of four reasons and has no text field (W6: "Out of date")', async () => {
    const { calls } = await openAnswered({
      [`PUT /api/v1/turns/${TURN_ID}/feedback`]: ok({ turn_id: TURN_ID, rating: -1, category: "stale", created_at: "x" }),
    });
    const group = screen.getByRole("group", { name: "Feedback" });
    fireEvent.click(within(group).getByRole("button", { name: "Not helpful" }));
    const reasons = within(group).getAllByRole("button").map((b) => b.textContent);
    expect(reasons).toEqual(["Helpful", "Not helpful", ...REASONS.map((r) => r.label)]);
    expect(within(group).queryByRole("textbox")).toBeNull();
    expect(group.querySelector("textarea, input")).toBeNull();
    fireEvent.click(within(group).getByRole("button", { name: "Out of date" }));
    expect(await screen.findByText(THANKS)).toBeTruthy();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ rating: -1, category: "stale" });
  });

  it('"I should not be able to see this" says that compliance has been told', async () => {
    const { calls } = await openAnswered({
      [`PUT /api/v1/turns/${TURN_ID}/feedback`]: ok({ turn_id: TURN_ID, rating: -1, category: "should_not_see", created_at: "x" }),
    });
    fireEvent.click(screen.getByRole("button", { name: "Not helpful" }));
    fireEvent.click(screen.getByRole("button", { name: "I should not be able to see this" }));
    expect(await screen.findByText(THANKS_INCIDENT)).toBeTruthy();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ rating: -1, category: "should_not_see" });
  });

  it("a feedback given before is shown as given; a refusal is the panel", async () => {
    await openAnswered({}, { ...turnRead(), feedback: { rating: -1, category: "should_not_see", created_at: "x" } });
    expect(screen.getByText(THANKS_INCIDENT)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Helpful" })).toBeNull();
  });

  it("turn_not_answered is shown with its sentence", async () => {
    await openAnswered({ [`PUT /api/v1/turns/${TURN_ID}/feedback`]: fail(409, "turn_not_answered") });
    fireEvent.click(screen.getByRole("button", { name: "Helpful" }));
    expect(await screen.findByText("Only an answered question can be rated.")).toBeTruthy();
  });
});

describe("pin under an answer (5.4, W7)", () => {
  beforeEach(() => FakeEventSource.install());

  it('"Pin" calls PUT, then "Unpin" calls DELETE', async () => {
    const { calls } = await openAnswered({
      [`PUT /api/v1/library/pins/${TURN_ID}`]: ok({ turn_id: TURN_ID, pinned: true, pinned_at: "2026-12-21T09:22:00Z" }),
      [`DELETE /api/v1/library/pins/${TURN_ID}`]: ok({ turn_id: TURN_ID, pinned: false, pinned_at: null }),
    });
    fireEvent.click(screen.getByRole("button", { name: "Pin" }));
    fireEvent.click(await screen.findByRole("button", { name: "Unpin" }));
    expect(await screen.findByRole("button", { name: "Pin" })).toBeTruthy();
    expect(calls.filter((c) => c.url.startsWith("/api/v1/library")).map((c) => c.method)).toEqual(["PUT", "DELETE"]);
  });

  it("an answer pinned before shows Unpin", async () => {
    await openAnswered({}, { ...turnRead(), pinned: true });
    expect(screen.getByRole("button", { name: "Unpin" })).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------------------

describe("the follow-up box (5.4, W5)", () => {
  beforeEach(() => FakeEventSource.install());

  it("sends the conversation's id, agent and time pair, with the model route line above it", async () => {
    const followId = "trn_00000000000000000000000000000002";
    const follow = { ...TURN_CREATED, turn_id: followId, seq: 2, events_url: `/api/v1/turns/${followId}/events` };
    const detail = conversation("answered");
    const { calls } = await openAnswered({
      "POST /api/v1/turns": created(follow),
      [CONV]: (_c, n) =>
        ok(n === 1 ? detail : { ...detail, turns: [...detail.turns, { ...detail.turns[0], turn_id: follow.turn_id, seq: 2, status: "running" }] }),
    });
    const form = screen.getByRole("form", { name: "Follow-up question" });
    expect(within(form).getByText(/answered by the local model, inside the EU cell/)).toBeTruthy();
    // no agent chip, no time chip: a conversation keeps them
    expect(within(form).queryByRole("combobox")).toBeNull();
    const box = within(form).getByRole("textbox", { name: "Ask a follow-up question" });
    fireEvent.change(box, { target: { value: "And which moved least?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/v1/turns")).toBe(true));
    const post = calls.find((c) => c.method === "POST" && c.url === "/api/v1/turns");
    expect(post?.body).toEqual({
      question: "And which moved least?",
      context_id: "eu-m001",
      conversation_id: CONVERSATION_ID,
      agent: "risk",
      time: { mode: "latest" },
      shown_model_routes: ["local"],
      build_if_missing: false,
      cross_region: null,
    });
    // the conversation is read again and the new turn is followed
    await waitFor(() => expect(FakeEventSource.all.length).toBe(1));
    expect(FakeEventSource.last().url).toBe(`/api/v1/turns/${follow.turn_id}/events`);
  });

  it("a conversation of an earlier date sends its own time pair", async () => {
    const fixed = { mode: "fixed", as_of: "2026-06-30", known_at: "2026-07-15T23:59:59Z" };
    const { calls } = await openAnswered({
      [CONV]: ok({ ...conversation("answered"), time: fixed }),
      "POST /api/v1/turns": fail(409, "conversation_pinned"),
    });
    const box = screen.getByRole("textbox", { name: "Ask a follow-up question" });
    fireEvent.change(box, { target: { value: "And before?" } });
    fireEvent.click(within(screen.getByRole("form", { name: "Follow-up question" })).getByRole("button", { name: "Send" }));
    expect(
      await screen.findByText("A conversation keeps its context, agent and date. Start a new question to change them."),
    ).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ time: fixed, conversation_id: CONVERSATION_ID });
    expect((screen.getByRole("textbox", { name: "Ask a follow-up question" }) as HTMLTextAreaElement).value).toBe("And before?");
  });

  it("is disabled while a turn runs, and opens when its stream reaches done", async () => {
    const { calls } = mockApi({
      ...BASE,
      [CONV]: (_c, n) => ok(conversation(n === 1 ? "running" : "answered")),
      [TURN]: ok(turnRead()),
    });
    renderApp(`/c/${CONVERSATION_ID}`);
    await screen.findByRole("heading", { name: TITLE });
    expect(screen.getByText(FOLLOW_UP_BUSY)).toBeTruthy();
    const box = screen.getByRole("textbox", { name: "Ask a follow-up question" }) as HTMLTextAreaElement;
    expect(box.disabled).toBe(true);
    await waitFor(() => expect(FakeEventSource.all.length).toBe(1));
    act(() => FakeEventSource.last().emitAll(STREAM));
    await waitFor(() => expect(screen.queryByText(FOLLOW_UP_BUSY)).toBeNull());
    expect((screen.getByRole("textbox", { name: "Ask a follow-up question" }) as HTMLTextAreaElement).disabled).toBe(false);
    expect(calls.filter((c) => c.url === `/api/v1/conversations/${CONVERSATION_ID}`).length).toBeGreaterThan(1);
  });

  it("with no model permitted for the conversation's agent: the line says so and Send stays disabled", async () => {
    const none = {
      items: [{ ...CONTEXTS.items[0], agents: [{ ...CONTEXTS.items[0].agents[0], model_route: { route: "none", engine: null, rule: "x", hosted_configured: false } }], automatic_model_routes: [] }],
      next_cursor: null,
    };
    const { calls } = await openAnswered({ "GET /api/v1/contexts": ok(none) });
    const form = screen.getByRole("form", { name: "Follow-up question" });
    fireEvent.change(within(form).getByRole("textbox"), { target: { value: "And?" } });
    expect(within(form).getByText("No language model is permitted for this data here. A question would be refused.")).toBeTruthy();
    expect((within(form).getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });
});

// ---------------------------------------------------------------------------------------

describe("the refusals of WEB-15 (one plain sentence each, never an empty answer)", () => {
  beforeEach(() => FakeEventSource.install());

  const cases: [string, string][] = [
    ["not_entitled", "You are not entitled to work in this context."],
    ["build_too_stale", "The view is too old for this agent. It is rebuilt on the next refresh."],
    ["no_model_permitted", "No language model is permitted for this data in this cell, or the permitted one is not running."],
    ["live_db_unavailable", "The live price feed cannot be read right now."],
    ["answer_not_recorded", "The answer could not be recorded, so it is not shown. Ask again."],
  ];

  for (const [code, sentence] of cases) {
    it(`${code}: as an error event in place of the answer`, async () => {
      mockApi({ ...BASE, [CONV]: ok(conversation("running")) });
      renderApp(`/c/${CONVERSATION_ID}`);
      await waitFor(() => expect(FakeEventSource.all.length).toBe(1));
      act(() =>
        FakeEventSource.last().emitAll([
          { seq: 1, kind: "status", data: { turn_id: TURN_ID, seq: 1, at: "x", code: "checking_access", detail: null } },
          { seq: 2, kind: "error", data: { turn_id: TURN_ID, seq: 2, at: "x", code, message: "m", audit_ref: "evt_15", fatal: true, can_build: false } },
          { seq: 3, kind: "done", data: { turn_id: TURN_ID, seq: 3, at: "x", status: "refused", receipt_ref: null, evidence_state: null } },
        ]),
      );
      expect(await screen.findByText(sentence)).toBeTruthy();
      expect(screen.getByText("evt_15")).toBeTruthy();
      expect(screen.queryByText("Evidence verified")).toBeNull();
    });
  }

  it("not_entitled for a forced context id: as an HTTP error on the Ask screen", async () => {
    mockApi({ ...BASE, "POST /api/v1/turns": fail(403, "not_entitled", "m", "evt_16") });
    renderApp("/ask");
    fireEvent.change(await screen.findByRole("textbox", { name: "Your question" }), { target: { value: QUESTION } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("You are not entitled to work in this context.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Choose another context" })).toBeTruthy();
  });
});

// ---------------------------------------------------------------------------------------

describe("Help (5.7, WEB-22)", () => {
  it("explains as-of and known-at, verified, withheld, live, which model answered, and today's walls in an earlier view", async () => {
    const { calls } = mockApi({ "GET /api/v1/me": ok(ME_EU) });
    renderApp("/help");
    expect(await screen.findByRole("heading", { name: "How to read an answer" })).toBeTruthy();
    const text = document.body.textContent ?? "";
    for (const part of [
      "True as of",
      "As known on",
      "Verified",
      "Withheld",
      "Live",
      "Which model answered, and where",
      "Walls and restrictions in a view of an earlier date are today's.",
    ]) {
      expect(text).toContain(part);
    }
    // a fixed page: no call of its own (the frame reads me and the contexts)
    expect(calls.every((c) => c.url === "/api/v1/me" || c.url === "/api/v1/contexts")).toBe(true);
  });
});
