// WEB-14 at L1 (branch 27): pick an earlier date with no view; "No view exists for that date"
// with "Build one"; after confirming, the same question again with build_if_missing true, the
// build progress lines, then the answer with the earlier time pair in words and the source left
// out named (web.md 5.3, 5.4, 5.5, 8; W22). The full path on the platform is
// services/ask-service/checks/build_on_request_check.sh and the browser case of branch 36.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { created, FakeEventSource, mockApi, ok, renderApp } from "../test/fakes";
import {
  ANSWER_TEXT,
  AUDIT_REF,
  CONTEXTS,
  CONVERSATION_ID,
  ENVELOPE,
  ENVELOPE_ID,
  ME_EU,
  QUESTION,
  RECEIPT,
  SUGGESTIONS,
  TURN_CREATED,
  TURN_ID,
  conversation,
  type StreamEvent,
} from "../test/fixtures";
import { sourceLeftOutSentence } from "../text/withheld";

const PAIR = { mode: "fixed" as const, as_of: "2026-06-30", known_at: "2026-06-30T23:59:59Z" };
const SECOND_TURN = "trn_00000000000000000000000000000027";
const SECOND_CONVERSATION = "cnv_00000000000000000000000000000027";
const BUILD_LINE = (state: string) => `Building a view for that date: ${state}. This takes minutes.`;

const ev = (turnId: string, seq: number, kind: string, data: Record<string, unknown>): StreamEvent => ({
  seq,
  kind,
  data: { turn_id: turnId, seq, at: "2026-12-23T09:00:00Z", ...data },
});

const status = (turnId: string, seq: number, code: string, detail: unknown = null) =>
  ev(turnId, seq, "status", { code, detail });

function refusedStream(): StreamEvent[] {
  return [
    status(TURN_ID, 1, "checking_access"),
    status(TURN_ID, 2, "access_confirmed", { context_id: "eu-m001", label: "Mandate M-EU-001 (EU)" }),
    ev(TURN_ID, 3, "error", {
      code: "no_build_for_time_pair",
      message: "No view exists for that date.",
      audit_ref: "evt_5f1c",
      fatal: true,
      can_build: true,
    }),
    ev(TURN_ID, 4, "done", { status: "refused", receipt_ref: null, evidence_state: null }),
  ];
}

const EARLIER_ENVELOPE = {
  ...ENVELOPE,
  time_pair: PAIR,
  build: { ...ENVELOPE.build, build_id: "b_7e6d5c4b3a2f4e1d0c9b8a7f6e5d4c3b", built_at: "2026-12-23T09:03:10Z" },
};

const buildingLines: [string, StreamEvent][] = [
  ["queued", status(SECOND_TURN, 3, "build_requested", { request_id: "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918" })],
  ["queued", status(SECOND_TURN, 4, "build_progress", { state: "queued" })],
  ["building", status(SECOND_TURN, 5, "build_progress", { state: "building" })],
  ["testing", status(SECOND_TURN, 6, "build_progress", { state: "testing" })],
  ["ready", status(SECOND_TURN, 7, "build_progress", { state: "live" })],
];

function answeredRest(): StreamEvent[] {
  return [
    status(SECOND_TURN, 8, "reading_view", { built_at: "2026-12-23T09:03:10Z" }),
    status(SECOND_TURN, 9, "writing_answer", { route: "local" }),
    status(SECOND_TURN, 10, "filing_answer"),
    ev(SECOND_TURN, 11, "evidence", { verified: true, envelope: EARLIER_ENVELOPE }),
    ev(SECOND_TURN, 12, "text", { text: ANSWER_TEXT }),
    ev(SECOND_TURN, 13, "citation", { marker: 1, fact_id: `${ENVELOPE_ID}:1`, verified: true }),
    ev(SECOND_TURN, 14, "withheld", {
      items_outside_view: 4,
      standing_restriction_notice: false,
      sources_left_out: ["internal.engagements"],
    }),
    ev(SECOND_TURN, 15, "receipt", {
      ...RECEIPT,
      builds: [{ build_id: EARLIER_ENVELOPE.build.build_id, built_at: "2026-12-23T09:03:10Z", age_seconds: 20, max_age_seconds: 604800 }],
    }),
    ev(SECOND_TURN, 16, "done", { status: "answered", receipt_ref: AUDIT_REF, evidence_state: "verified" }),
  ];
}

