// Answer (web.md 5.4): a running turn shows progress lines only and draws the answer when
// `done` arrives (fix A3, WEB-10 at L1); W8, W9, refusals as events (W20), stored turns by
// content_state (W27), "change" on the agent chip.
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { browserStorage, created, FakeEventSource, mockApi, ok, fail, renderApp } from "../test/fakes";
import {
  ANSWER_TEXT,
  AUDIT_REF,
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

const CONV = `GET /api/v1/conversations/${CONVERSATION_ID}`;
const TURN = `GET /api/v1/turns/${TURN_ID}`;
const BASE = {
  "GET /api/v1/me": ok(ME_EU),
  "GET /api/v1/contexts": ok(CONTEXTS),
  "GET /api/v1/contexts/eu-m001/suggestions": ok(SUGGESTIONS),
};

async function openRunning(extra: Record<string, Parameters<typeof mockApi>[0][string]> = {}) {
  const api = mockApi({ ...BASE, [CONV]: ok(conversation("running")), ...extra });
  renderApp(`/c/${CONVERSATION_ID}`);
  await screen.findByRole("heading", { name: TURN_CREATED.title });
  await waitFor(() => expect(FakeEventSource.all.length).toBeGreaterThan(0));
  return { ...api, source: FakeEventSource.last() };
}

const emit = (source: FakeEventSource, events: typeof STREAM) => act(() => source.emitAll(events));

describe("a running turn", () => {
  beforeEach(() => FakeEventSource.install());

  it("shows progress lines, and no answer text before the receipt exists (WEB-10 at L1, fix A3)", async () => {
    const { source } = await openRunning();
    expect(source.url).toBe(`/api/v1/turns/${TURN_ID}/events`);
    emit(source, STREAM.slice(0, 1));
    expect(screen.getByText("Checking your access...")).toBeTruthy();
    emit(source, STREAM.slice(1, 3));
    expect(screen.getByText("Risk agent - chosen automatically")).toBeTruthy();
    expect(screen.getByText("Access confirmed for Mandate M-EU-001 (EU).")).toBeTruthy();
    expect(screen.queryByText("Checking your access...")).toBeNull();
    emit(source, STREAM.slice(3, 7));
    expect(screen.getByText("Checking the evidence and recording the answer...")).toBeTruthy();
    // evidence, text, citation, withheld and receipt have arrived; done has not
    emit(source, STREAM.slice(7, 12));
    expect(document.body.textContent).not.toContain("Value at 0.42");
    expect(screen.queryByText("Evidence verified")).toBeNull();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeTruthy();
    emit(source, STREAM.slice(12));
    expect(screen.getByText("Evidence verified")).toBeTruthy();
    expect(document.body.textContent).toContain("The largest factor exposure of the M-EU-001 portfolio is Value at 0.42");
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    expect(source.closed).toBe(true);
    fireEvent.click(screen.getByRole("tab", { name: "Receipt" }));
    expect(document.body.textContent).toContain(AUDIT_REF);
    expect(document.body.textContent).toContain("Local model Qwen3-4B-Q4_K_M, ran in the EU cell");
    expect(browserStorage()).toEqual({ local: 0, session: 0 });
  });

  it("draws no event twice when the stream drops after event 5 and comes back (W8)", async () => {
    const { source } = await openRunning();
    emit(source, STREAM.slice(0, 5));
    act(() => source.drop());
    emit(source, STREAM.slice(2));
    expect(screen.getAllByText("Evidence verified")).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Fact 1" })).toHaveLength(1);
  });

  it("reads the stored turn when done arrives without the text (W9)", async () => {
    const { source, calls } = await openRunning({ [TURN]: ok(turnRead()) });
    emit(source, [STREAM[0], { ...STREAM[12], seq: 2, data: { ...STREAM[12].data, seq: 2 } }]);
    expect(await screen.findByText("Evidence verified")).toBeTruthy();
    expect(calls.some((c) => c.url === `/api/v1/turns/${TURN_ID}`)).toBe(true);
  });

  it("shows a refusal event as the panel in place of the answer, with its reference and action (W20)", async () => {
    const { source } = await openRunning();
    emit(source, [
      STREAM[0],
      {
        seq: 2,
        kind: "error",
        data: { turn_id: TURN_ID, seq: 2, at: "x", code: "build_unavailable", message: "m", audit_ref: "evt_77", fatal: true, can_build: false },
      },
      { seq: 3, kind: "done", data: { turn_id: TURN_ID, seq: 3, at: "x", status: "refused", receipt_ref: null, evidence_state: null } },
    ]);
    expect(screen.getByText("The view cannot be read at the moment.")).toBeTruthy();
    expect(screen.getByText("evt_77")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    expect(screen.queryByText("Evidence verified")).toBeNull();
  });

  it('offers "Build one" only when can_build is true (W22)', async () => {
    const { source } = await openRunning();
    const refusal = (canBuild: boolean) => [
      {
        seq: 1,
        kind: "error",
        data: { turn_id: TURN_ID, seq: 1, at: "x", code: "no_build_for_time_pair", message: "m", audit_ref: null, fatal: true, can_build: canBuild },
      },
      { seq: 2, kind: "done", data: { turn_id: TURN_ID, seq: 2, at: "x", status: "refused", receipt_ref: null, evidence_state: null } },
    ];
    emit(source, refusal(false));
    expect(screen.getByText("No view exists for that date.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Build one (takes minutes)" })).toBeNull();
  });

  it('shows "The connection was lost" and "Reload answer" after the reader gives up', async () => {
    const { source } = await openRunning({ [TURN]: ok(turnRead()) });
    emit(source, STREAM.slice(0, 2));
    act(() => source.fail());
    expect(screen.getByText("The connection was lost")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Reload answer" }));
    expect(await screen.findByText("Evidence verified")).toBeTruthy();
  });

  it("Cancel posts the cancel call with the CSRF header", async () => {
    document.cookie = "ifp_eu_csrf=c1; path=/";
    const { source, calls } = await openRunning({
      [`POST /api/v1/turns/${TURN_ID}/cancel`]: ok({ turn_id: TURN_ID, status: "cancelled" }),
    });
    emit(source, STREAM.slice(0, 1));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toBe(`/api/v1/turns/${TURN_ID}/cancel`);
    expect(post?.headers.get("X-CSRFToken")).toBe("c1");
    emit(source, [
      { seq: 2, kind: "error", data: { turn_id: TURN_ID, seq: 2, at: "x", code: "cancelled", message: "m", audit_ref: null, fatal: true, can_build: false } },
      { seq: 3, kind: "done", data: { turn_id: TURN_ID, seq: 3, at: "x", status: "cancelled", receipt_ref: null, evidence_state: null } },
    ]);
    expect(screen.getByText("You cancelled this question.")).toBeTruthy();
  });
});

describe("a stored turn (W27)", () => {
  beforeEach(() => FakeEventSource.install());

  async function openStored(read: ReturnType<typeof ok>) {
    mockApi({ ...BASE, [CONV]: ok(conversation("answered")), [TURN]: read });
    renderApp(`/c/${CONVERSATION_ID}`);
    await screen.findByRole("heading", { name: TURN_CREATED.title });
  }

  it("shown: the answer with its tabs, and no stream is opened", async () => {
    await openStored(ok(turnRead()));
    expect(await screen.findByText("Evidence verified")).toBeTruthy();
    expect(screen.getByText(QUESTION)).toBeTruthy();
    expect(FakeEventSource.all).toHaveLength(0);
  });

  it("shown without a receipt: the answer is not shown, never as verified", async () => {
    await openStored(ok(turnRead({ receipt: null })));
    expect(await screen.findByText("This answer has no receipt, so it is not shown.")).toBeTruthy();
    expect(document.body.textContent).not.toContain(ANSWER_TEXT.slice(0, 30));
    expect(screen.queryByText("Evidence verified")).toBeNull();
  });

  it("restricted_since: the question and the sentence, no answer text", async () => {
    await openStored(ok(turnRead({ content_state: "restricted_since", answer: null, evidence: [], receipt: null })));
    expect(
      await screen.findByText("This answer relied on information that has since been restricted. Ask again."),
    ).toBeTruthy();
    expect(screen.getByText(QUESTION)).toBeTruthy();
    expect(document.body.textContent).not.toContain("Value at 0.42");
  });

  it("erased: the sentence only", async () => {
    await openStored(ok(turnRead({ content_state: "erased", question: null, answer: null, evidence: [], receipt: null })));
    expect(
      await screen.findByText("The text of this answer has been erased. The record that it existed remains."),
    ).toBeTruthy();
  });

  it("none: the status in words and the refusal panel", async () => {
    await openStored(
      ok(
        turnRead({
          status: "refused",
          content_state: "none",
          answer: null,
          evidence: [],
          receipt: null,
          refusal: { code: "build_too_stale", message: "m", audit_ref: "evt_99" },
        }),
      ),
    );
    expect(await screen.findByText("Refused")).toBeTruthy();
    expect(screen.getByText("The view is too old for this agent. It is rebuilt on the next refresh.")).toBeTruthy();
    expect(screen.getByText("evt_99")).toBeTruthy();
  });

  it("403 not_entitled: the turn cannot be opened", async () => {
    await openStored(fail(403, "not_entitled"));
    expect(
      await screen.findByText("You no longer hold this working context. The answer cannot be opened."),
    ).toBeTruthy();
  });

  it("pending: the stream is opened", async () => {
    await openStored(ok(turnRead({ status: "running", content_state: "pending", answer: null, evidence: [], receipt: null })));
    await waitFor(() => expect(FakeEventSource.all).toHaveLength(1));
  });
});

describe('"change" on the agent chip', () => {
  beforeEach(() => FakeEventSource.install());

  it("cancels the running turn and sends the same question to the named agent, after showing its model route", async () => {
    const twoAgents = {
      items: [
        {
          ...CONTEXTS.items[0],
          agents: [
            ...CONTEXTS.items[0].agents,
            {
              ...CONTEXTS.items[0].agents[0],
              agent: "research",
              display_name: "Research agent",
              default: false,
            },
          ],
        },
      ],
      next_cursor: null,
    };
    const second = { ...TURN_CREATED, turn_id: "trn_00000000000000000000000000000002", conversation_id: "cnv_00000000000000000000000000000002" };
    const { calls } = mockApi({
      ...BASE,
      "GET /api/v1/contexts": ok(twoAgents),
      "POST /api/v1/turns": (_call, n) =>
        created(n === 1 ? { ...TURN_CREATED, route: { ...TURN_CREATED.route, alternatives: ["research"] } } : second),
      [CONV]: ok(conversation("running")),
      [`POST /api/v1/turns/${TURN_ID}/cancel`]: ok({ turn_id: TURN_ID, status: "cancelled" }),
      [`GET /api/v1/conversations/${second.conversation_id}`]: ok({
        ...conversation("running"),
        conversation_id: second.conversation_id,
        turns: [{ ...conversation("running").turns[0], turn_id: second.turn_id }],
      }),
    });
    renderApp("/ask");
    const box = await screen.findByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: QUESTION } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    fireEvent.click(await screen.findByRole("button", { name: "change" }));
    expect(screen.getAllByText(/answered by the local model, inside the EU cell/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Ask the Research agent instead" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST" && c.url === "/api/v1/turns")).toHaveLength(2));
    const posts = calls.filter((c) => c.method === "POST");
    expect(posts.map((c) => c.url)).toEqual(["/api/v1/turns", `/api/v1/turns/${TURN_ID}/cancel`, "/api/v1/turns"]);
    expect(posts[2].body).toMatchObject({ question: QUESTION, agent: "research", conversation_id: null, shown_model_routes: ["local"] });
  });
});