describe('"Build one" for an earlier date (WEB-14, W22)', () => {
  beforeEach(() => FakeEventSource.install());

  it("refuses with Build one, sends the same question with build_if_missing, shows progress, then the earlier answer", async () => {
    const second = {
      ...TURN_CREATED,
      turn_id: SECOND_TURN,
      conversation_id: SECOND_CONVERSATION,
      time: PAIR,
      events_url: `/api/v1/turns/${SECOND_TURN}/events`,
    };
    const { calls } = mockApi({
      "GET /api/v1/me": ok(ME_EU),
      "GET /api/v1/contexts": ok(CONTEXTS),
      "GET /api/v1/contexts/eu-m001/suggestions": ok(SUGGESTIONS),
      "POST /api/v1/turns": (_call, n) => created(n === 1 ? { ...TURN_CREATED, time: PAIR } : second),
      [`GET /api/v1/conversations/${CONVERSATION_ID}`]: ok({ ...conversation("running"), time: PAIR }),
      [`GET /api/v1/conversations/${SECOND_CONVERSATION}`]: ok({
        ...conversation("running"),
        conversation_id: SECOND_CONVERSATION,
        time: PAIR,
        turns: [{ ...conversation("running").turns[0], turn_id: SECOND_TURN }],
      }),
    });

    // Ask: the Risk agent, an earlier date as the time pair, the question.
    renderApp("/ask");
    const box = await screen.findByRole("textbox", { name: "Your question" });
    fireEvent.change(screen.getByRole("combobox", { name: "Agent" }), { target: { value: "risk" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Time" }), { target: { value: "fixed" } });
    fireEvent.change(screen.getByLabelText("True as of"), { target: { value: "2026-06-30" } });
    fireEvent.change(screen.getByLabelText("As known on"), { target: { value: "2026-06-30" } });
    fireEvent.change(box, { target: { value: QUESTION } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    // The first turn: no view for that date; "Build one" is offered because can_build is true.
    await waitFor(() => expect(FakeEventSource.all.length).toBe(1));
    const first = FakeEventSource.last();
    expect(first.url).toBe(`/api/v1/turns/${TURN_ID}/events`);
    act(() => first.emitAll(refusedStream()));
    expect(screen.getByText("No view exists for that date.")).toBeTruthy();
    expect(screen.getByText("evt_5f1c")).toBeTruthy();
    const build = screen.getByRole("button", { name: "Build one (takes minutes)" });

    // Confirming sends the same question again, as a new turn, with build_if_missing true.
    fireEvent.click(build);
    await waitFor(() => expect(calls.filter((c) => c.method === "POST" && c.url === "/api/v1/turns")).toHaveLength(2));
    const posts = calls.filter((c) => c.method === "POST" && c.url === "/api/v1/turns");
    expect(posts[0].body).toMatchObject({ question: QUESTION, agent: "risk", time: PAIR, build_if_missing: false });
    expect(posts[1].body).toMatchObject({
      question: QUESTION,
      agent: "risk",
      context_id: "eu-m001",
      conversation_id: null,
      time: PAIR,
      build_if_missing: true,
      shown_model_routes: ["local"],
    });

    // The second turn: progress lines while the view is built, each replacing the one before.
    await waitFor(() => expect(FakeEventSource.all.length).toBe(2));
    const stream = FakeEventSource.last();
    expect(stream.url).toBe(`/api/v1/turns/${SECOND_TURN}/events`);
    act(() =>
      stream.emitAll([
        status(SECOND_TURN, 1, "checking_access"),
        status(SECOND_TURN, 2, "access_confirmed", { context_id: "eu-m001", label: "Mandate M-EU-001 (EU)" }),
      ]),
    );
    for (const [state, event] of buildingLines) {
      act(() => stream.emitAll([event]));
      expect(screen.getByText(BUILD_LINE(state))).toBeTruthy();
      const others = ["queued", "building", "testing", "ready"].filter((s) => s !== state).map(BUILD_LINE);
      expect(others.filter((line) => screen.queryByText(line) !== null)).toEqual([]);
    }
    expect(document.body.textContent).not.toContain("Value at 0.42");

    // The answer: drawn on done, with the earlier time pair in words and the source left out.
    act(() => stream.emitAll(answeredRest()));
    expect(screen.getByText("Evidence verified")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Time" }));
    const timeTab = document.querySelector<HTMLElement>(".time-tab");
    expect(timeTab).not.toBeNull();
    expect(within(timeTab as HTMLElement).getByText("True as of 30 Jun 2026, as known on 30 Jun 2026")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Withheld" }));
    const withheldTab = document.querySelector<HTMLElement>(".withheld-tab");
    expect(within(withheldTab as HTMLElement).getByText(sourceLeftOutSentence("internal.engagements"))).toBeTruthy();
  });

  it('offers "Build one" on a stored stream when can_build is true (W22; the false case: conversation.test.tsx)', async () => {
    mockApi({
      "GET /api/v1/me": ok(ME_EU),
      "GET /api/v1/contexts": ok(CONTEXTS),
      "GET /api/v1/contexts/eu-m001/suggestions": ok(SUGGESTIONS),
      [`GET /api/v1/conversations/${CONVERSATION_ID}`]: ok({ ...conversation("running"), time: PAIR }),
    });
    renderApp(`/c/${CONVERSATION_ID}`);
    await screen.findByRole("heading", { name: TURN_CREATED.title });
    await waitFor(() => expect(FakeEventSource.all.length).toBeGreaterThan(0));
    act(() => FakeEventSource.last().emitAll(refusedStream()));
    expect(screen.getByText("No view exists for that date.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Build one (takes minutes)" })).toBeTruthy();
  });
});
